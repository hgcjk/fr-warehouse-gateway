"""POST /auth/login: JWT login backed by the users table (viewer / operator / admin)."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth_deps import get_principal
from app.carriers.errors import RateLimitedError
from app.carriers.ratelimit import TokenBucket
from app.config import settings
from app.core.errors import error_responses
from app.core.security import (
    Principal,
    Role,
    encode_jwt,
    hash_password,
    verify_password,
)
from app.db.session import get_session
from app.models import User
from app.schemas.auth import LoginRequest, MeResponse, TokenResponse

router = APIRouter(prefix="/auth", tags=["auth"])

# One bucket per client IP. Process-local, like the carrier limiter (ADR 0003).
_login_limiters: dict[str, TokenBucket] = {}


def _parse_demo_users(raw: str) -> dict[str, tuple[str, Role]]:
    """Parse "username:password:role" entries, keeping the plaintext password."""
    users: dict[str, tuple[str, Role]] = {}
    for entry in raw.split(","):
        username, separator, rest = entry.strip().partition(":")
        if not separator:
            continue
        password, separator, role_name = rest.rpartition(":")
        if not separator or not username or not password:
            continue
        try:
            role = Role(role_name.strip())
        except ValueError:
            continue
        users[username] = (password, role)
    return users


def _hash_demo_users(raw: str) -> dict[str, tuple[str, Role]]:
    return {
        username: (hash_password(password), role)
        for username, (password, role) in _parse_demo_users(raw).items()
    }


# Login fallback used only when the username is absent from the users table.
_DEMO_USERS = _hash_demo_users(settings.demo_users)


def _bootstrap_admin_credentials() -> tuple[str, str] | None:
    username, separator, password = settings.bootstrap_admin.strip().partition(":")
    username = username.strip()
    if not separator or not username or not password:
        return None
    return username, password


def bootstrap_users(session: Session) -> None:
    """Insert configured demo accounts when missing and make sure an admin exists.

    Existing rows are never overwritten: password and role changes go through the
    admin API. The function is idempotent so it is safe to call on every startup.
    """
    existing = set(session.scalars(select(User.username)).all())
    for username, (password, role) in _parse_demo_users(settings.demo_users).items():
        if username in existing:
            continue
        session.add(
            User(
                username=username,
                password_hash=hash_password(password),
                role=role.value,
            )
        )
        existing.add(username)
    session.flush()

    admin = _bootstrap_admin_credentials()
    if admin is None:
        return
    username, password = admin
    stored = session.scalar(select(User).where(User.username == username))
    if stored is None:
        session.add(
            User(
                username=username,
                password_hash=hash_password(password),
                role=Role.ADMIN.value,
            )
        )
    elif session.scalar(
        select(User.id).where(User.role == Role.ADMIN.value).limit(1)
    ) is None:
        stored.role = Role.ADMIN.value
    session.flush()


def reset_login_limiter() -> None:
    """Drop all per-IP buckets (tests only)."""
    _login_limiters.clear()


def _client_ip(request: Request) -> str:
    return request.client.host if request.client is not None else "unknown"


def _check_login_rate(request: Request) -> None:
    ip = _client_ip(request)
    bucket = _login_limiters.get(ip)
    if bucket is None:
        bucket = TokenBucket(
            settings.login_rate_per_minute / 60.0,
            settings.login_rate_per_minute,
            carrier="login",
        )
        _login_limiters[ip] = bucket
    try:
        bucket.acquire(timeout=0)
    except RateLimitedError as exc:
        retry_after = max(1, math.ceil(exc.retry_after or 1))
        raise HTTPException(
            status_code=429,
            detail={"code": "rate_limited", "message": "登录尝试过于频繁，请稍后再试"},
            headers={"Retry-After": str(retry_after)},
        ) from exc


def _invalid_credentials() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail={"code": "invalid_credentials", "message": "用户名或密码错误"},
    )


@router.post(
    "/login",
    response_model=TokenResponse,
    responses=error_responses(401, 429),
    summary="Log in and get a JWT",
)
def login(
    body: LoginRequest,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
) -> TokenResponse:
    """Authenticate against the users table.

    ``DEMO_USERS`` is only a fallback for usernames that do not exist in the
    table (fresh installs and local demos). Once a user exists in the database,
    that row is authoritative and a wrong password is always rejected.
    """
    _check_login_rate(request)

    stored = session.scalar(select(User).where(User.username == body.username))
    if stored is not None:
        if not verify_password(body.password, stored.password_hash):
            raise _invalid_credentials()
        try:
            role = Role(stored.role)
        except ValueError:
            raise _invalid_credentials() from None
    else:
        fallback = _DEMO_USERS.get(body.username)
        if fallback is None or not verify_password(body.password, fallback[0]):
            raise _invalid_credentials()
        _, role = fallback

    expires_at = datetime.now(UTC) + timedelta(minutes=settings.jwt_ttl_minutes)
    token = encode_jwt(
        {
            "sub": body.username,
            "role": role.value,
            "exp": int(expires_at.timestamp()),
        },
        settings.jwt_secret,
    )
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        expires_at=expires_at,
        username=body.username,
        role=role,
    )


@router.get(
    "/me",
    response_model=MeResponse,
    responses=error_responses(401),
    summary="Get the current principal",
)
def me(
    principal: Annotated[Principal, Depends(get_principal)],
) -> MeResponse:
    return MeResponse(username=principal.subject, role=principal.role)
