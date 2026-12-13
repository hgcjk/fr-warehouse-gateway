"""Mock carrier services.

Each mock is a plain class with ``handle(httpx.Request) -> httpx.Response | TIMEOUT``,
so contract tests drive it in-process through ``httpx.MockTransport`` and local
development serves it over HTTP through a small FastAPI wrapper.

Scenarios are chosen by the shipment reference (our orderNumber / NDossier):
  ...-SIM500      HTTP 500 on every call
  ...-SIM429      HTTP 429 with Retry-After: 2
  ...-SIMTIMEOUT  the label IS created, but the answer never arrives in time
  (Mondial Relay only) ...-SIM99 -> STAT 99, ...-SIM80 -> STAT 80
Message formats follow the public docs; sample messages live in fixtures/carriers/.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable

import httpx
from fastapi import FastAPI, Request, Response

TIMEOUT = object()  # sentinel: "the carrier did the work but the caller times out"


def mock_transport(handle: Callable[[httpx.Request], object]) -> httpx.MockTransport:
    """In-process transport; TIMEOUT becomes httpx.ReadTimeout like a real slow server."""

    def handler(request: httpx.Request) -> httpx.Response:
        result = handle(request)
        if result is TIMEOUT:
            raise httpx.ReadTimeout("mock: read timed out", request=request)
        assert isinstance(result, httpx.Response)
        return result

    return httpx.MockTransport(handler)


def asgi_app(title: str, handle: Callable[[httpx.Request], object], delay_s: float) -> FastAPI:
    """Serve a mock over HTTP; TIMEOUT sleeps ``delay_s`` (longer than our 10 s read timeout)."""
    app = FastAPI(title=title)

    @app.api_route("/{path:path}", methods=["GET", "POST"])
    async def catch_all(path: str, request: Request) -> Response:
        body = await request.body()
        http_request = httpx.Request(
            request.method, str(request.url), headers=request.headers.raw, content=body
        )
        result = handle(http_request)
        if result is TIMEOUT:
            await asyncio.sleep(delay_s)
            return Response(status_code=504, content=b"mock: too late")
        assert isinstance(result, httpx.Response)
        return Response(
            content=result.content,
            status_code=result.status_code,
            headers={k: v for k, v in result.headers.items() if k.lower() != "content-length"},
        )

    return app
