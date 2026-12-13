from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from app import __version__
from app.api.routes import (
    alerts,
    auth,
    dashboard,
    orders,
    pickup_points,
    quotes,
    shipments,
    tariffs,
    tracking,
)
from app.carriers.laposte_suivi import LaPosteSuiviClient
from app.config import check_production_secret, settings
from app.core.errors import install_error_handlers
from app.core.logging import RequestIdMiddleware, configure_logging
from app.db.session import SessionLocal
from app.jobs.scheduler import build_scheduler
from app.tracking.alerts import AlertEvaluator
from app.tracking.poller import TrackingPoller


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Validate the auth config, then start the tracking poll when enabled."""
    configure_logging(settings.log_level, settings.log_json)
    check_production_secret(settings)
    scheduler = None
    http_client = None
    if settings.enable_scheduler:
        http_client = httpx.Client()
        poller = TrackingPoller(
            SessionLocal,
            LaPosteSuiviClient(
                http_client,
                settings.laposte_suivi_base_url,
                settings.laposte_okapi_key,
            ),
            stale_business_days=settings.tracking_stale_business_days,
        )
        evaluator = AlertEvaluator(
            SessionLocal,
            stale_business_days=settings.tracking_stale_business_days,
        )
        scheduler = build_scheduler(
            poller,
            evaluator,
            demo_daily_reset=settings.demo_daily_reset,
            demo_reset_hour=settings.demo_reset_hour,
        )
        scheduler.start()
    try:
        yield
    finally:
        if scheduler is not None:
            scheduler.shutdown(wait=False)
        if http_client is not None:
            http_client.close()


app = FastAPI(title="Overseas Warehouse Gateway", version=__version__, lifespan=lifespan)
install_error_handlers(app)
_cors_origins = [origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()]
if _cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )
# Added last so it is the outermost middleware: every request gets an id and a log.
app.add_middleware(RequestIdMiddleware)
app.include_router(auth.router)
app.include_router(quotes.router)
app.include_router(orders.router)
app.include_router(shipments.router)
app.include_router(tracking.router)
app.include_router(alerts.router)
app.include_router(pickup_points.router)
app.include_router(dashboard.router)
app.include_router(tariffs.router)


class HealthResponse(BaseModel):
    status: str
    version: str


@app.get("/health", response_model=HealthResponse, tags=["health"])
def health() -> HealthResponse:
    return HealthResponse(status="ok", version=__version__)
