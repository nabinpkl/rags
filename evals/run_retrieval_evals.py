"""Retrieval evals over the golden set (D14, #18): `just eval`.

Scores keyword-only (BM25), semantic-only (vector) and hybrid (RRF) retrieval
on every counted golden record at k = search_top_k, the depth the agent
reads: chunk recall@k, nDCG@k, MRR and paper recall@k, plus per-query
latency. A fourth row runs hybrid over one model rewrite of the question
(rewrite_queries.py), the agent's first move without its loop. Each row also
reports recall at eval_pool_k, retrieved separately with every leg at that
depth: the ceiling for a reranker reordering that pool into the top k.

Paper recall sits beside chunk recall because the set does not check that
its expected chunk is the ONLY one answering a question (D14 amendment
2026-09-30), so chunk recall understates where a paper repeats itself.

The legs are called directly rather than through `HybridSearch.search`: that
path degrades to BM25-only when the vector leg fails (D8), which on a live
site is the point and in an eval would quietly report a keyword run as
hybrid. Here a vector failure raises. Fusion is the same `rrf_fuse` over the
same per-leg depth, and hybrid latency is the sum of its legs because the
live path runs them one after the other.

The rerank row reorders hybrid's top eval_pool_k into the top k with the
pinned cross-encoder (D8 keeps it off the request path until these numbers
justify it); its latency is the pool retrieval plus the rerank, on the build
host's CPU. The rewrite row's latency adds the rewrite call's recorded
seconds.
"""

import argparse
import hashlib
import json
import math
import sqlite3
import statistics
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from askrag import db
from askrag.config import Settings, get_settings
from askrag.retrieval import fts
from askrag.retrieval.embeddings import QueryEmbedder
from askrag.retrieval.filters import Filters
from askrag.retrieval.hybrid_search import rrf_fuse
from askrag.retrieval.index_location import IndexLocation
from askrag.retrieval.rerank import Reranked, Reranker
from askrag.retrieval.vector_store import VectorStore

from evals.eval_sources import EVAL_SOURCES, EvalSource
from evals.golden_set import GoldenRecord, GoldenType, load_golden
from evals.rewrite_queries import REWRITES_PATH, load_rewrites
from evals.run_store import Retrieved, append_run, load_run

# Row order and labels of the table; the keys are what `retrieve` returns.
CONFIGS: dict[str, str] = {
    "bm25": "Keyword (BM25)",
    "vector": "Semantic (vector)",
    "hybrid": "Hybrid (RRF)",
    "rerank": "Hybrid + rerank",
    "rewrite": "Rewrite + hybrid",
}

# The table opens the README, so everything it names is explained beside it, in
# words that need no knowledge of this project.
METHOD_NOTES: dict[str, str] = {
    "bm25": "matches the words of the question, scored with the BM25 formula.",
    "vector": "matches meaning, by comparing embeddings of the question and the passages.",
    "hybrid": "merges the keyword and semantic results with reciprocal rank fusion (RRF).",
    "rerank": (
        "reorders the hybrid results with a model that reads each passage beside the question."
    ),
    "rewrite": "has a language model rewrite the question, then runs the hybrid search on it.",
}

# Name and description per question type. The names are the site's (QUERY_TYPES
# in frontend/lib/benchmarks/retrieval-benchmark.ts), held equal by a test.
QUESTION_TYPES: dict[GoldenType, tuple[str, str]] = {
    GoldenType.SINGLE_HOP: ("Plain lookup", "asks what one passage says"),
    GoldenType.EXACT_MATCH: ("Named term", "uses an acronym, model or benchmark name"),
    GoldenType.MULTI_HOP: (
        "Two passages",
        "needs two passages of one paper, and finding one scores half",
    ),
    GoldenType.KNOWN_HARD: ("Table or math", "is answered by a table or an equation"),
    GoldenType.VOCABULARY_MISMATCH: (
        "Unfamiliar wording",
        "describes the idea without the paper's own terms",
    ),
}


def paper_of(chunk_id: str) -> str:
    return chunk_id.split("#", 1)[0]


def recall_at(ranked: Sequence[str], expected: Sequence[str], k: int) -> float:
    """Share of the expected chunks inside the top k (a multi_hop record
    with two expected chunks scores 0.5 for finding one)."""
    top = set(ranked[:k])
    return sum(1 for c in expected if c in top) / len(expected)


