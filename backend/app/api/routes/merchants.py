"""Merchant management: list, create and rotate the API key (T022)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.auth_deps import require_admin, require_viewer
from app.core.errors import error_responses
from app.core.security import Principal, generate_api_key, hash_api_key
from app.db.session import get_session
from app.models import Merchant
from app.schemas.admin import (
    ApiKeyResponse,
    MerchantCreate,
    MerchantCreated,
    MerchantOut,
)

router = APIRouter(prefix="/merchants", tags=["merchants"])


def _merchant_out(merchant: Merchant) -> MerchantOut:
    return MerchantOut.model_validate(merchant)


def _merchant_exists(code: str) -> HTTPException:
    return HTTPException(
        status_code=409,
        detail={"code": "merchant_exists", "message": f"商户代码已存在：{code}"},
    )


def _merchant_not_found(code: str) -> HTTPException:
    return HTTPException(
        status_code=404,
        detail={"code": "merchant_not_found", "message": f"商户不存在：{code}"},
    )


@router.get(
    "",
    response_model=list[MerchantOut],
    responses=error_responses(401, 403),
    summary="List merchants",
)
def list_merchants(
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_viewer)],
) -> list[MerchantOut]:
    """A viewer sees every merchant; an API key sees only its own merchant."""
    statement = select(Merchant).order_by(Merchant.id)
    if principal.merchant_code is not None:
        statement = statement.where(Merchant.code == principal.merchant_code)
    return [_merchant_out(merchant) for merchant in session.scalars(statement)]


@router.post(
    "",
    response_model=MerchantCreated,
    responses=error_responses(401, 403, 409),
    summary="Create a merchant and return its API key once",
)
def create_merchant(
    body: MerchantCreate,
    session: Annotated[Session, Depends(get_session)],
    _principal: Annotated[Principal, Depends(require_admin)],
) -> MerchantCreated:
    if session.scalar(select(Merchant.id).where(Merchant.code == body.code)) is not None:
        raise _merchant_exists(body.code)

    api_key = generate_api_key()
    merchant = Merchant(
        code=body.code,
        name=body.name,
        api_key_hash=hash_api_key(api_key),
    )
    session.add(merchant)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise _merchant_exists(body.code) from None
    session.refresh(merchant)
    return MerchantCreated(
        id=merchant.id,
        code=merchant.code,
        name=merchant.name,
        created_at=merchant.created_at,
        api_key=api_key,
    )


@router.post(
    "/{code}/rotate-key",
    response_model=ApiKeyResponse,
    responses=error_responses(401, 403, 404),
    summary="Rotate a merchant API key (the old key stops working immediately)",
)
def rotate_merchant_key(
    code: str,
    session: Annotated[Session, Depends(get_session)],
    _principal: Annotated[Principal, Depends(require_admin)],
) -> ApiKeyResponse:
    merchant = session.scalar(select(Merchant).where(Merchant.code == code))
    if merchant is None:
        raise _merchant_not_found(code)
    api_key = generate_api_key()
    merchant.api_key_hash = hash_api_key(api_key)
    session.commit()
    return ApiKeyResponse(api_key=api_key)
