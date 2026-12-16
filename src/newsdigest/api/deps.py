"""FastAPI dependencies for configuration, DB sessions, and current user."""

from collections.abc import Iterator

import httpx
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session, sessionmaker

from newsdigest.api.auth.security import AuthError, decode_access_token
from newsdigest.config import Settings, get_settings
from newsdigest.db.models import User
from newsdigest.db.session import build_engine, create_session_factory, init_db

_bearer_scheme = HTTPBearer(auto_error=False)


def get_app_settings(request: Request) -> Settings:
    """Return Settings attached to app.state or fallback to get_settings()."""
    state_settings = getattr(request.app.state, "settings", None)
    return state_settings if isinstance(state_settings, Settings) else get_settings()


def get_session_factory(request: Request) -> sessionmaker[Session]:
    """Return or lazily initialize the app's SQLAlchemy session factory."""
    factory = getattr(request.app.state, "session_factory", None)
    if factory is not None:
        return factory  # type: ignore[no-any-return]
    settings = get_app_settings(request)
    engine = build_engine(settings.database_url)
    if settings.database_url.startswith("sqlite"):
        init_db(engine)
    factory = create_session_factory(engine)
    request.app.state.session_factory = factory
    return factory


def get_db(
    session_factory: sessionmaker[Session] = Depends(get_session_factory),
) -> Iterator[Session]:
    """Yield a transactional SQLAlchemy Session per request."""
    session = session_factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_http_client(request: Request) -> Iterator[httpx.Client]:
    """Yield an injected httpx.Client (in tests) or create a fresh short-lived client."""
    injected = getattr(request.app.state, "http_client", None)
    if injected is not None:
        yield injected
        return
    with httpx.Client() as client:
        yield client


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> User:
    """Authenticate the Bearer JWT and return the active User."""
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authentication token.",
        )
    try:
        user_id = decode_access_token(credentials.credentials, settings)
    except AuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
        ) from exc

    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found.",
        )
    return user
