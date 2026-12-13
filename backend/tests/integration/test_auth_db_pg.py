"""Login against the users table, DEMO_USERS fallback and role checks (T022)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.orm import sessionmaker

from app.api.routes.auth import bootstrap_users, reset_login_limiter
from app.config import settings
from app.core.security import Role, decode_jwt, hash_password, verify_password
from app.db.session import get_session
from app.main import app
from app.models import Merchant, User

pytestmark = [pytest.mark.pg, pytest.mark.real_auth]

client = TestClient(app)

TRUNCATE_SQL = (
    "TRUNCATE alerts, tracking_events, shipments, orders, merchants, users "
    "RESTART IDENTITY CASCADE"
)

ORDER = {
    "order_ref": "AUTH-DB-1",
    "recipient_name": "Camille Martin",
    "address_line": "14 rue de la Roquette",
    "city": "Paris",
    "postcode": "75011",
    "country": "FR",
    "weight_kg": "1.250",
    "length_cm": "30.0",
    "width_cm": "20.0",
    "height_cm": "15.0",
}


@pytest.fixture
def session_factory(pg_engine):
    factory = sessionmaker(bind=pg_engine, expire_on_commit=False)

    def truncate() -> None:
        with factory() as session:
            session.execute(text(TRUNCATE_SQL))
            session.commit()

    truncate()
    yield factory
    truncate()


@pytest.fixture(autouse=True)
def _override_session(session_factory):
    def override_get_session():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    reset_login_limiter()
    try:
        yield
    finally:
        app.dependency_overrides.pop(get_session, None)
        reset_login_limiter()


def add_user(session_factory, username: str, password: str, role: Role) -> int:
    with session_factory() as session:
        user = User(
            username=username,
            password_hash=hash_password(password),
            role=role.value,
        )
        session.add(user)
        session.commit()
        return user.id


def add_merchant(session_factory, code: str = "DEMO") -> int:
    with session_factory() as session:
        merchant = Merchant(code=code, name="演示商户", api_key_hash="x" * 64)
        session.add(merchant)
        session.commit()
        return merchant.id


def login(username: str, password: str):
    return client.post("/auth/login", json={"username": username, "password": password})


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_user_from_the_database_can_log_in(session_factory) -> None:
    add_user(session_factory, "dbadmin", "db-password", Role.ADMIN)

    response = login("dbadmin", "db-password")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["role"] == "admin"
    claims = decode_jwt(
        body["access_token"], settings.jwt_secret, now=datetime.now(UTC)
    )
    assert claims["sub"] == "dbadmin"
    assert claims["role"] == "admin"
    me = client.get("/auth/me", headers=bearer(body["access_token"]))
    assert me.status_code == 200
    assert me.json() == {"username": "dbadmin", "role": "admin"}


def test_database_user_wins_over_the_demo_fallback(session_factory) -> None:
    # "operator" exists in DEMO_USERS too, but the row in the table is authoritative.
    add_user(session_factory, "operator", "db-password", Role.OPERATOR)

    assert login("operator", "demo").status_code == 401
    response = login("operator", "db-password")
    assert response.status_code == 200, response.text
    assert response.json()["role"] == "operator"


def test_demo_users_fallback_when_the_user_is_absent() -> None:
    assert login("operator", "demo").status_code == 200
    assert login("viewer", "demo").status_code == 200
    assert login("operator", "wrong").status_code == 401


def test_bootstrap_inserts_accounts_only_once(session_factory) -> None:
    with session_factory() as session:
        bootstrap_users(session)
        session.commit()

    with session_factory() as session:
        first = {
            user.username: (user.password_hash, user.role)
            for user in session.scalars(select(User))
        }
        assert set(first) == {"viewer", "operator", "admin"}
        assert first["admin"][1] == Role.ADMIN.value
        assert verify_password("demo", first["admin"][0])

    with session_factory() as session:
        bootstrap_users(session)
        session.commit()

    with session_factory() as session:
        second = {
            user.username: (user.password_hash, user.role)
            for user in session.scalars(select(User))
        }
        assert second == first
        admin_count = session.scalar(
            select(func.count()).select_from(User).where(User.role == Role.ADMIN.value)
        )
        assert admin_count == 1


def test_admin_can_call_operator_endpoints(session_factory) -> None:
    add_user(session_factory, "boss", "boss-password", Role.ADMIN)
    add_merchant(session_factory)
    token = login("boss", "boss-password").json()["access_token"]

    response = client.post(
        "/orders/import",
        json={"merchant_code": "DEMO", "orders": [ORDER]},
        headers=bearer(token),
    )

    assert response.status_code == 200, response.text
    assert response.json()["created"] == 1


@pytest.mark.parametrize("username", ["viewer", "operator"])
def test_non_admins_cannot_use_management_endpoints(session_factory, username) -> None:
    with session_factory() as session:
        bootstrap_users(session)
        session.commit()
    token = login(username, "demo").json()["access_token"]

    responses = [
        client.get("/users", headers=bearer(token)),
        client.post(
            "/merchants",
            json={"code": "NEW", "name": "新商户"},
            headers=bearer(token),
        ),
        client.post("/merchants/DEMO/rotate-key", headers=bearer(token)),
    ]

    for response in responses:
        assert response.status_code == 403, response.text
        assert response.json()["code"] == "forbidden"
