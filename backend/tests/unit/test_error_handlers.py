"""The shared ErrorResponse body: HTTPException, validation and unhandled errors."""

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.core.errors import ErrorResponse, error_responses, install_error_handlers


class Payload(BaseModel):
    count: int


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    install_error_handlers(app)

    @app.get("/http-string")
    def http_string() -> None:
        raise HTTPException(status_code=404, detail="订单不存在")

    @app.get("/http-dict")
    def http_dict() -> None:
        raise HTTPException(
            status_code=409,
            detail={"code": "order_conflict", "message": "订单已存在"},
        )

    @app.post("/validate")
    def validate(payload: Payload) -> dict[str, int]:
        return {"count": payload.count}

    @app.get("/boom")
    def boom() -> None:
        raise RuntimeError("secret stack trace")

    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


def test_http_exception_uses_http_status_code(client: TestClient) -> None:
    response = client.get("/http-string")
    assert response.status_code == 404
    assert response.json() == {
        "code": "http_404",
        "message": "订单不存在",
        "details": None,
    }


def test_http_exception_detail_dict_is_preserved(client: TestClient) -> None:
    response = client.get("/http-dict")
    assert response.status_code == 409
    body = response.json()
    assert body["code"] == "order_conflict"
    assert body["message"] == "订单已存在"
    assert body["details"] is None


def test_validation_error_is_reduced_to_loc_and_msg(client: TestClient) -> None:
    response = client.post("/validate", json={})
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation_error"
    assert body["message"] == "请求参数不合法"
    assert body["details"]
    assert set(body["details"][0]) == {"loc", "msg"}
    assert body["details"][0]["loc"][0] == "body"


def test_unhandled_error_does_not_leak_the_stack(client: TestClient) -> None:
    response = client.get("/boom")
    assert response.status_code == 500
    assert response.json() == {
        "code": "internal_error",
        "message": "服务器内部错误",
        "details": None,
    }
    assert "secret" not in response.text


def test_error_responses_documents_the_error_model() -> None:
    responses = error_responses(404, 422)
    assert set(responses) == {404, 422}
    assert responses[404]["model"] is ErrorResponse
    assert responses[404]["description"]
