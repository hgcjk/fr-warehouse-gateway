"""Login, JWT roles, API keys and protected routes (T012/T022)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from app.api.routes.auth import reset_login_limiter
from app.config import settings
from app.core.security import decode_jwt, encode_jwt
from app.db.session import get_session
from app.main import app

pytestmark = [pytest.mark.pg, pytest.mark.real_auth]

client = TestClient(app)

QUOTE = {
    "weight_kg": "2.3",
    "length_cm": "30",
    "width_cm": "20",
    "height_cm": "15",
    "postcode": "75001",
    "quote_date": "2026-12-13",
}
ORDER = {
    "order_ref": "AUTH-1",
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


@pytest.fixture(autouse=True)
def _reset_limiter():
    reset_login_limiter()
    yield
    reset_login_limiter()


@pytest.fixture(autouse=True)
def _database(pg_engine):
    """Point the app at the test database and start from an empty users table."""
    session_factory = sessionmaker(bind=pg_engine, expire_on_commit=False)

    def override_get_session():
        with session_factory() as session:
            yield session

    def truncate_users() -> None:
        with session_factory() as session:
            session.execute(text("TRUNCATE users RESTART IDENTITY CASCADE"))
            session.commit()

    truncate_users()
    app.dependency_overrides[get_session] = override_get_session
    try:
        yield
    finally:
        app.dependency_overrides.pop(get_session, None)
        truncate_users()


def login(username: str = "operator", password: str = "demo"):
    return client.post("/auth/login", json={"username": username, "password": password})


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def token_for(username: str = "operator") -> str:
    response = login(username)
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def test_login_returns_a_valid_token_and_role() -> None:
    response = login("operator")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["username"] == "operator"
    assert body["role"] == "operator"
    assert body["access_token"]
    claims = decode_jwt(body["access_token"], settings.jwt_secret, now=datetime.now(UTC))
    assert claims["sub"] == "operator"
    assert claims["role"] == "operator"


def test_viewer_login_gets_the_viewer_role() -> None:
    assert login("viewer").json()["role"] == "viewer"


@pytest.mark.parametrize(
    ("username", "password"),
    [("operator", "wrong"), ("unknown", "demo")],
)
def test_bad_credentials_are_indistinguishable(username: str, password: str) -> None:
    response = login(username, password)

    assert response.status_code == 401
    assert response.json() == {
        "code": "invalid_credentials",
        "message": "用户名或密码错误",
        "details": None,
    }


def test_login_is_rate_limited_per_ip(monkeypatch) -> None:
    monkeypatch.setattr(settings, "login_rate_per_minute", 2)

    assert login().status_code == 200
    assert login().status_code == 200
    response = login()

    assert response.status_code == 429
    assert response.json()["code"] == "rate_limited"
    retry_after = int(response.headers["Retry-After"])
    assert retry_after >= 1


def test_me_returns_the_current_principal() -> None:
    response = client.get("/auth/me", headers=bearer(token_for("viewer")))

    assert response.status_code == 200, response.text
    assert response.json() == {"username": "viewer", "role": "viewer"}


def test_me_requires_a_token() -> None:
    response = client.get("/auth/me")

    assert response.status_code == 401
    assert response.json()["code"] == "unauthorized"
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_quotes_requires_a_token() -> None:
    response = client.post("/quotes", json=QUOTE)

    assert response.status_code == 401
    body = response.json()
    assert body["code"] == "unauthorized"
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_an_invalid_token_is_rejected() -> None:
    response = client.post("/quotes", json=QUOTE, headers=bearer("not-a-jwt"))

    assert response.status_code == 401
    assert response.json()["code"] == "unauthorized"


def test_viewer_can_quote_but_cannot_import_orders() -> None:
    headers = bearer(token_for("viewer"))

    quote = client.post("/quotes", json=QUOTE, headers=headers)
    assert quote.status_code == 200, quote.text

    imported = client.post(
        "/orders/import",
        json={"merchant_code": "DEMO", "orders": [ORDER]},
        headers=headers,
    )
    assert imported.status_code == 403
    assert imported.json() == {
        "code": "forbidden",
        "message": "只读账号不能执行此操作",
        "details": None,
    }


def test_api_key_can_authenticate(monkeypatch) -> None:
    monkeypatch.setattr(settings, "merchant_api_keys", "merchant-key:DEMO")

    response = client.post("/quotes", json=QUOTE, headers={"X-API-Key": "merchant-key"})

    assert response.status_code == 200, response.text


def test_api_key_cannot_import_orders_for_another_merchant(monkeypatch) -> None:
    monkeypatch.setattr(settings, "merchant_api_keys", "merchant-key:DEMO")

    response = client.post(
        "/orders/import",
        json={"merchant_code": "OTHER", "orders": [ORDER]},
        headers={"X-API-Key": "merchant-key"},
    )

    assert response.status_code == 403
    assert response.json()["code"] == "forbidden"
    assert "所属商户" in response.json()["message"]


def test_unknown_api_key_is_rejected(monkeypatch) -> None:
    monkeypatch.setattr(settings, "merchant_api_keys", "merchant-key:DEMO")

    response = client.post("/quotes", json=QUOTE, headers={"X-API-Key": "wrong-key"})

    assert response.status_code == 401
    assert response.json()["code"] == "unauthorized"


def test_health_needs_no_login() -> None:
    assert client.get("/health").status_code == 200


def test_expired_token_is_rejected() -> None:
    expired = encode_jwt(
        {
            "sub": "operator",
            "role": "operator",
            "exp": int((datetime.now(UTC) - timedelta(minutes=1)).timestamp()),
        },
        settings.jwt_secret,
    )

    response = client.get("/auth/me", headers=bearer(expired))
    assert response.status_code == 401
