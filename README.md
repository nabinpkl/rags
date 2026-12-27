# askRAG

Agentic RAG over a sample of arXiv computer science papers. An agent in a side
panel answers questions by calling tools (hybrid search, metadata queries,
paper reading, UI driving) on a hand-built loop, and quotes
what it read, never more than 50 words at a time.

## Benchmarks

![The retrieval benchmark page](docs/screenshots/benchmarks.png)

The benchmark measures how often each search method puts the right passage
among the ten that the agent reads. Recall@k is the share of a question's
expected passages (chunks) in the top k, and paper recall counts any chunk of
the expected paper. `just eval-publish` writes the tables below and the
`/benchmarks` page from the same committed run.

<!-- retrieval-evals:start -->
93 golden questions, drafted by one model and checked by another (D14 amendment 2026-09-30), over 1,046 indexed papers and 51,932 chunks, scored at the top 10 the agent reads. Run `0a4464659e57`.

| Retrieval | Recall@10 | nDCG@10 | MRR | Paper recall@10 | Recall@50 | p50 latency | Cost / query |
|---|---|---|---|---|---|---|---|
| Hybrid + rerank | 90% | 0.79 | 0.77 | 99% | 93% | 735 ms | $0.000659 |
| Hybrid (RRF) | 79% | 0.58 | 0.52 | 94% | 93% | 216 ms | <$0.000001 |
| Keyword (BM25) | 78% | 0.54 | 0.48 | 96% | 89% | 97 ms | $0 |
| Semantic (vector) | 74% | 0.52 | 0.46 | 88% | 82% | 115 ms | <$0.000001 |
| Rewrite + hybrid | 68% | 0.46 | 0.40 | 90% | 91% | 5040 ms | $0.000043 |

Recall@10 by question type:

| Question type | n | Hybrid + rerank | Hybrid (RRF) | Keyword (BM25) | Semantic (vector) | Rewrite + hybrid |
|---|---|---|---|---|---|---|
| single_hop | 26 | 100% | 100% | 96% | 92% | 85% |
| exact_match | 9 | 100% | 89% | 100% | 78% | 89% |
| multi_hop | 10 | 70% | 55% | 45% | 60% | 60% |
| known_hard | 20 | 85% | 80% | 75% | 70% | 60% |
| vocabulary_mismatch | 28 | 89% | 64% | 68% | 64% | 54% |

vocabulary_mismatch questions may not use any word of their passage that appears in 500 or fewer chunks, so keyword search can match them only on common field words.

Recall@50 is the most a reranker reordering the top 50 into the top 10 could reach. Rewrite + hybrid searches one model rewrite of the question; its latency includes the rewrite call. Hybrid + rerank reorders hybrid's top 50 with voyageai/rerank-3-lite through OpenRouter; its latency includes retrieving that pool.

One question is 1.1 points at this size, so gaps under about 5 points are noise. Latency is the median per question on a 4-core Arm server (Neoverse N1), no GPU; the semantic leg includes the embedding API call. Cost is the mean per question that the providers billed: the embedding, the rerank and the rewrite call.
<!-- retrieval-evals:end -->

## Architecture

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/diagrams/architecture-dark.svg">
  <img src="docs/diagrams/architecture-light.svg" alt="askRAG architecture. A question goes to the agent, which works in a loop with four tools (Drive UI, Metadata, Read and Search) and returns an answer. Behind the Search tool is the RAG pipeline: papers are split into chunks, indexed for keyword and vector search, and the two result lists are fused and reranked.">
</picture>

askRAG has two parts. The agent decides what to look up and when it has enough
to answer. The RAG pipeline finds the passages the agent asks for.

### RAG pipeline

1. **Chunks.** Each paper's text is split at its section headings into chunks
   of up to about 1,000 tokens that overlap by 15%. A chunk keeps its section
   and page numbers, so an answer can cite the exact place. One more chunk per
   paper holds the title and abstract.
2. **Keyword and vector indexes.** Every chunk goes into two indexes. The
   keyword index (BM25 in SQLite) finds exact terms, such as a method's name.
   The vector index (512-dimension pplx-embed-v1-0.6b embeddings in Chroma)
   finds passages that say the same thing in different words.
