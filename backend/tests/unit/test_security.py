"""JWT, password hashing and the production-secret guard (T012)."""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime, timedelta

import pytest

from app.config import DEFAULT_JWT_SECRET, Settings, check_production_secret
from app.core.security import (
    InvalidToken,
    decode_jwt,
    encode_jwt,
    hash_password,
    verify_password,
)

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
SECRET = "unit-test-secret"


def _claims(**overrides: object) -> dict[str, object]:
    claims: dict[str, object] = {
        "sub": "operator",
        "role": "operator",
        "exp": int((NOW + timedelta(hours=1)).timestamp()),
    }
    claims.update(overrides)
    return claims


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def test_round_trip_keeps_claims() -> None:
    token = encode_jwt(_claims(), SECRET)

    assert decode_jwt(token, SECRET, now=NOW) == _claims()
    assert token.count(".") == 2


def test_tampered_payload_is_rejected() -> None:
    header, _payload, signature = encode_jwt(_claims(), SECRET).split(".")
    forged = _b64url(json.dumps(_claims(sub="admin")).encode("utf-8"))

    with pytest.raises(InvalidToken):
        decode_jwt(f"{header}.{forged}.{signature}", SECRET, now=NOW)


def test_tampered_signature_is_rejected() -> None:
    token = encode_jwt(_claims(), SECRET)
    replaced = "A" if token[-1] != "A" else "B"

    with pytest.raises(InvalidToken):
        decode_jwt(token[:-1] + replaced, SECRET, now=NOW)


def test_wrong_secret_is_rejected() -> None:
    with pytest.raises(InvalidToken):
        decode_jwt(encode_jwt(_claims(), SECRET), "another-secret", now=NOW)


def test_alg_none_is_rejected() -> None:
    header = _b64url(json.dumps({"alg": "none", "typ": "JWT"}).encode("utf-8"))
    payload = _b64url(json.dumps(_claims()).encode("utf-8"))

    with pytest.raises(InvalidToken):
        decode_jwt(f"{header}.{payload}.", SECRET, now=NOW)


def test_expired_token_is_rejected() -> None:
    expired = _claims(exp=int((NOW - timedelta(seconds=1)).timestamp()))

    with pytest.raises(InvalidToken):
        decode_jwt(encode_jwt(expired, SECRET), SECRET, now=NOW)


def test_token_without_exp_is_rejected() -> None:
    claims = _claims()
    del claims["exp"]

    with pytest.raises(InvalidToken):
        decode_jwt(encode_jwt(claims, SECRET), SECRET, now=NOW)


def test_password_hash_round_trip_and_wrong_password() -> None:
    stored = hash_password("s3cret")

    assert stored.startswith("pbkdf2_sha256$")
    assert len(stored.split("$")) == 4
    assert verify_password("s3cret", stored)
    assert not verify_password("wrong", stored)


def test_password_hash_uses_the_given_salt() -> None:
    assert hash_password("pw", salt="fixed-salt") == hash_password("pw", salt="fixed-salt")
    assert hash_password("pw", salt="fixed-salt") != hash_password("pw", salt="other-salt")


def test_malformed_stored_password_is_rejected() -> None:
    assert not verify_password("pw", "not-a-hash")
    assert not verify_password("pw", "pbkdf2_sha256$0$zz$zz")


def test_production_refuses_the_default_jwt_secret() -> None:
    with pytest.raises(RuntimeError):
        check_production_secret(
            Settings(app_env="production", jwt_secret=DEFAULT_JWT_SECRET)
        )


def test_production_accepts_a_changed_jwt_secret() -> None:
    check_production_secret(Settings(app_env="production", jwt_secret="x" * 64))


def test_development_allows_the_default_jwt_secret() -> None:
    check_production_secret(Settings(app_env="dev", jwt_secret=DEFAULT_JWT_SECRET))
