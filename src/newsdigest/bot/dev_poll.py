"""Local-only Telegram long-polling helper for testing without a public webhook URL.

Usage:
    uv run python -m newsdigest.bot.dev_poll
"""

import logging
import time

import httpx

from newsdigest.bot.telegram_handlers import process_telegram_update
from newsdigest.config import get_settings
from newsdigest.db.session import build_engine, create_session_factory, init_db, session_scope
from newsdigest.delivery.telegram import TELEGRAM_API_BASE

logger = logging.getLogger(__name__)


def main() -> None:
    settings = get_settings()
    if not settings.telegram_bot_token:
        raise SystemExit("Set TELEGRAM_BOT_TOKEN in .env before starting dev_poll.")

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    )
    engine = build_engine(settings.database_url)
    if settings.database_url.startswith("sqlite"):
        init_db(engine)
    session_factory = create_session_factory(engine)

    base = f"{TELEGRAM_API_BASE}/bot{settings.telegram_bot_token}"
    offset = 0
    logger.info("Starting local Telegram polling loop (Ctrl+C to stop)...")

    with httpx.Client() as client:
        # Ensure no stale webhook blocks getUpdates during local polling
        client.post(f"{base}/deleteWebhook", timeout=10.0)
        while True:
            try:
                resp = client.get(
                    f"{base}/getUpdates",
                    params={"timeout": 25, "offset": offset},
                    timeout=35.0,
                )
                resp.raise_for_status()
                updates = resp.json().get("result") or []
                for upd in updates:
                    offset = max(offset, int(upd["update_id"]) + 1)
                    with session_scope(session_factory) as session:
                        outcome = process_telegram_update(
                            update=upd,
                            db=session,
                            http_client=client,
                            settings=settings,
                        )
                    logger.info("Processed update_id=%s -> %s", upd["update_id"], outcome)
            except KeyboardInterrupt:
                logger.info("Stopped polling.")
                break
            except Exception as exc:
                logger.warning("Polling error: %s", exc)
                time.sleep(3.0)


if __name__ == "__main__":
    main()
