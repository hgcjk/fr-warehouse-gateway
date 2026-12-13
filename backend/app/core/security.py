"""JWT signing, password hashing and the authenticated principal.

HS256 is implemented with the standard library only: no new dependency is needed
for the small admin API of v1. Passwords are hashed with ``pbkdf2_hmac`` and a
random per-password salt.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any

_PBKDF2_ITERATIONS = 600_000
_JWT_HEADER = {"alg": "HS256", "typ": "JWT"}


class InvalidToken(Exception):
    """Raised when a JWT is malformed, tampered with or expired."""


class Role(StrEnum):
    """Admin roles: read-only viewer, operator and administrator."""

    VIEWER = "viewer"
    OPERATOR = "operator"
    ADMIN = "admin"


@dataclass(frozen=True)
class Principal:
    """The authenticated caller of one request."""

    subject: str
    role: Role
    merchant_code: str | None = None


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def _sign(signing_input: str, secret: str) -> str:
    digest = hmac.new(
        secret.encode("utf-8"), signing_input.encode("ascii"), hashlib.sha256
    ).digest()
    return _b64url_encode(digest)


def encode_jwt(claims: dict[str, Any], secret: str) -> str:
    """Return an HS256 JWT with the given claims (``exp`` as a Unix timestamp)."""
    header = _b64url_encode(
        json.dumps(_JWT_HEADER, separators=(",", ":")).encode("utf-8")
    )
    payload = _b64url_encode(
        json.dumps(claims, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    )
    signing_input = f"{header}.{payload}"
    return f"{signing_input}.{_sign(signing_input, secret)}"


def decode_jwt(token: str, secret: str, *, now: datetime) -> dict[str, Any]:
    """Verify the signature and expiry of a JWT and return its claims."""
    try:
        header_segment, payload_segment, signature_segment = token.split(".")
    except ValueError as exc:
        raise InvalidToken("malformed token") from exc

    try:
        header = json.loads(_b64url_decode(header_segment))
        claims = json.loads(_b64url_decode(payload_segment))
    except (ValueError, UnicodeDecodeError) as exc:
        raise InvalidToken("malformed token") from exc

    if not isinstance(header, dict) or header.get("alg") != "HS256":
        raise InvalidToken("unsupported algorithm")
    if not isinstance(claims, dict):
        raise InvalidToken("invalid claims")

    expected = _sign(f"{header_segment}.{payload_segment}", secret)
    if not hmac.compare_digest(expected, signature_segment):
        raise InvalidToken("invalid signature")

    exp = claims.get("exp")
    if not isinstance(exp, (int, float)) or isinstance(exp, bool):
        raise InvalidToken("missing exp")
    if now.timestamp() >= float(exp):
        raise InvalidToken("token expired")
    return claims


def hash_password(password: str, *, salt: str | bytes | None = None) -> str:
    """Hash a password as ``pbkdf2_sha256$iterations$salt_hex$hash_hex``.

    ``salt`` is mostly there for deterministic tests: a hex string is read as
    hex bytes, any other string is used as UTF-8 bytes.
    """
    if salt is None:
        salt_bytes = secrets.token_bytes(16)
    elif isinstance(salt, bytes):
        salt_bytes = salt
    else:
        try:
            salt_bytes = bytes.fromhex(salt)
        except ValueError:
            salt_bytes = salt.encode("utf-8")
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt_bytes, _PBKDF2_ITERATIONS
    )
    return (
        f"pbkdf2_sha256${_PBKDF2_ITERATIONS}"
        f"${salt_bytes.hex()}${digest.hex()}"
    )


def verify_password(password: str, stored: str) -> bool:
    """Check a password against a hash produced by :func:`hash_password`."""
    try:
        scheme, iterations_text, salt_hex, expected_hex = stored.split("$")
        iterations = int(iterations_text)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(expected_hex)
    except (ValueError, TypeError):
        return False
    if scheme != "pbkdf2_sha256" or iterations <= 0:
        return False
    actual = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, iterations
    )
    return hmac.compare_digest(actual, expected)


def generate_api_key() -> str:
    """Return a new merchant API key: ``ow_`` plus 32 random bytes."""
    return f"ow_{secrets.token_urlsafe(32)}"


def hash_api_key(api_key: str) -> str:
    """Hash an API key with SHA-256 (hex), matching ``merchants.api_key_hash``."""
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()
