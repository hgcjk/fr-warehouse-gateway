"""User management for the admin API (T022)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.auth_deps import require_admin
from app.core.errors import error_responses
from app.core.security import Principal, Role, hash_password
from app.db.session import get_session
from app.models import User
from app.schemas.admin import UserCreate, UserOut, UserUpdate

router = APIRouter(prefix="/users", tags=["users"])


def _user_not_found(user_id: int) -> HTTPException:
    return HTTPException(
        status_code=404,
        detail={"code": "user_not_found", "message": f"用户不存在：{user_id}"},
    )


def _last_admin() -> HTTPException:
    return HTTPException(
        status_code=409,
        detail={
            "code": "last_admin",
            "message": "不能降级自己或最后一个管理员",
        },
    )


def _admin_count(session: Session) -> int:
    return (
        session.scalar(
            select(func.count()).select_from(User).where(User.role == Role.ADMIN.value)
        )
        or 0
    )


@router.get(
    "",
    response_model=list[UserOut],
    responses=error_responses(401, 403),
    summary="List admin users",
)
def list_users(
    session: Annotated[Session, Depends(get_session)],
    _principal: Annotated[Principal, Depends(require_admin)],
) -> list[UserOut]:
    users = session.scalars(select(User).order_by(User.id))
    return [UserOut.model_validate(user) for user in users]


@router.post(
    "",
    response_model=UserOut,
    responses=error_responses(401, 403, 409),
    summary="Create an admin user",
)
def create_user(
    body: UserCreate,
    session: Annotated[Session, Depends(get_session)],
    _principal: Annotated[Principal, Depends(require_admin)],
) -> UserOut:
    if session.scalar(select(User.id).where(User.username == body.username)) is not None:
        raise HTTPException(
            status_code=409,
            detail={"code": "username_exists", "message": f"用户名已存在：{body.username}"},
        )

    user = User(
        username=body.username,
        password_hash=hash_password(body.password),
        role=body.role.value,
    )
    session.add(user)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(
            status_code=409,
            detail={"code": "username_exists", "message": f"用户名已存在：{body.username}"},
        ) from None
    session.refresh(user)
    return UserOut.model_validate(user)


@router.patch(
    "/{user_id}",
    response_model=UserOut,
    responses=error_responses(401, 403, 404, 409),
    summary="Change a user role or password",
)
def update_user(
    user_id: int,
    body: UserUpdate,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_admin)],
) -> UserOut:
    user = session.get(User, user_id)
    if user is None:
        raise _user_not_found(user_id)

    if (
        body.role is not None
        and body.role != Role.ADMIN
        and user.role == Role.ADMIN.value
        and (user.username == principal.subject or _admin_count(session) <= 1)
    ):
        raise _last_admin()

    if body.role is not None:
        user.role = body.role.value
    if body.password is not None:
        user.password_hash = hash_password(body.password)
    session.commit()
    session.refresh(user)
    return UserOut.model_validate(user)
