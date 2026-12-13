"""POST /auth/login: admin JWT login (viewer / operator) and GET /auth/me."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request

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
from app.schemas.auth import LoginRequest, MeResponse, TokenResponse

router = APIRouter(prefix="/auth", tags=["auth"])

# One bucket per client IP. Process-local, like the carrier limiter (ADR 0003).
_login_limiters: dict[str, TokenBucket] = {}


def _parse_demo_users(raw: str) -> dict[str, tuple[str, Role]]:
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
        # Hash at startup: the configured plaintext is only kept in the settings.
        users[username] = (hash_password(password), role)
    return users


_DEMO_USERS = _parse_demo_users(settings.demo_users)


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
def login(body: LoginRequest, request: Request) -> TokenResponse:
    _check_login_rate(request)

    stored = _DEMO_USERS.get(body.username)
    if stored is None or not verify_password(body.password, stored[0]):
        raise _invalid_credentials()
    _, role = stored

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
