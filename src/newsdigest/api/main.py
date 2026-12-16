"""FastAPI application factory and health endpoint."""

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session

from newsdigest.api.deps import get_db
from newsdigest.api.routers import ask, auth, digests, internal, settings, sources, telegram
from newsdigest.config import Settings, get_settings


def create_app(app_settings: Settings | None = None) -> FastAPI:
    """Build and configure the FastAPI application."""
    cfg = app_settings or get_settings()
    app = FastAPI(title="Personal News Digest Agent API", version="0.2.0")
    app.state.settings = cfg

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list(),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health", tags=["health"])
    def health(db: Session = Depends(get_db)) -> dict[str, str]:
        """Verify API process and database connectivity."""
        db.execute(text("SELECT 1"))
        return {"status": "ok"}

    app.include_router(auth.router)
    app.include_router(sources.router)
    app.include_router(digests.router)
    app.include_router(ask.router)
    app.include_router(settings.router)
    app.include_router(internal.router)
    app.include_router(telegram.router)

    return app


app = create_app()