def ndcg_at(ranked: Sequence[str], expected: Sequence[str], k: int) -> float:
    """Binary-relevance nDCG@k, as BEIR and MTEB report retrieval: each
    expected chunk is relevant, gain discounted by log2(rank + 1)."""
    wanted = set(expected)
    dcg = sum(1 / math.log2(i + 2) for i, c in enumerate(ranked[:k]) if c in wanted)
    ideal = sum(1 / math.log2(i + 2) for i in range(min(len(wanted), k)))
    return dcg / ideal


def reciprocal_rank(ranked: Sequence[str], expected: Sequence[str], k: int) -> float:
    """1 / rank of the first expected chunk in the top k, 0 if none is."""
    wanted = set(expected)
    for rank, chunk_id in enumerate(ranked[:k], start=1):
        if chunk_id in wanted:
            return 1.0 / rank
    return 0.0


def paper_recall_at(ranked: Sequence[str], paper_id: str, k: int) -> float:
    return 1.0 if any(paper_of(c) == paper_id for c in ranked[:k]) else 0.0


@dataclass(frozen=True)
class Scores:
    n: int
    recall: float
    ndcg: float
    mrr: float
    paper_recall: float


def score(
    records: Sequence[GoldenRecord],
    rankings: dict[str, dict[str, list[str]]],
    config: str,
    k: int,
) -> Scores:
    """Mean of each metric at k over `records`, for one config. `rankings`
    is keyed by record id."""
    if not records:
        raise ValueError("no records to score")
    n = len(records)
    ranked = {r.id: rankings[r.id][config] for r in records}

    def mean(metric: Callable[[GoldenRecord], float]) -> float:
        return sum(metric(r) for r in records) / n

    return Scores(
        n=n,
        recall=mean(lambda r: recall_at(ranked[r.id], r.expected_chunk_ids, k)),
        ndcg=mean(lambda r: ndcg_at(ranked[r.id], r.expected_chunk_ids, k)),
        mrr=mean(lambda r: reciprocal_rank(ranked[r.id], r.expected_chunk_ids, k)),
        paper_recall=mean(lambda r: paper_recall_at(ranked[r.id], r.expected_paper_id, k)),
    )


def make_retriever(
    settings: Settings, conn: sqlite3.Connection, index: IndexLocation, k: int, pool_k: int
) -> Callable[[str, str | None], Retrieved]:
    """`retrieve(question, rewrite)`: the three methods on the question,
    hybrid's pool reranked, and hybrid on the rewrite when there is one."""
    embedder = QueryEmbedder(settings)
    store = VectorStore(index)
    unfiltered = Filters()
    reranker = Reranker(settings)

    def texts(chunk_ids: list[str]) -> list[tuple[str, str]]:
        marks = ",".join("?" * len(chunk_ids))
        rows = dict(
            conn.execute(
                f"SELECT chunk_id, text FROM rag_chunks WHERE chunk_id IN ({marks})", chunk_ids
            ).fetchall()
        )
        return [(c, rows[c]) for c in chunk_ids]

    def hybrid(query: str, *, rerank: bool = True) -> Retrieved:
        t0 = time.perf_counter()
        bm25 = fts.search_bm25(conn, query, k, unfiltered)
        t1 = time.perf_counter()
        embedding, embed_usd = embedder.embed_query_priced(query)
        if embed_usd is None:
            raise RuntimeError("the embedding reply carried no cost")
        vector = store.query(embedding, k, filters=unfiltered)
        t2 = time.perf_counter()
        fused = rrf_fuse({"bm25": bm25, "vector": vector}, settings.rrf_k)
        top = sorted(fused, key=lambda c: fused[c][0], reverse=True)[:k]
        t3 = time.perf_counter()
        bm25_pool = fts.search_bm25(conn, query, pool_k, unfiltered)
        vector_pool = store.query(embedder.embed_query(query), pool_k, filters=unfiltered)
        fused_pool = rrf_fuse({"bm25": bm25_pool, "vector": vector_pool}, settings.rrf_k)
        top_pool = sorted(fused_pool, key=lambda c: fused_pool[c][0], reverse=True)[:pool_k]
        reranked = reranker.rerank(query, texts(top_pool), pool_k) if rerank else Reranked([], 0.0)
        t5 = time.perf_counter()
        ranked = reranked.chunk_ids
        # One embedding per query, as the live path reuses it; the pool's
        # second embedding call above exists only to time the pool honestly.
        return Retrieved(
            rankings={"bm25": bm25, "vector": vector, "hybrid": top, "rerank": ranked[:k]},
            pools={"bm25": bm25_pool, "vector": vector_pool, "hybrid": top_pool, "rerank": ranked},
            seconds={"bm25": t1 - t0, "vector": t2 - t1, "hybrid": t3 - t0, "rerank": t5 - t3},
            usd={
                "bm25": 0.0,
                "vector": embed_usd,
                "hybrid": embed_usd,
                "rerank": embed_usd + reranked.usd,
            },
        )

    def retrieve(question: str, rewrite: str | None) -> Retrieved:
        got = hybrid(question)
        if rewrite is None:
            return got
        rw = hybrid(rewrite, rerank=False)
        return Retrieved(
            rankings={**got.rankings, "rewrite": rw.rankings["hybrid"]},
            pools={**got.pools, "rewrite": rw.pools["hybrid"]},
            seconds={**got.seconds, "rewrite": rw.seconds["hybrid"]},
            usd={**got.usd, "rewrite": rw.usd["hybrid"]},
        )

    return retrieve


