"""FastAPI dependencies for authentication and role checks (ADR 0005)."""

from __future__ import annotations

import hmac
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, HTTPException, Security
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer

from app.config import settings
from app.core.security import InvalidToken, Principal, Role, decode_jwt

_bearer = HTTPBearer(auto_error=False)
_api_key = APIKeyHeader(name="X-API-Key", auto_error=False)


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail={"code": "unauthorized", "message": "未认证或凭证无效"},
        headers={"WWW-Authenticate": "Bearer"},
    )


def _forbidden(message: str) -> HTTPException:
    return HTTPException(
        status_code=403,
        detail={"code": "forbidden", "message": message},
    )


def _merchant_api_keys() -> list[tuple[str, str]]:
    """Parse ``MERCHANT_API_KEYS`` ("key:merchant_code,key2:merchant_code2")."""
    pairs: list[tuple[str, str]] = []
    for entry in settings.merchant_api_keys.split(","):
        key, separator, merchant_code = entry.strip().partition(":")
        key = key.strip()
        merchant_code = merchant_code.strip()
        if separator and key and merchant_code:
            pairs.append((key, merchant_code))
    return pairs


def _principal_from_api_key(api_key: str) -> Principal | None:
    for configured_key, merchant_code in _merchant_api_keys():
        if hmac.compare_digest(configured_key, api_key):
            return Principal(
                subject=merchant_code,
                role=Role.OPERATOR,
                merchant_code=merchant_code,
            )
    return None


def get_principal(
    bearer: Annotated[HTTPAuthorizationCredentials | None, Security(_bearer)],
    api_key: Annotated[str | None, Security(_api_key)],
) -> Principal:
    """Authenticate a JWT bearer token or a merchant API key."""
    if bearer is not None:
        try:
            claims = decode_jwt(bearer.credentials, settings.jwt_secret, now=datetime.now(UTC))
            role = Role(claims.get("role"))
            subject = claims.get("sub")
        except (InvalidToken, ValueError, TypeError):
            raise _unauthorized() from None
        if not isinstance(subject, str) or not subject:
            raise _unauthorized()
        return Principal(subject=subject, role=role)

    if api_key:
        principal = _principal_from_api_key(api_key)
        if principal is None:
            raise _unauthorized()
        return principal

    raise _unauthorized()


def require_viewer(
    principal: Annotated[Principal, Depends(get_principal)],
) -> Principal:
    """Any authenticated principal may read."""
    return principal


def require_operator(
    principal: Annotated[Principal, Depends(get_principal)],
) -> Principal:
    """Writes need an operator; a viewer is rejected with 403."""
    if principal.role is not Role.OPERATOR:
        raise _forbidden("只读账号不能执行此操作")
    return principal


def ensure_merchant(principal: Principal, merchant_code: str) -> None:
    """An API-key principal may only touch its own merchant."""
    if principal.merchant_code is not None and principal.merchant_code != merchant_code:
        raise _forbidden("API Key 只能操作所属商户")
