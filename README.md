# Personal News Digest Agent

[![CI](https://github.com/Manthan-Kansagara/news-digest-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/Manthan-Kansagara/news-digest-agent/actions/workflows/ci.yml)
[![Daily Digest](https://github.com/Manthan-Kansagara/news-digest-agent/actions/workflows/digest.yml/badge.svg)](https://github.com/Manthan-Kansagara/news-digest-agent/actions/workflows/digest.yml)

[Live Demo](https://news-digest-agent-nine.vercel.app/) · [Live API Health](https://news-digest-agent.onrender.com/health) · [GitHub Repository](https://github.com/Manthan-Kansagara/news-digest-agent)

> **Live Demo Note:** The backend API is hosted on Render's free tier (`https://news-digest-agent.onrender.com`), which spins down when idle and takes roughly **50–60 seconds to wake up** on the first request.

A full-stack personal news briefing app that turns your chosen websites and feeds into verified daily summaries delivered by Email and Telegram, with flexible lookback windows (`24h`, `2d`, `1w`, `1m`), story clustering, quality telemetry, and an MCP interface.

## Features Built

- **News Feed Sources & Safety:** Subscribe by pasting a website or feed URL. Validates URLs against private/internal IPs (SSRF protection), previews 3 recent headlines before adding, supports conditional HTTP (`ETag` / `Last-Modified`), tracks source failures with exponential backoff, and includes a `robots.txt`-aware public webpage/sitemap fallback (with optional CSS section rule) for sites without RSS feeds.
- **Verified AI Summaries:** Uses a LangGraph `summarize -> verify -> retry -> original-excerpt fallback` workflow with content-hash deduplication and per-run cost caps (`MAX_RUN_COST_USD`) so claims stay faithful to the source text.
- **Duration Windows & Daily Scheduling:** Configure your preferred daily digest time, timezone, and daily feed cutoff (`24h`, `2 days`, `1 week`, `1 month`, or all unsent) directly in **Settings**, or trigger instant `24 Hours`, `2 Days`, `1 Week`, and `1 Month` archive roll-ups from **Digests**. Runs automatically via a GitHub Actions cron job every 30 minutes (`0,30 * * * *`) using `--due-only`.
- **Story Clustering & Personalization:** Embeds articles (`text-embedding-3-small` / `pgvector`), groups duplicate coverage across publications (`Also covered by`), re-ranks based on 👍/👎 ratings, and displays why each item was selected.
- **Quality Telemetry Dashboard:** Inspect per-digest faithfulness, tracked API spend, and source failure rates via interactive charts in the **Quality** tab, plus run execution logs in **Job Runs**.
- **Email, Group Broadcast & Telegram Bot:** Delivers via Resend or Gmail SMTP (`EMAIL_PROVIDER=gmail`), supports a comma-separated group broadcast list in **Settings**, supports optional pre-send digest approval (web dashboard or Telegram inline buttons), sends 3-day Telegram health alerts, and exposes interactive Telegram commands (`/start`, `/today`, `/digest 24h|2d|7d|30d`, `/week`, `/sources`, `/add`, `/pause`).
- **Auth & Themeable UI:** Argon2 password hashing, JWT access tokens + rotating `HttpOnly` refresh cookies, per-user data isolation, account email/password management & account deletion, and a toggleable Light/Dark interface.
- **FastMCP Server:** Exposes 4 read tools (`list_sources`, `get_today_digest`, `search_articles`, `ask_archive_question`) and 2 approval-gated write tools (`add_source`, `pause_source`).

## Experimental & Current Limitations

- **Archive Q&A (Experimental / In Development):** Hybrid RAG Q&A over saved digests (`Ask Archive` web tab & Telegram `/ask`) with `[1]` citations and abstention is implemented behind an experimental interface while live user testing and real-query validation continue.
- **Resend sandbox single-recipient rule (Multi-User Email Limitation):** Although user accounts and per-user data isolation are implemented, Resend's shared `onboarding@resend.dev` sender only delivers to the single verified Resend account email. Sending emails to multiple registered users or a group broadcast list requires verifying a custom domain in Resend (`EMAIL_FROM`) or configuring `EMAIL_PROVIDER=gmail` with an App Password.
- **Render free-tier cold starts:** First requests after inactivity take ~50–60s to wake the API container.
- **Public content only:** Paywalled, login-protected, or `robots.txt`-disallowed pages are not scraped or bypassed; websites without feeds fall back to public HTML links/sitemaps only when allowed.
- **Future optional extensions (not yet built):** WhatsApp Cloud API delivery, Chrome browser extension, forwarded email newsletter ingestion, and an n8n workflow integration.

## Evaluation Results

Live evaluation across the **28-article `held_out` split** (`summaries_v1.jsonl`: `60` labeled articles total — `32 dev`, `28 held_out`, including `6` `insufficient_text` cases), comparing `gpt-6-luna` and `gpt-5.6-luna` across `summary_v1`, `summary_v2`, and the LangGraph verify-retry pipeline:

| Experiment | Faithfulness | Coverage | Conciseness | Schema Valid | Abstention | Avg Latency (s) | Cost (USD) |
|---|---:|---:|---:|---:|---:|---:|---:|
| `gpt-6-luna` (`summary_v1`, direct) | 89.2% | 77.4% | 100.0% | 100.0% | 100.0% | 6.517 | $0.00259 |
| `gpt-6-luna` (`summary_v2`, direct) | 94.0% | 98.8% | 100.0% | 100.0% | 100.0% | 6.438 | $0.00335 |
| `gpt-6-luna` (`summary_v2`, `graph+verify`) | 97.7% | 96.4% | 100.0% | 100.0% | 100.0% | 6.918 | $0.01761 |
| `gpt-5.6-luna` (`summary_v1`, direct) | 82.3% | 83.3% | 100.0% | 100.0% | 100.0% | 7.174 | $0.00605 |
| `gpt-5.6-luna` (`summary_v2`, direct) | 90.5% | 100.0% | 100.0% | 100.0% | 100.0% | 7.152 | $0.00710 |
| `gpt-5.6-luna` (`summary_v2`, `graph+verify`) | 94.2% | 85.7% | 100.0% | 100.0% | 100.0% | 8.931 | $0.02737 |

- **Clustering (`text-embedding-3-small`, 30 `dev` pairs tuned -> 20 unseen `held_out` pairs):** Tuning on the `30` `dev` pairs selected cosine threshold **`0.74`** (`100.0%` precision, `100.0%` recall, `100.0%` F1 on `dev`). Evaluated on the **20 unseen `held_out` test pairs** (`10` same-story, `10` different), `threshold=0.74` achieved **100.0% precision**, **70.0% recall**, **82.35% F1** (improving over `30.0%` recall / `46.15%` F1 at `0.82`).
- **Archive Q&A — Experimental (`archive_qa_v1.jsonl`, 30 questions, live `text-embedding-3-small` + `gpt-6-luna`):** **100.0% source hit rate**, **100.0% answer correctness**, **100.0% abstention accuracy** (synthetic Q&A set; end-to-end production validation in progress).

Run evaluations yourself:

```powershell
# $0 deterministic offline evaluations
uv run python -m newsdigest.evals.run_eval --offline --split all --no-save
uv run python -m newsdigest.evals.run_eval --eval-rag --offline

# Live OpenAI evaluations
uv run python -m newsdigest.evals.run_eval --tune-clustering --split dev
uv run python -m newsdigest.evals.run_eval --models gpt-6-luna,gpt-5.6-luna --split held_out --threshold 0.74
uv run python -m newsdigest.evals.run_eval --eval-rag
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

GitHub Actions CI (`.github/workflows/ci.yml`) runs automatically **on every push and pull request to `main`** (`ruff`, strict `mypy`, Alembic migration verification, `59` pytest backend tests, `7` Vitest frontend unit tests, and Playwright Chromium E2E).

```powershell
uv run ruff check src tests scripts alembic
uv run mypy src scripts
uv run pytest -v

cd frontend
npm run build
npm test
npx playwright test --reporter=list
```
