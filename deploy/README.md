# Deploying askRAG

Two containers behind one origin (D13): `api` (FastAPI + the agent loop) and
`web` (the Next.js static export served by Caddy, which also proxies `/api`).
The sandbox in the design (D10) is not built; when it is, it is spawned per execution, not run as a service.

```
browser  ->  gateway (Caddy: static site, /api proxy)  ->  API
```

The gateway binds **loopback only** (`127.0.0.1:8420`). How that port reaches
people is up to the host; see "Publishing it" below.

## First deploy

```bash
cp deploy/.env.example deploy/.env   # then fill it in — the salt is required
just deploy                          # build images, seed chroma, start
```

`deploy/.env` must carry a real `ASKRAG_TRACE_IP_HASH_SALT` (`openssl rand -hex
32`) — compose refuses to start without one, because an unsalted IP hash is a
rainbow-table lookup away from being an IP again (§6).

## What is mounted, and what is deliberately not

- `corpus.db` and `models/` — **read-only**. `corpus.db` is opened `mode=ro` by
  construction (D4).
- `chroma/` — copied into a container-private volume on first deploy, because
  Chroma writes to its own SQLite on open. The host snapshot is never opened
  writable (DECISIONS.md 2026-08-11).
- `traces.db` — a named volume, the one writable store (D13).
- `pdfs/` — **not mounted into anything**, and `corpus/` is excluded from every
  build context. §6b holds because the bytes are absent, not because a route
  declines to serve them.

## Everyday commands

```bash
just deploy-logs     # follow the containers
just deploy-down     # stop; volumes (traces, chroma) survive
just deploy-reseed   # rebuild the chroma volume after a re-ingest (D12 refresh)
just deploy-showcase # list recorded runs; `mark <run_id>` replays one you asked yourself
```

Mark a few good runs before turning the agent on: they are what a visitor sees
once the day's live budget is spent (D11). With none marked, the panel says the
budget is spent and answers nothing.

## Backups

`deploy/backup-traces.sh` copies the run history out of the container, checks
the copy, and keeps the last 30 in `~/backups/askrag`. The container cannot
reach that folder. Everything else the stack writes can be rebuilt: the index
copy with `just deploy-reseed`, and the card images on request.

Run it every night from the host's scheduler (cron or a systemd timer). It exits
with an error when a copy is corrupt, or has fewer runs than the fullest one
kept, which is what a wiped history looks like; no old copy is deleted then.

To restore a copy:

```bash
just deploy-down
gunzip -c ~/backups/askrag/traces-<time>.db.gz > /tmp/traces.db
docker run --rm -v askrag_traces:/state -v /tmp/traces.db:/in.db:ro alpine:3.22 sh -c \
  'rm -f /state/traces.db-wal /state/traces.db-shm && cp /in.db /state/traces.db && chown -R 10001:10001 /state'
just deploy
```

## Watching it

`docker compose ps` says whether each container is healthy, and `just
deploy-logs` follows their output (Docker keeps the last 100 MB of each).

To see what happens inside a question, turn on the telemetry viewer: uncomment
the five settings under "telemetry viewer" in `deploy/.env` and `just deploy`.
That adds OpenObserve on `http://127.0.0.1:5080` (user `viewer@askrag.local`).
From another machine, forward the port first:

```bash
ssh -L 5080:127.0.0.1:5080 <host>
```

| Look at | For |
|---|---|
| Traces, then a trace's Thread tab | one question as a conversation: each step, tool call, answer, tokens and cost |
| the same trace's Waterfall tab | where the time went, down to each search leg |
| the same trace's View Logs | the traceback, when it failed |
| AI Observability | all questions together: cost, errors, slowest calls, sessions |
| Logs | questions turned away (`askrag_refusal` names the limit), degraded searches, errors |

A trace's `askrag_run_id` finds the full record in the run history. The viewer
keeps 30 days and is not backed up. If it is down, questions are answered as
usual and their traces are lost.

`just observe-alerts` sends a message to `ASKRAG_ALERT_WEBHOOK_URL` when
something fails, and when the day's spending passes 80% and 100% of its cap. To
keep that address out of `deploy/.env`, export it from
`deploy/private/alert-webhook.sh`, which the recipe sources when it exists. It
cannot tell you the host is down, since it runs there: have something elsewhere
request the home page every few minutes.

## Publishing it

Put any HTTPS reverse proxy in front of the loopback port. Host-specific
pieces go in `deploy/private/`, which is gitignored: `just deploy` layers
`deploy/private/compose.prod.yml` on top of `compose.yml` when it exists, and
the justfile imports `deploy/private/recipes.just`. It also sources
`deploy/private/secrets.sh`, which can export the provider keys from a secret
manager; they win over the ones in `deploy/.env`. A service added there
reaches the gateway at `http://web:8080` over the compose network.

The proxy in front has to:

| Requirement | Why |
|---|---|
| Terminate TLS and redirect HTTP to HTTPS | the gateway speaks plain HTTP |
| Append the visitor's address to `X-Forwarded-For`, or set the header to it | the per-IP budget (D11) takes the rightmost address it does not trust (`askrag/api/client_ip.py`), so a header the client pre-seeded cannot pick someone else's budget |
| Arrive from the compose subnet | Caddy and the API trust that range and nothing else |
| Inject no scripts into pages | the CSP blocks them |
| Rate limit `/thumbs/*`, and `/api/chat` once the agent is on | an uncached thumbnail renders a PDF on the box; a chat turn spends money |

It may cache `/api` GETs, which carry a `Cache-Control` of up to an hour
(`api_cache_control`). Nothing has to purge that cache: `just deploy` stamps a
data version, hashed from the commit and `corpus.db`, onto every API GET
(`?v=`, `lib/api-client.ts`), so a deploy that changes either moves every URL
and the old copies age out unread.

## Disk

`just deploy` rebuilds through BuildKit, whose cache mounts (uv's wheel cache,
pnpm's store) grow by gigabytes across repeated rebuilds — ~17 GB after a
day of iterating, on a box that also holds a 12 GB corpus. When the disk gets
tight:

```bash
docker builder prune -f && docker image prune -f
```

Neither touches the running containers or the tagged images they use; the next
build is just slower.

The corpus itself does not need to live inside the checkout. Point
`ASKRAG_CORPUS_HOST_DIR` in `deploy/.env` at wherever the snapshot is (a
dedicated data volume, say) and leave `corpus/` as a symlink to the same place
so the collector and the ingest recipes, which resolve paths relative to the
repo, keep working. Compose bind-mounts the real path; it never reads the
symlink.

## Refreshing the corpus (D12, as amended)

Prod never runs the ingest chain. Run it where the corpus lives, in this order —
each stage reads the previous one's output, and `build_indexes` is
drop-and-rebuild so it must be last:

```
just citations   # extract the citation graph, resolve what it points at
just frontier    # derive the index manifest, fetch + extract its papers
just index       # chunk, embed, rebuild corpus.db + chroma, then VERIFY
```

`just index` ends with `select_frontier --verify`, which fails if any paper the
landing page names lacks chunks. That check is the deploy gate: a green verify
means every link on the page opens; a red one means visitors would hit dead
ends, so do not ship the snapshot.

Then copy the new `corpus.db` / `chroma/` into place on the host and
`just deploy-reseed`.

## Agent provider

Prod (D3) is Claude Haiku: leave `ASKRAG_AGENT_API_BASE_URL` empty and set
`ANTHROPIC_API_KEY`. A private demo can run the cheap-first seam instead
(OpenRouter + `ASKRAG_SMOKE_MODEL`), so it costs cents. Budget caps
(D11) are enforced server-side either way.