# The machine every latency here was measured on, named for readers who never
# saw it.
HARDWARE = "4-core Arm server (Neoverse N1), no GPU"


def reranker_label(settings: Settings) -> str:
    """The reranker a run used, as the README names it."""
    if settings.rerank_backend == "openrouter":
        return f"{settings.rerank_openrouter_model} through OpenRouter"
    return f"{settings.rerank_model} on a {HARDWARE}"


def p50_ms(samples: Sequence[float]) -> float:
    return statistics.median(samples) * 1000


def fingerprint(
    settings: Settings,
    golden_path: Path,
    n_chunks: int,
    rewrites_path: Path | None = REWRITES_PATH,
    source: str = "arxiv",
) -> str:
    """Twelve hex characters naming everything a score depends on: the set,
    its rewrites, the index's size, the embedding model and the chunking and
    fusion constants. Two tables with the same fingerprint are comparable.
    arXiv's inputs are unchanged since before D21, so its runs keep their ids."""
    inputs: dict[str, object] = {
        "golden_sha256": hashlib.sha256(golden_path.read_bytes()).hexdigest(),
        "rewrites_sha256": (
            hashlib.sha256(rewrites_path.read_bytes()).hexdigest() if rewrites_path else None
        ),
        "chunks": n_chunks,
        "embedding": settings.embedding_model_slug,
        "embedding_revision": settings.embedding_model_revision,
        "query_prefix": settings.embedding_query_prefix,
        "chunk_size_tokens": settings.chunk_size_tokens,
        "chunk_overlap_ratio": settings.chunk_overlap_ratio,
        "chunk_min_tokens": settings.chunk_min_tokens,
        "rrf_k": settings.rrf_k,
        "k": settings.search_top_k,
        "pool_k": settings.eval_pool_k,
        "rerank_backend": settings.rerank_backend,
        "rerank": (
            settings.rerank_openrouter_model
            if settings.rerank_backend == "openrouter"
            else [settings.rerank_model, settings.rerank_model_revision, settings.rerank_max_tokens]
        ),
    }
    if source != "arxiv":
        inputs["source"] = source
    blob = json.dumps(inputs, sort_keys=True).encode()
    return hashlib.sha256(blob).hexdigest()[:12]


def _usd(value: float) -> str:
    """Dollars, two significant figures in plain decimals; anything under a
    millionth (a query embedding is about $0.00000004) reads as that bound."""
    if value == 0:
        return "$0"
    if value < 1e-6:
        return "<$0.000001"
    return f"${value:.6f}".rstrip("0")


def _pct(value: float) -> str:
    return f"{value * 100:.0f}%"


