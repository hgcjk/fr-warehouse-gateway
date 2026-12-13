"""Structured logging: JSON formatting, request id context and middleware."""

from __future__ import annotations

import json
import logging
import re
import sys

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.logging import JsonFormatter, RequestIdMiddleware, request_id_var

REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9-]{1,64}$")


def make_record(**extra: object) -> logging.LogRecord:
    record = logging.LogRecord(
        "test.logger", logging.INFO, __file__, 10, "hello %s", ("world",), None
    )
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def test_json_formatter_outputs_one_json_line_with_extra_and_request_id() -> None:
    token = request_id_var.set("client-request-1")
    try:
        payload = json.loads(
            JsonFormatter().format(make_record(carrier="colissimo", attempts=2))
        )
    finally:
        request_id_var.reset(token)

    assert payload["level"] == "INFO"
    assert payload["logger"] == "test.logger"
    assert payload["msg"] == "hello world"
    assert payload["request_id"] == "client-request-1"
    assert payload["carrier"] == "colissimo"
    assert payload["attempts"] == 2
    assert "args" not in payload
    assert "created" not in payload


def test_json_formatter_includes_exception() -> None:
    try:
        raise ValueError("boom")
    except ValueError:
        record = make_record()
        record.exc_info = sys.exc_info()

    payload = json.loads(JsonFormatter().format(record))

    assert "ValueError: boom" in payload["exc"]


def test_json_formatter_omits_request_id_without_context() -> None:
    payload = json.loads(JsonFormatter().format(make_record()))

    assert "request_id" not in payload


def make_client() -> TestClient:
    app = FastAPI()
    app.add_middleware(RequestIdMiddleware)

    @app.get("/ping")
    def ping() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return TestClient(app)


def test_middleware_echoes_a_valid_request_id() -> None:
    response = make_client().get("/ping", headers={"X-Request-ID": "abc-123"})

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "abc-123"


def test_middleware_replaces_an_invalid_request_id() -> None:
    response = make_client().get("/ping", headers={"X-Request-ID": "bad id!"})

    request_id = response.headers["X-Request-ID"]
    assert request_id != "bad id!"
    assert REQUEST_ID_RE.fullmatch(request_id)
    assert len(request_id) == 32


def test_middleware_generates_a_request_id_when_missing() -> None:
    response = make_client().get("/ping")

    assert REQUEST_ID_RE.fullmatch(response.headers["X-Request-ID"])


def test_health_requests_are_not_logged(caplog) -> None:
    caplog.set_level(logging.INFO)

    make_client().get("/health")

    assert not any(record.message == "request" for record in caplog.records)
