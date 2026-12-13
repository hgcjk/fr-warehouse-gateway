"""FastAPI dependencies for authentication and role checks (ADR 0005)."""

from __future__ import annotations

import hmac
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, HTTPException, Security
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.core.security import (
    InvalidToken,
    Principal,
    Role,
    decode_jwt,
    hash_api_key,
)
from app.db.session import get_session
from app.models import Merchant, Shipment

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


def _principal_from_api_key(session: Session, api_key: str) -> Principal | None:
    """Look the key up in the database, then fall back to configured keys."""
    digest = hash_api_key(api_key)
    merchant = session.scalar(
        select(Merchant).where(Merchant.api_key_hash == digest)
    )
    if merchant is not None and hmac.compare_digest(merchant.api_key_hash, digest):
        return Principal(
            subject=merchant.code,
            role=Role.OPERATOR,
            merchant_code=merchant.code,
        )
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
    session: Annotated[Session, Depends(get_session)],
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
        principal = _principal_from_api_key(session, api_key)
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
    """Writes need an operator or an admin; a viewer is rejected with 403."""
    if principal.role not in (Role.OPERATOR, Role.ADMIN):
        raise _forbidden("只读账号不能执行此操作")
    return principal


def require_admin(
    principal: Annotated[Principal, Depends(get_principal)],
) -> Principal:
    """User and merchant management need the admin role."""
    if principal.role is not Role.ADMIN:
        raise _forbidden("需要管理员权限")
    return principal


def ensure_merchant(principal: Principal, merchant_code: str) -> None:
    """An API-key principal may only touch its own merchant."""
    if principal.merchant_code is not None and principal.merchant_code != merchant_code:
        raise _forbidden("API Key 只能操作所属商户")


def ensure_shipment_access(
    session: Session, principal: Principal, shipment_id: int
) -> Shipment:
    """Load a shipment and hide another merchant's row behind the same 404.

    A 403 would confirm that the id exists and leak the existence of another
    merchant's shipment, so an API-key principal that does not own the shipment
    gets exactly the response of a missing id. JWT admin users (``merchant_code
    is None``) keep access to every shipment.
    """
    shipment = session.get(Shipment, shipment_id)
    if shipment is None:
        raise _shipment_not_found(shipment_id)
    if principal.merchant_code is not None:
        merchant = session.get(Merchant, shipment.merchant_id)
        if merchant is None or merchant.code != principal.merchant_code:
            raise _shipment_not_found(shipment_id)
    return shipment


def _shipment_not_found(shipment_id: int) -> HTTPException:
    return HTTPException(
        status_code=404,
        detail={
            "code": "shipment_not_found",
            "message": f"出单记录不存在：{shipment_id}",
        },
    )