def render(
    records: Sequence[GoldenRecord],
    rankings: dict[str, dict[str, list[str]]],
    pools: dict[str, dict[str, list[str]]],
    latency_ms: dict[str, float],
    cost_usd: dict[str, float],
    k: int,
    pool_k: int,
    *,
    n_papers: int,
    n_chunks: int,
    run_id: str,
    reranker: str,
    configs: dict[str, str] = CONFIGS,
    doc_noun: str = "paper",
    embed_note: str = "the embedding API call",
    cost_note: str = (
        "is the average amount the model providers billed, for embedding, reranking and rewriting."
    ),
) -> str:
    """Configs ranked by recall@k, best first, then recall@k per type."""
    scores = {c: score(records, rankings, c, k) for c in configs}
    pool_recall = {c: score(records, pools, c, pool_k).recall for c in configs}
    ranked = sorted(configs, key=lambda c: scores[c].recall, reverse=True)
    lines = [
        f"The test has {len(records)} questions about {n_papers:,} indexed {doc_noun}s, which are"
        f" split into {n_chunks:,} passages. One language model wrote the questions and a second"
        f" model checked them. The result of each question is saved in `{run_id}.jsonl`.",
        "",
        f"| Search method | Recall@{k} | nDCG@{k} | MRR | {doc_noun.capitalize()} recall@{k}"
        f" | Recall@{pool_k} | Median latency | Cost per question |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for c in ranked:
        s = scores[c]
        lines.append(
            f"| {configs[c]} | {_pct(s.recall)} | {s.ndcg:.2f} | {s.mrr:.2f}"
            f" | {_pct(s.paper_recall)} | {_pct(pool_recall[c])} | {latency_ms[c]:.0f} ms"
            f" | {_usd(cost_usd[c])} |"
        )

    lines += ["", "The search methods differ in how they find and order passages:", ""]
    for c in ranked:
        extra = f" It takes the top {pool_k} and uses {reranker}." if c == "rerank" else ""
        lines.append(f"- **{configs[c]}** {METHOD_NOTES[c]}{extra}")
    lines += [
        "",
        "The columns measure quality, speed and cost:",
        "",
        f"- **Recall@{k}** is the share of a question's expected passages found in the top {k}.",
        f"- **nDCG@{k}** and **MRR** are higher when the expected passages are nearer the top."
        " The best possible score is 1.",
        f"- **{doc_noun.capitalize()} recall@{k}** is the share of questions with any passage"
        f" from the right {doc_noun} in the top {k}.",
        f"- **Recall@{pool_k}** is the share found in the top {pool_k}. Reranking reorders those"
        f" {pool_k} passages, so this is the highest Recall@{k} it could reach.",
        f"- **Median latency** was measured on a {HARDWARE}. It covers every step of a method,"
        f" including {embed_note}.",
        f"- **Cost per question** {cost_note}",
    ]

    types = [t for t in GoldenType if any(r.type == t for r in records)]
    lines += [
        "",
        f"The next table has the Recall@{k} for each type of question:",
        "",
        "| Question type | Questions | " + " | ".join(configs[c] for c in ranked) + " |",
        "|" + "---|" * (2 + len(configs)),
    ]
    for t in types:
        subset = [r for r in records if r.type == t]
        cells = [_pct(score(subset, rankings, c, k).recall) for c in ranked]
        name, detail = QUESTION_TYPES[t]
        lines.append(f"| **{name}:** {detail} | {len(subset)} | " + " | ".join(cells) + " |")
    if GoldenType.VOCABULARY_MISMATCH in types:
        lines += [
            "",
            f"{QUESTION_TYPES[GoldenType.VOCABULARY_MISMATCH][0]} questions avoid every word of"
            " their passage that appears in 500 or fewer passages, so keyword search can match"
            " only common words.",
        ]
    lines += [
        "",
        f"With {len(records)} questions, one question moves a score by"
        f" {100 / len(records):.1f} points, so gaps under about 5 points are noise.",
    ]
    return "\n".join(lines) + "\n"


def configs_for(ev: EvalSource) -> dict[str, str]:
    """The table's rows for a source: no rewrite row without rewrites."""
    return {c: label for c, label in CONFIGS.items() if c != "rewrite" or ev.rewrites_path}


def report(
    records: Sequence[GoldenRecord],
    done: dict[str, Retrieved],
    k: int,
    pool_k: int,
    *,
    n_papers: int,
    n_chunks: int,
    run_id: str,
    reranker: str,
    ev: EvalSource = EVAL_SOURCES["arxiv"],
) -> str:
    """The results table for a finished run, from its saved questions alone."""
    configs = configs_for(ev)
    rankings = {r.id: done[r.id].rankings for r in records}
    pools = {r.id: done[r.id].pools for r in records}
    latency = {c: p50_ms([done[r.id].seconds[c] for r in records]) for c in configs}
    cost = {c: statistics.mean(done[r.id].usd[c] for r in records) for c in configs}
    return render(
        records,
        rankings,
        pools,
        latency,
        cost,
        k,
        pool_k,
        n_papers=n_papers,
        n_chunks=n_chunks,
        run_id=run_id,
        reranker=reranker,
        configs=configs,
        doc_noun=ev.doc_noun,
        embed_note=ev.embed_note,
        cost_note=ev.cost_note,
    )


def missing_chunks(conn: sqlite3.Connection, records: Sequence[GoldenRecord]) -> list[str]:
    """Expected chunk ids the index does not hold: a set drafted against
    another build of the index, which would score as misses."""
    wanted = sorted({c for r in records for c in r.expected_chunk_ids})
    have = {
        row[0]
        for start in range(0, len(wanted), 500)
        for row in conn.execute(
            "SELECT chunk_id FROM rag_chunks WHERE chunk_id IN"
            f" ({','.join('?' * len(wanted[start : start + 500]))})",
            wanted[start : start + 500],
        )
    }
    return [c for c in wanted if c not in have]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--source", choices=sorted(EVAL_SOURCES), default="arxiv")
    args = parser.parse_args(argv)
    ev = EVAL_SOURCES[args.source]
    settings = ev.eval_settings(get_settings())
    k, pool_k = settings.search_top_k, settings.eval_pool_k
    golden_path = ev.golden_path(settings)
    records = load_golden(golden_path)
    rewrites = load_rewrites(records, ev.rewrites_path) if ev.rewrites_path else None
    index = ev.spec.index(settings)

    conn = db.connect_corpus(index.db_path)
    try:
        stale = missing_chunks(conn, records)
        if stale:
            raise SystemExit(
                f"{len(stale)} expected chunk(s) are not in the index (first: {stale[0]}):"
                " the golden set was drafted against another build; redraft it"
            )
        n_chunks = conn.execute("SELECT count(*) FROM rag_chunks").fetchone()[0]
        n_papers = conn.execute("SELECT count(DISTINCT doc_id) FROM rag_chunks").fetchone()[0]
        run_id = fingerprint(settings, golden_path, n_chunks, ev.rewrites_path, ev.spec.name)
        path = ev.runs_dir(settings) / f"{run_id}.jsonl"
        done = load_run(path)
        todo = [r for r in records if r.id not in done]
        print(f"run {run_id}: {len(done)} questions on file, {len(todo)} to score", file=sys.stderr)
        # Built only when there is work: it loads the reranker.
        retrieve = make_retriever(settings, conn, index, k, pool_k) if todo else None
        for i, r in enumerate(todo, start=1):
            assert retrieve is not None
            if rewrites is None:
                done[r.id] = retrieve(r.question, None)
            else:
                rw = rewrites[r.id]
                got = retrieve(r.question, rw.rewrite)
                done[r.id] = Retrieved(
                    got.rankings,
                    got.pools,
                    {**got.seconds, "rewrite": got.seconds["rewrite"] + rw.seconds},
                    {**got.usd, "rewrite": got.usd["rewrite"] + rw.usd},
                )
            append_run(path, r.id, done[r.id])
            print(f"\r{i}/{len(todo)}", end="", file=sys.stderr, flush=True)
        print(file=sys.stderr)
    finally:
        conn.close()

    print(
        report(
            records,
            done,
            k,
            pool_k,
            n_papers=n_papers,
            n_chunks=n_chunks,
            run_id=run_id,
            reranker=reranker_label(settings),
            ev=ev,
        ),
        end="",
    )
    if args.source == "arxiv":
        print("`just eval-publish` writes this run to the README and /benchmarks", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
