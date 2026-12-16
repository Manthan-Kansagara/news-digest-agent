# Personal News Digest Agent

A full-stack personal news ingestion, LangGraph verification & HITL, hybrid Archive RAG, story clustering, FastMCP, and multi-channel delivery system.

## Features

- **Conditional HTTP fetching & failure backoff:** Uses `ETag` and `Last-Modified` (`If-None-Match` / `If-Modified-Since`), per-source error isolation, and exponential backoff for failing feeds.
- **SSRF-safe feed discovery:** Validates user-supplied URLs (`http`/`https` only, blocks private/loopback/link-local/metadata IP ranges, unwraps public NAT64 IPv6 prefixes safely, re-checks every redirect), discovers `<link rel="alternate">` feeds, and previews the latest 3 titles.
- **Multi-stage extraction:** Uses `trafilatura` behind an `Extractor` interface, falling back to RSS `<content>`/`<summary>` text and then title-and-link only.
- **Strict deduplication:** Deduplicates by `(source_id, guid)`, canonical URL, and SHA-256 content hash, plus `digest_items` and `deliveries.idempotency_key` tracking.
- **LangGraph summarize-verify-retry & HITL approvals:**
  - `summarize -> verify (LLM faithfulness judge) -> (pass | retry once with summary_v2 | extractive fallback)`
  - LangGraph `interrupt()` approvals for bot-added sources (`pending_approval`) and optional pre-send digest confirmation (`require_digest_approval`).
- **Embeddings, story grouping & personalization:** Embeds `title + first paragraph` (`text-embedding-3-small` / `pgvector`), merges matching stories into clusters (`Also covered by: ...`), updates per-source and per-topic weights from 👍/👎 feedback, and explains every selection (`Why this item`).
- **Hybrid Archive Q&A (RAG):** `POST /ask` and Telegram `/ask <question>` combine `pgvector` + PostgreSQL full-text search via Reciprocal Rank Fusion (RRF), returning answers with citations or abstaining cleanly when evidence is missing.
- **FastMCP Server:** Exposes `list_sources`, `get_today_digest`, `search_articles`, and `ask_archive_question`, plus approval-gated `add_source` and `pause_source` (returning `403` without a valid `approval_reference`).
- **Weekly roll-ups, Langfuse & Telegram/Email:** 7-day top-stories roll-up (`--weekly` / `POST /digests/weekly`), Langfuse tracing (`LANGFUSE_BASE_URL`), Resend email, and Telegram webhook bot.

## Evaluation Results

Live evaluation on the `held_out` split (`summaries_v1.jsonl`, `--limit 4`) comparing `gpt-6-luna` and `gpt-5.6-luna` across `summary_v1`, `summary_v2`, and the LangGraph verify-retry pipeline:

| Experiment | Faithfulness | Coverage | Conciseness | Schema Valid | Abstention | Avg Latency (s) | Cost (USD) |
|---|---:|---:|---:|---:|---:|---:|---:|
| `gpt-6-luna` (`summary_v1`, direct) | 95.0% | 66.7% | 100.0% | 100.0% | 100.0% | 12.218 | $0.00034 |
| `gpt-6-luna` (`summary_v2`, direct) | 93.8% | 100.0% | 100.0% | 100.0% | 100.0% | 5.680 | $0.00042 |
| `gpt-6-luna` (`summary_v2`, `graph+verify`) | 100.0% | 75.0% | 100.0% | 100.0% | 100.0% | 8.317 | $0.00307 |
| `gpt-5.6-luna` (`summary_v1`, direct) | 90.8% | 91.7% | 100.0% | 100.0% | 100.0% | 8.084 | $0.00097 |
| `gpt-5.6-luna` (`summary_v2`, direct) | 95.0% | 100.0% | 100.0% | 100.0% | 100.0% | 6.721 | $0.00112 |
| `gpt-5.6-luna` (`summary_v2`, `graph+verify`) | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% | 6.954 | $0.00282 |

- **Clustering (`text-embedding-3-small`, `threshold=0.82`):** **100.0% precision**, **50.0% recall**, **66.7% F1**
- **Archive Q&A (`archive_qa_v1.jsonl`, 30 questions, offline benchmark):** **100.0% source hit rate**, **85.0% answer correctness**, **90.0% abstention accuracy**

Run evaluations yourself:

```powershell
# $0 deterministic offline evaluations
uv run python -m newsdigest.evals.run_eval --offline --split all --no-save
uv run python -m newsdigest.evals.run_eval --eval-rag --offline

# Live OpenAI evaluations
uv run python -m newsdigest.evals.run_eval --models gpt-6-luna,gpt-5.6-luna --split held_out --limit 4
uv run python -m newsdigest.evals.run_eval --tune-clustering
```

## Quickstart (Local)

```powershell
uv sync --python 3.12
Copy-Item .env.example .env
uv run alembic upgrade head
```

Start the API, React dashboard, and (optional) FastMCP server:

```powershell
# Terminal 1 (FastAPI)
uv run uvicorn newsdigest.api.main:app --reload --port 8000

# Terminal 2 (Frontend)
cd frontend
npm install
npm run dev

# Terminal 3 (FastMCP server over stdio or HTTP)
uv run python -m newsdigest.mcp_server.server
# or: uv run python -m newsdigest.mcp_server.server --transport http --port 8001
```

## Tests & Quality Checks

```powershell
uv run ruff check src tests scripts alembic
uv run mypy src
uv run pytest -v

cd frontend
npm run build
npm test
```
