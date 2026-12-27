# askRAG

askRAG answers questions about computer science papers from arXiv. An AI agent
searches a collection of papers, reads the passages it finds, and writes an
answer that cites them.

This design is called agentic retrieval-augmented generation (RAG). Retrieval
means that the model answers from passages it has looked up. Agentic means that
the model decides what to look up, and when it has enough to answer.

## Benchmarks

![The retrieval benchmark page](docs/screenshots/benchmarks.png)

The benchmark compares ways of searching the papers. For each question, it
checks whether the right passages are among the ten that the agent would read.
The agent uses the method in the table called Hybrid + rerank. The test ran in
October 2026, on the papers indexed at that time.

<!-- retrieval-evals:start -->
The test has 93 questions about 1,046 indexed papers, which are split into 51,932 passages. One language model wrote the questions and a second model checked them. The result of each question is saved in `0a4464659e57.jsonl`.

| Search method | Recall@10 | nDCG@10 | MRR | Paper recall@10 | Recall@50 | Median latency | Cost per question |
|---|---|---|---|---|---|---|---|
| Hybrid + rerank | 90% | 0.79 | 0.77 | 99% | 93% | 735 ms | $0.000659 |
| Hybrid (RRF) | 79% | 0.58 | 0.52 | 94% | 93% | 216 ms | <$0.000001 |
| Keyword (BM25) | 78% | 0.54 | 0.48 | 96% | 89% | 97 ms | $0 |
| Semantic (vector) | 74% | 0.52 | 0.46 | 88% | 82% | 115 ms | <$0.000001 |
| Rewrite + hybrid | 68% | 0.46 | 0.40 | 90% | 91% | 5040 ms | $0.000043 |

The search methods differ in how they find and order passages:

- **Hybrid + rerank** reorders the hybrid results with a model that reads each passage beside the question. It takes the top 50 and uses voyageai/rerank-3-lite through OpenRouter.
- **Hybrid (RRF)** merges the keyword and semantic results with reciprocal rank fusion (RRF).
- **Keyword (BM25)** matches the words of the question, scored with the BM25 formula.
- **Semantic (vector)** matches meaning, by comparing embeddings of the question and the passages.
- **Rewrite + hybrid** has a language model rewrite the question, then runs the hybrid search on it.

The columns measure quality, speed and cost:

- **Recall@10** is the share of a question's expected passages found in the top 10.
- **nDCG@10** and **MRR** are higher when the expected passages are nearer the top. The best possible score is 1.
- **Paper recall@10** is the share of questions with any passage from the right paper in the top 10.
- **Recall@50** is the share found in the top 50. Reranking reorders those 50 passages, so this is the highest Recall@10 it could reach.
- **Median latency** was measured on a 4-core Arm server (Neoverse N1), no GPU. It covers every step of a method, including the embedding API call.
- **Cost per question** is the average amount the model providers billed, for embedding, reranking and rewriting.

The next table has the Recall@10 for each type of question:

| Question type | Questions | Hybrid + rerank | Hybrid (RRF) | Keyword (BM25) | Semantic (vector) | Rewrite + hybrid |
|---|---|---|---|---|---|---|
| **Plain lookup:** asks what one passage says | 26 | 100% | 100% | 96% | 92% | 85% |
| **Named term:** uses an acronym, model or benchmark name | 9 | 100% | 89% | 100% | 78% | 89% |
| **Two passages:** needs two passages of one paper, and finding one scores half | 10 | 70% | 55% | 45% | 60% | 60% |
| **Table or math:** is answered by a table or an equation | 20 | 85% | 80% | 75% | 70% | 60% |
| **Unfamiliar wording:** describes the idea without the paper's own terms | 28 | 89% | 64% | 68% | 64% | 54% |

Unfamiliar wording questions avoid every word of their passage that appears in 500 or fewer passages, so keyword search can match only common words.

With 93 questions, one question moves a score by 1.1 points, so gaps under about 5 points are noise.
<!-- retrieval-evals:end -->

The saved results are in [`evals/runs/`](evals/runs/). The command `just
eval-publish` writes this section and the site's benchmark page from them.

## Architecture

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/diagrams/architecture-dark.svg">
  <img src="docs/diagrams/architecture-light.svg" alt="askRAG architecture. A question goes to the agent, which works in a loop with four tools (Drive UI, Metadata, Read and Search) and returns an answer. Behind the Search tool is the RAG pipeline: papers are split into chunks, indexed for keyword and vector search, and the two result lists are fused and reranked.">
</picture>

askRAG has two parts. The agent decides what to look up. The RAG pipeline finds
the passages that the agent asks for.

### RAG pipeline

1. **Chunks.** Each paper's text is split at its section headings into passages,
   called chunks, of up to about 1,000 tokens (roughly 700 words). Neighboring
   chunks overlap by 15%. A chunk keeps its section and page numbers, so an
   answer can cite the exact place. One more chunk per paper has the title and
   abstract.
2. **Keyword and vector indexes.** Every chunk goes into two indexes. The
   keyword index finds exact terms, such as a method's name. It uses BM25, a
   standard formula for ranking keyword matches, in SQLite. The vector index
   finds passages that say the same thing in different words. It compares
   embeddings, which are lists of numbers that represent the meaning of a text.
   The embeddings come from the model pplx-embed-v1-0.6b and are stored in
   Chroma, a vector database.
