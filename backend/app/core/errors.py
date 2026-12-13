"""统一的 HTTP 错误响应格式（前后端约定的错误体）。"""

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)

_DESCRIPTIONS = {
    400: "请求不合法",
    401: "未认证",
    403: "无权限",
    404: "资源不存在",
    409: "资源冲突",
    422: "请求参数不合法",
    500: "服务器内部错误",
}


class ErrorResponse(BaseModel):
    code: str
    message: str
    details: Any | None = None


def _http_error_content(exc: StarletteHTTPException) -> dict[str, Any]:
    """Normalize an HTTPException detail into the shared error body."""
    detail = exc.detail
    if isinstance(detail, dict) and "code" in detail and "message" in detail:
        return {
            "code": str(detail["code"]),
            "message": str(detail["message"]),
            "details": detail.get("details"),
        }
    if detail is None:
        message = "请求失败"
    elif isinstance(detail, str):
        message = detail
    else:
        message = str(detail)
    return {"code": f"http_{exc.status_code}", "message": message, "details": None}


def _validation_details(exc: RequestValidationError) -> list[dict[str, Any]]:
    """Keep only the location and the human-readable reason of each error."""
    return [
        {"loc": list(error.get("loc", ())), "msg": error.get("msg", "")}
        for error in exc.errors()
    ]


def install_error_handlers(app: FastAPI) -> None:
    """Register the error handlers that produce ``ErrorResponse`` bodies."""

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=_http_error_content(exc),
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "code": "validation_error",
                "message": "请求参数不合法",
                "details": _validation_details(exc),
            },
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=500,
            content={
                "code": "internal_error",
                "message": "服务器内部错误",
                "details": None,
            },
        )


def error_responses(*codes: int) -> dict[int, dict[str, Any]]:
    """Build the ``responses=`` mapping so every error code documents ErrorResponse."""
    return {
        code: {
            "model": ErrorResponse,
            "description": _DESCRIPTIONS.get(code, "错误响应"),
        }
        for code in codes
    }
