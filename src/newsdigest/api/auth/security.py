"""Argon2id password hashing, short-lived JWTs, and rotating refresh tokens."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from newsdigest.config import Settings
from newsdigest.db.models import RefreshToken, User, utc_now

_password_hasher = PasswordHasher()
REFRESH_COOKIE_NAME = "refresh_token"


class AuthError(Exception):
    """Raised when credentials or tokens are invalid, expired, or revoked."""


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _password_hasher.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored Argon2id hash."""
    try:
        return _password_hasher.verify(password_hash, plain_password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def create_access_token(user_id: int, settings: Settings) -> str:
    """Issue a short-lived signed JWT access token."""
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.jwt_access_minutes)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str, settings: Settings) -> int:
    """Decode and validate an access token, returning the user_id."""
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
        )
    except jwt.PyJWTError as exc:
        raise AuthError("Invalid or expired access token.") from exc

    if payload.get("type") != "access" or "sub" not in payload:
        raise AuthError("Invalid token payload.")

    try:
        return int(payload["sub"])
    except (TypeError, ValueError) as exc:
        raise AuthError("Invalid token subject.") from exc


def hash_refresh_token(raw_token: str) -> str:
    """Store only the SHA-256 hash of a refresh token in the database."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def issue_refresh_token(session: Session, user_id: int, settings: Settings) -> str:
    """Create and persist a new refresh token, returning the raw secret value."""
    raw_token = secrets.token_urlsafe(48)
    token_hash = hash_refresh_token(raw_token)
    expires_at = utc_now() + timedelta(days=settings.jwt_refresh_days)
    session.add(
        RefreshToken(
            user_id=user_id,
            token_hash=token_hash,
            expires_at=expires_at,
        )
    )
    session.flush()
    return raw_token


def _as_utc(dt: datetime) -> datetime:
    """Ensure SQLite naive datetimes are compared safely as UTC."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def rotate_refresh_token(
    session: Session,
    raw_token: str,
    settings: Settings,
) -> tuple[User, str]:
    """Validate a refresh token, revoke it, and issue a replacement token."""
    token_hash = hash_refresh_token(raw_token)
    existing = session.scalar(select(RefreshToken).where(RefreshToken.token_hash == token_hash))
    if existing is None:
        raise AuthError("Refresh token not recognized.")

    now = utc_now()
    if existing.revoked_at is not None:
        # Reuse of a rotated token indicates possible theft -> revoke all user sessions
        session.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == existing.user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        session.flush()
        raise AuthError("Refresh token has already been used.")

    if _as_utc(existing.expires_at) <= now:
        existing.revoked_at = now
        session.flush()
        raise AuthError("Refresh token has expired.")

    user = session.get(User, existing.user_id)
    if user is None:
        raise AuthError("User not found.")

    new_raw = secrets.token_urlsafe(48)
    new_hash = hash_refresh_token(new_raw)
    existing.revoked_at = now
    existing.replaced_by_token_hash = new_hash
    session.add(
        RefreshToken(
            user_id=user.id,
            token_hash=new_hash,
            expires_at=now + timedelta(days=settings.jwt_refresh_days),
        )
    )
    session.flush()
    return user, new_raw


def revoke_refresh_token(session: Session, raw_token: str) -> None:
    """Revoke a refresh token on logout."""
    token_hash = hash_refresh_token(raw_token)
    existing = session.scalar(select(RefreshToken).where(RefreshToken.token_hash == token_hash))
    if existing is not None and existing.revoked_at is None:
        existing.revoked_at = utc_now()
        session.flush()
