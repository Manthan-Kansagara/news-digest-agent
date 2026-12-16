# Personal News Digest Agent

[![CI](https://github.com/Manthan-Kansagara/news-digest-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/Manthan-Kansagara/news-digest-agent/actions/workflows/ci.yml)
[![Daily Digest](https://github.com/Manthan-Kansagara/news-digest-agent/actions/workflows/digest.yml/badge.svg)](https://github.com/Manthan-Kansagara/news-digest-agent/actions/workflows/digest.yml)

A full-stack personal news briefing app that turns your chosen websites and feeds into verified daily summaries delivered by Email and Telegram, with flexible lookback windows (`24h`, `2d`, `1w`, `1m`), searchable archive Q&A, quality telemetry, and an MCP interface.

## Features Built

- **News Feed Sources & Safety:** Subscribe by pasting a website or feed URL. Validates URLs against private/internal IPs (SSRF protection), previews 3 recent headlines before adding, supports conditional HTTP (`ETag` / `Last-Modified`), tracks source failures with backoff, and includes a `robots.txt`-aware public webpage/sitemap fallback (with optional CSS section rule) for sites without RSS feeds.
- **Verified AI Summaries:** Uses a LangGraph `summarize -> verify -> retry -> original-excerpt fallback` workflow with content-hash deduplication and per-run cost caps (`MAX_RUN_COST_USD`) so claims stay faithful to the source text.
- **Duration Windows & Daily Scheduling:** Configure your preferred daily digest time, timezone, and daily feed cutoff (`24h`, `2 days`, `1 week`, `1 month`, or all unsent) directly in **Settings**, or trigger instant `24 Hours`, `2 Days`, `1 Week`, and `1 Month` archive roll-ups from **Digests**.
- **Story Clustering & Personalization:** Embeds articles (`text-embedding-3-small` / `pgvector`), groups duplicate coverage across publications (`Also covered by`), re-ranks based on 👍/👎 ratings, and displays why each item was selected.
- **Archive Q&A & Quality Telemetry:** Ask questions over your past news (`Ask Archive` web tab & Telegram `/ask`) with source citations and abstention when evidence is missing, plus inspect faithfulness, run cost, and source reliability charts in the **Quality** tab.
- **Email, Group Broadcast & Telegram Bot:** Delivers via Resend or Gmail SMTP (`EMAIL_PROVIDER=gmail`), supports a comma-separated group broadcast list in **Settings**, supports optional pre-send digest approval, sends 3-day Telegram health alerts, and exposes interactive Telegram commands (`/start`, `/today`, `/digest 24h|2d|7d|30d`, `/week`, `/sources`, `/add`, `/pause`, `/ask`).
- **Multi-User Auth & Light/Dark UI:** JWT + rotating `HttpOnly` refresh cookies, per-user isolation, account email/password management & account deletion, and a toggleable Light/Dark interface.
- **FastMCP Server:** Exposes read tools (`list_sources`, `get_today_digest`, `search_articles`, `ask_archive_question`) and approval-gated write tools (`add_source`, `pause_source`).

## Current Limitations & Future Work

- **Resend sandbox single-recipient rule:** Resend's shared `onboarding@resend.dev` sender only delivers to your single verified Resend account email. To email multiple users or a broadcast list, verify a custom domain in Resend (`EMAIL_FROM`) or configure `EMAIL_PROVIDER=gmail` with an App Password.
- **Public content only:** Paywalled, login-protected, or `robots.txt`-disallowed pages are not scraped or bypassed; websites without feeds fall back to public HTML links/sitemaps only when allowed.
- **Future optional extensions (not yet built):** WhatsApp Cloud API delivery, Chrome browser extension, forwarded email newsletter ingestion, and an n8n workflow integration.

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
uv run mypy src scripts
uv run pytest -v

cd frontend
npm run build
npm test
npx playwright test --reporter=list
```