3. **Fusion.** A search asks each index for its best 50 chunks. Reciprocal rank
   fusion merges the two lists by position, so a chunk that both indexes rank
   highly rises to the top.
4. **Rerank.** Voyage rerank-3-lite reads the query beside each of the top 50
   fused chunks and picks the 10 that the agent gets.

If the vector index or the reranker is unavailable, search continues with the
steps that still work.

### Agent loop

The model starts with the question and no passages. It has to find its own
evidence:

1. The model reads the question and calls up to four tools at once.
2. The server checks each call against the tool's schema, runs it, and adds the
   result to the conversation.
3. The model reads the results. It either calls more tools, for example to
   reword a search or read a paper in depth, or writes the answer.
4. After eight rounds of tool calls or 80,000 tokens, the server takes the
   tools away and the model answers from what it has found.

| Tool | What it does |
|---|---|
| Search (`search_corpus`) | Runs the RAG pipeline and returns the best passages |
| Read (`read_paper`) | Returns the text of one paper, or of a page range in it |
| Metadata (`query_metadata`) | Counts papers and looks up facts such as year, category and license |
| Drive UI (`drive_ui`) | Opens a paper, jumps to a page or filters the list on the reader's screen |

The loop is plain Python with no agent framework, in
[`backend/askrag/agent/loop.py`](backend/askrag/agent/loop.py). The server
applies three rules to everything the model does:

- **Citations are checked.** An arXiv id stays in the answer only if a tool
  returned that paper during the conversation.
- **Quotes are capped** at 50 words each and three per paper in an answer.
- **Papers are treated as untrusted.** Their text reaches the model marked as
  data, and every tool is read-only, so an instruction hidden in a paper cannot
  change or delete anything on the server.

## What is in it

- **RAG Demo** (`/demo`): 1,046 indexed papers, a PDF reader, and the agent
  panel beside them.
- **Explore** (`/`): a filterable list over all 78,024 catalog rows.
- **Citations** (`/citations`) and **Category trends** (`/trends`): what the
  sample cites most, and arXiv's own category counts by month.
- **Benchmarks** (`/benchmarks`): the retrieval benchmark above, per method, per
  question type and per query.

## Layout

| Path | What it holds |
|---|---|
| `backend/` | FastAPI app, the agent loop and its tools, ingest (chunk, embed, index) |
| `frontend/` | Next.js static export: the pages above |
| `evals/` | Golden set, retrieval eval runner, the committed run |
| `collector/` | Corpus acquisition from the Kaggle arXiv snapshot and the Google-hosted PDF mirror |
| `deploy/` | Docker Compose for the API and Caddy; runbook in [`deploy/README.md`](deploy/README.md) |
| `docs/` | Design spec, architecture map, mockups |

The design spec is the source of truth:
[`docs/superpowers/specs/2026-07-04-agentic-rag-design.md`](docs/superpowers/specs/2026-07-04-agentic-rag-design.md),
with its decision log in [`DECISIONS.md`](DECISIONS.md). The project was built
with coding agents; their contract is [`AGENTS.md`](AGENTS.md).

## Running it

Needs [uv](https://docs.astral.sh/uv/), [pnpm](https://pnpm.io/),
[just](https://github.com/casey/just), Docker, and an
[OpenRouter](https://openrouter.ai/) key.

1. Build a corpus: `just setup`, then the collector recipes in
   [`collector/README.md`](collector/README.md), then `just text`, `just
   citations`, `just frontier` and `just index`. Data lands in `corpus/`,
   which is never committed.
2. `cp deploy/.env.example deploy/.env` and fill it in.
3. `just deploy` serves the app on `127.0.0.1:8420`.

`just check` runs the full lint, type and test gate, the same one CI runs.

## Papers and license

The code is MIT licensed (see [`LICENSE`](LICENSE)). It depends on PyMuPDF,
which is AGPL-3.0, so a running copy of the app must offer users its source;
[`NOTICE`](NOTICE) says how. The papers are not part
of this repo and keep their own licenses: the app reads them from arXiv's
public mirror, links PDFs to arxiv.org at a pinned version, and quotes at
most 50 words, three times per paper, per answer. The golden set commits
questions and chunk ids, not passage text.

Thank you to arXiv for use of its open access interoperability.
