"""Telegram webhook endpoint verified by secret token header."""

import hmac
import socket
from typing import Any

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from newsdigest.api.deps import get_app_settings, get_db, get_http_client
from newsdigest.bot.telegram_handlers import process_telegram_update
from newsdigest.config import Settings
from newsdigest.sources.url_safety import ResolverFn

router = APIRouter(prefix="/telegram", tags=["telegram"])


@router.post("/webhook")
async def telegram_webhook(
    request: Request,
    x_telegram_secret: str | None = Header(
        default=None, alias="X-Telegram-Bot-Api-Secret-Token"
    ),
    db: Session = Depends(get_db),
    http_client: httpx.Client = Depends(get_http_client),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, str]:
    """Handle incoming Telegram updates after verifying the webhook secret header."""
    expected = settings.telegram_webhook_secret
    if not expected or not x_telegram_secret or not hmac.compare_digest(
        x_telegram_secret, expected
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid Telegram webhook secret token.",
        )

    payload: dict[str, Any] = await request.json()
    resolver: ResolverFn = getattr(request.app.state, "url_resolver", None) or socket.getaddrinfo
    outcome = process_telegram_update(
        update=payload,
        db=db,
        http_client=http_client,
        settings=settings,
        resolver=resolver,
        llm_client=getattr(request.app.state, "llm_client", None),
        embedder=getattr(request.app.state, "embedder", None),
    )
    return {"status": outcome}
