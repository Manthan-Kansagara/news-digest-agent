"""Authentication routes: register, login, rotating refresh, and logout."""

import secrets

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from newsdigest.api.auth.security import (
    REFRESH_COOKIE_NAME,
    AuthError,
    create_access_token,
    hash_password,
    issue_refresh_token,
    revoke_refresh_token,
    rotate_refresh_token,
    verify_password,
)
from newsdigest.api.deps import get_app_settings, get_current_user, get_db
from newsdigest.api.schemas import (
    AccountDeleteRequest,
    AccountUpdateRequest,
    AuthCredentials,
    AuthResponse,
    PasswordChangeRequest,
    UserProfile,
)
from newsdigest.config import Settings
from newsdigest.db.cleanup import delete_user_tree
from newsdigest.db.models import User

router = APIRouter(prefix="/auth", tags=["auth"])


def to_user_profile(user: User) -> UserProfile:
    """Convert an ORM User into a public UserProfile schema."""
    return UserProfile(
        id=user.id,
        email=user.email,
        timezone=user.timezone,
        digest_time=user.digest_time,
        summary_style=user.summary_style,
        max_items=user.max_items,
        email_enabled=user.email_enabled,
        telegram_enabled=user.telegram_enabled,
        require_digest_approval=user.require_digest_approval,
        daily_lookback_hours=user.daily_lookback_hours,
        auto_schedule_enabled=user.auto_schedule_enabled,
        last_scheduled_digest_date=user.last_scheduled_digest_date,
        extra_email_recipients=list(user.extra_email_recipients or []),
        topic_weights=dict(user.topic_weights or {}),
        telegram_linked=user.telegram_chat_id is not None,
        telegram_link_token=user.telegram_link_token,
    )


def _set_refresh_cookie(response: Response, raw_token: str, settings: Settings) -> None:
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=raw_token,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
        max_age=settings.jwt_refresh_days * 86400,
    )


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(
    payload: AuthCredentials,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> AuthResponse:
    """Create a new user account and set a rotating httpOnly refresh cookie."""
    normalized_email = payload.email.strip().lower()
    existing = db.scalar(select(User).where(User.email == normalized_email))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    user = User(
        email=normalized_email,
        password_hash=hash_password(payload.password),
        telegram_link_token=secrets.token_urlsafe(12),
    )
    db.add(user)
    db.flush()

    access_token = create_access_token(user.id, settings)
    refresh_raw = issue_refresh_token(db, user.id, settings)
    _set_refresh_cookie(response, refresh_raw, settings)
    return AuthResponse(access_token=access_token, user=to_user_profile(user))


@router.post("/login", response_model=AuthResponse)
def login(
    payload: AuthCredentials,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> AuthResponse:
    """Verify email/password and issue access + rotating refresh tokens."""
    normalized_email = payload.email.strip().lower()
    user = db.scalar(select(User).where(User.email == normalized_email))
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    if not user.telegram_link_token:
        user.telegram_link_token = secrets.token_urlsafe(12)

    access_token = create_access_token(user.id, settings)
    refresh_raw = issue_refresh_token(db, user.id, settings)
    _set_refresh_cookie(response, refresh_raw, settings)
    return AuthResponse(access_token=access_token, user=to_user_profile(user))


@router.post("/refresh", response_model=AuthResponse)
def refresh(
    response: Response,
    refresh_token: str | None = Cookie(default=None, alias=REFRESH_COOKIE_NAME),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> AuthResponse:
    """Rotate the httpOnly refresh cookie and return a fresh access token."""
    if not refresh_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing refresh token cookie.",
        )
    try:
        user, new_raw = rotate_refresh_token(db, refresh_token, settings)
    except AuthError as exc:
        response.delete_cookie(key=REFRESH_COOKIE_NAME, path="/")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
        ) from exc

    access_token = create_access_token(user.id, settings)
    _set_refresh_cookie(response, new_raw, settings)
    return AuthResponse(access_token=access_token, user=to_user_profile(user))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    response: Response,
    refresh_token: str | None = Cookie(default=None, alias=REFRESH_COOKIE_NAME),
    db: Session = Depends(get_db),
) -> None:
    """Revoke the current refresh token and clear its cookie."""
    if refresh_token:
        revoke_refresh_token(db, refresh_token)
    response.delete_cookie(key=REFRESH_COOKIE_NAME, path="/")


@router.patch("/account", response_model=UserProfile)
def update_account_email(
    payload: AccountUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserProfile:
    """Update the authenticated user's email address."""
    normalized = payload.email.strip().lower()
    if normalized != current_user.email:
        existing = db.scalar(select(User).where(User.email == normalized))
        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email already exists.",
            )
        current_user.email = normalized
        db.flush()
    return to_user_profile(current_user)


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    payload: PasswordChangeRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Verify current password and update password hash."""
    if not verify_password(payload.current_password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Current password is incorrect.",
        )
    current_user.password_hash = hash_password(payload.new_password)
    db.flush()


@router.delete("/account", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(
    payload: AccountDeleteRequest,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Permanently delete the authenticated user's account and all associated data."""
    if not verify_password(payload.password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Password is incorrect.",
        )
    delete_user_tree(db, current_user.id)
    response.delete_cookie(key=REFRESH_COOKIE_NAME, path="/")