3. **Fusion.** A search asks each index for its best 50 chunks. Reciprocal rank
   fusion merges the two lists by position, so a chunk that both indexes rank
   highly rises to the top.
4. **Rerank.** The model Voyage rerank-3-lite reads the query beside each of the
   top 50 fused chunks and picks the 10 that the agent gets.

If the vector index or the reranker is unavailable, the search runs without it.

### Agent loop

The model starts with the question and has to find its own evidence:

1. The model reads the question and calls up to four tools at once.
2. The server checks that each call has valid arguments, runs it, and adds the
   result to the conversation.
3. The model reads the results. It then calls more tools, for example to reword
   a search or read a paper in depth, or it writes the answer.
4. After eight rounds of tool calls or 80,000 new tokens, the server takes the
   tools away and the model answers from what it has found.

| Tool | What it does |
|---|---|
| Search (`search_corpus`) | Runs the RAG pipeline and returns the best passages |
| Read (`read_paper`) | Returns the text of one paper, or of a page range in it |
| Metadata (`query_metadata`) | Counts papers and looks up facts such as year, category and license |
| Drive UI (`drive_ui`) | Opens a paper, jumps to a page or filters the list on the reader's screen |

The loop is plain Python, written without an agent framework, in
[`backend/askrag/agent/loop.py`](backend/askrag/agent/loop.py). The server
applies three rules to everything the model does:

- **Citations are checked.** The arXiv number of a paper stays in the answer
  only if a tool returned that paper during the conversation.
- **Quotes are capped** at 50 words each, and at three per paper in an answer.
- **Papers are treated as untrusted.** Their text reaches the model marked as
  data, and every tool is read-only, so an instruction hidden in a paper cannot
  change or delete anything on the server.

## Website pages

The paper counts below are from December 2026.

| Page | What it shows |
|---|---|
| Explore (`/`) | A list of the 89,628 papers in the catalog, with filters |
| Citations (`/citations`) | The works that the collected papers cite most |
| Trends (`/trends`) | The number of papers on arXiv per category and month |
| Map (`/map`) | The papers placed by the similarity of their abstracts |
| RAG Demo (`/demo`) | The 1,292 papers that the agent can search, a PDF reader, and the agent when it is turned on |
| Benchmarks (`/benchmarks`) | The benchmark above, with the result of each question |
| Architecture (`/architecture`) | Diagrams of the RAG pipeline and the agent |

## Repository layout

| Path | Contents |
|---|---|
| `backend/` | The API server, the agent and its tools, and the code that prepares papers for search |
| `frontend/` | The website, built with Next.js |
| `evals/` | The benchmark: its questions, the code that runs it, and the saved results |
| `collector/` | The code that downloads papers from public arXiv copies on Kaggle and Google Cloud |
| `deploy/` | The Docker setup, with instructions in [`deploy/README.md`](deploy/README.md) |
| `docs/` | The design documents |

The [design document](docs/superpowers/specs/2026-07-04-agentic-rag-design.md)
describes how each part works and why. [`DECISIONS.md`](DECISIONS.md) lists
later decisions by date. The project was built with AI coding agents, which
follow the instructions in [`AGENTS.md`](AGENTS.md).

## Local setup

askRAG needs [uv](https://docs.astral.sh/uv/) for Python,
[pnpm](https://pnpm.io/) for JavaScript, [just](https://github.com/casey/just)
for running commands, and Docker. It also needs an API key from
[OpenRouter](https://openrouter.ai/), which serves the embedding and rerank
models.

1. Add the key to `backend/.env` as `OPENROUTER_API_KEY=<your key>`.
2. Run `just setup`, then download papers with `just latest` or another command
   from [`collector/README.md`](collector/README.md).
3. Prepare the papers for search with four commands, in this order:
   - `just text` extracts the text from the PDFs.
   - `just citations` finds which works the papers cite.
   - `just frontier` chooses the papers to index.
   - `just index` splits them into chunks and builds the two indexes.
4. Copy `deploy/.env.example` to `deploy/.env` and fill it in. The comments in
   the file explain each setting. The agent is off by default, and
   `ASKRAG_AGENT_ENABLED=true` with an Anthropic API key turns it on.
5. Run `just deploy`, then open `http://127.0.0.1:8420`.

The papers and indexes are saved in `corpus/`, which Git ignores. `just check`
runs every lint, type check and test, and GitHub runs the same command on each
push to `main`.

## Papers and license

The code has the MIT license (see [`LICENSE`](LICENSE)). It uses PyMuPDF, whose
AGPL-3.0 license requires anyone who runs the app for other people to offer them
its source code (see [`NOTICE`](NOTICE)).

The papers are not part of this repository and keep their own licenses. The app
reads them from a public copy of arXiv and links each PDF to the exact version
on arxiv.org. An answer quotes at most 50 words at a time, and at most three
times per paper. The benchmark's questions are in this repository, and the
passages that answer them are listed by number, without their text.

Thank you to arXiv for use of its open access interoperability.
