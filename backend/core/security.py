"""Authentication, password hashing, JWT lifecycle, and DB-verified RBAC."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jwt import InvalidTokenError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import Settings, get_settings
from backend.database.models import User
from backend.database.session import get_db_session

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/token")


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password with salted bcrypt."""
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(plain_password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify plaintext password against stored bcrypt hash in constant time."""
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def create_token(
    *,
    subject: str,
    username: str,
    roles: list[str],
    token_type: str,
    expires_delta: timedelta,
    settings: Settings | None = None,
) -> str:
    """Sign a JWT access or refresh token with standard claims."""
    cfg = settings or get_settings()
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": subject,
        "username": username,
        "roles": roles,
        "type": token_type,
        "iat": int(now.timestamp()),
        "exp": int((now + expires_delta).timestamp()),
    }
    return jwt.encode(payload, cfg.JWT_SECRET_KEY, algorithm=cfg.JWT_ALGORITHM)


def create_access_token(*, subject: str, username: str, roles: list[str], settings: Settings | None = None) -> str:
    cfg = settings or get_settings()
    return create_token(
        subject=subject,
        username=username,
        roles=roles,
        token_type="access",  # noqa: S106
        expires_delta=timedelta(minutes=cfg.ACCESS_TOKEN_EXPIRE_MINUTES),
        settings=cfg,
    )


def create_refresh_token(*, subject: str, username: str, roles: list[str], settings: Settings | None = None) -> str:
    cfg = settings or get_settings()
    return create_token(
        subject=subject,
        username=username,
        roles=roles,
        token_type="refresh",  # noqa: S106
        expires_delta=timedelta(minutes=cfg.REFRESH_TOKEN_EXPIRE_MINUTES),
        settings=cfg,
    )


def decode_token(token: str, *, expected_type: str, settings: Settings | None = None) -> dict[str, Any]:
    """Decode and validate a JWT signature, expiration, and token type."""
    cfg = settings or get_settings()
    credentials_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate authentication credentials.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, cfg.JWT_SECRET_KEY, algorithms=[cfg.JWT_ALGORITHM])
    except InvalidTokenError as exc:
        raise credentials_error from exc

    if payload.get("type") != expected_type or not payload.get("sub"):
        raise credentials_error
    return payload


async def get_current_user(
    token: str = Depends(oauth2_scheme),
    session: AsyncSession = Depends(get_db_session),
) -> User:
    """Resolve and verify the active user record from the database on every request."""
    payload = decode_token(token, expected_type="access")
    user_id = str(payload["sub"])
    user = (await session.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is inactive or no longer exists.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def require_roles(allowed_roles: list[str]) -> Callable[..., Any]:
    """FastAPI dependency enforcing DB-backed role membership (fail-closed)."""
    allowed = set(allowed_roles)

    async def _role_guard(current_user: User = Depends(get_current_user)) -> User:
        user_roles = set(current_user.role_names)
        if not user_roles.intersection(allowed):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Insufficient role privileges. Required one of: {sorted(allowed)}.",
            )
        return current_user

    return _role_guard
