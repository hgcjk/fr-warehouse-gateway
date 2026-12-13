"""Merchant API key management and user administration (T022)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import sessionmaker

from app.api.routes.auth import bootstrap_users, reset_login_limiter
from app.config import settings
from app.core.security import decode_jwt, hash_api_key
from app.db.session import get_session
from app.main import app
from app.models import Merchant

pytestmark = [pytest.mark.pg, pytest.mark.real_auth]

client = TestClient(app)

TRUNCATE_SQL = (
    "TRUNCATE alerts, tracking_events, shipments, orders, merchants, users "
    "RESTART IDENTITY CASCADE"
)

ORDER = {
    "order_ref": "MERCHANT-KEY-1",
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

QUOTE = {
    "weight_kg": "2.3",
    "length_cm": "30",
    "width_cm": "20",
    "height_cm": "15",
    "postcode": "75001",
    "quote_date": "2026-12-13",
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


def login(username: str, password: str):
    return client.post("/auth/login", json={"username": username, "password": password})


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def bootstrap_users_or_fail(session_factory) -> None:
    with session_factory() as session:
        bootstrap_users(session)
        session.commit()


def admin_headers(session_factory) -> dict[str, str]:
    bootstrap_users_or_fail(session_factory)
    response = login("admin", "demo")
    assert response.status_code == 200, response.text
    return bearer(response.json()["access_token"])


def create_merchant(headers: dict[str, str], code: str, name: str):
    return client.post("/merchants", json={"code": code, "name": name}, headers=headers)


def test_create_merchant_returns_a_key_that_can_import_orders(session_factory) -> None:
    headers = admin_headers(session_factory)

    created = create_merchant(headers, "SHOP_1", "一号商户")

    assert created.status_code == 200, created.text
    body = created.json()
    assert set(body) == {"id", "code", "name", "created_at", "api_key"}
    assert body["code"] == "SHOP_1"
    assert body["name"] == "一号商户"
    assert body["api_key"].startswith("ow_")
    assert len(body["api_key"]) > len("ow_")
    with session_factory() as session:
        merchant = session.scalar(select(Merchant).where(Merchant.code == "SHOP_1"))
        assert merchant is not None
        assert merchant.api_key_hash == hash_api_key(body["api_key"])
        assert body["api_key"] not in merchant.api_key_hash

    imported = client.post(
        "/orders/import",
        json={"merchant_code": "SHOP_1", "orders": [ORDER]},
        headers={"X-API-Key": body["api_key"]},
    )
    assert imported.status_code == 200, imported.text
    assert imported.json()["created"] == 1


def test_rotating_a_key_invalidates_the_old_one(session_factory) -> None:
    headers = admin_headers(session_factory)
    api_key = create_merchant(headers, "SHOP_1", "一号商户").json()["api_key"]

    rotated = client.post("/merchants/SHOP_1/rotate-key", headers=headers)

    assert rotated.status_code == 200, rotated.text
    new_key = rotated.json()["api_key"]
    assert new_key.startswith("ow_")
    assert new_key != api_key
    assert client.post("/quotes", json=QUOTE, headers={"X-API-Key": api_key}).status_code == 401
    assert client.post("/quotes", json=QUOTE, headers={"X-API-Key": new_key}).status_code == 200


def test_duplicate_merchant_code_is_a_conflict(session_factory) -> None:
    headers = admin_headers(session_factory)
    assert create_merchant(headers, "SHOP_1", "一号商户").status_code == 200

    response = create_merchant(headers, "SHOP_1", "另一个名字")

    assert response.status_code == 409
    assert response.json()["code"] == "merchant_exists"


def test_api_key_only_lists_its_own_merchant(session_factory) -> None:
    headers = admin_headers(session_factory)
    key_a = create_merchant(headers, "SHOP_A", "A 商户").json()["api_key"]
    create_merchant(headers, "SHOP_B", "B 商户")

    response = client.get("/merchants", headers={"X-API-Key": key_a})

    assert response.status_code == 200, response.text
    body = response.json()
    assert [item["code"] for item in body] == ["SHOP_A"]
    assert set(body[0]) == {"id", "code", "name", "created_at"}


def test_viewer_can_list_merchants(session_factory) -> None:
    headers = admin_headers(session_factory)
    create_merchant(headers, "SHOP_A", "A 商户")
    create_merchant(headers, "SHOP_B", "B 商户")
    viewer = login("viewer", "demo").json()["access_token"]

    response = client.get("/merchants", headers=bearer(viewer))

    assert response.status_code == 200, response.text
    assert [item["code"] for item in response.json()] == ["SHOP_A", "SHOP_B"]


def test_user_management_and_last_admin_protection(session_factory) -> None:
    headers = admin_headers(session_factory)

    users = client.get("/users", headers=headers)
    assert users.status_code == 200, users.text
    by_name = {user["username"]: user for user in users.json()}
    assert set(by_name) == {"viewer", "operator", "admin"}
    assert by_name["admin"]["role"] == "admin"

    created = client.post(
        "/users",
        json={"username": "root2", "password": "password123", "role": "operator"},
        headers=headers,
    )
    assert created.status_code == 200, created.text
    root2 = created.json()
    assert root2["role"] == "operator"
    assert login("root2", "password123").status_code == 200

    promoted = client.patch(
        f"/users/{root2['id']}", json={"role": "admin"}, headers=headers
    )
    assert promoted.status_code == 200, promoted.text
    assert promoted.json()["role"] == "admin"
    root2_headers = bearer(login("root2", "password123").json()["access_token"])

    # An admin may not demote itself, even when another admin exists.
    self_demote = client.patch(
        f"/users/{root2['id']}", json={"role": "viewer"}, headers=root2_headers
    )
    assert self_demote.status_code == 409
    assert self_demote.json()["code"] == "last_admin"

    # Two admins exist, so one may demote the other.
    demoted = client.patch(
        f"/users/{by_name['admin']['id']}", json={"role": "operator"}, headers=root2_headers
    )
    assert demoted.status_code == 200, demoted.text
    assert demoted.json()["role"] == "operator"

    changed_password = client.patch(
        f"/users/{root2['id']}",
        json={"password": "new-password"},
        headers=root2_headers,
    )
    assert changed_password.status_code == 200, changed_password.text
    assert login("root2", "password123").status_code == 401
    assert login("root2", "new-password").status_code == 200

    # The token still carries the old role, but the database protects the last admin.
    token_response = login("root2", "new-password").json()
    claims = decode_jwt(
        token_response["access_token"], settings.jwt_secret, now=datetime.now(UTC)
    )
    assert claims["role"] == "admin"
