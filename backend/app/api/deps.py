"""Shared FastAPI dependencies."""

from __future__ import annotations

from functools import lru_cache

import httpx
import redis

from app.carriers.base import CarrierAdapter
from app.carriers.fallback import FallbackPolicy
from app.carriers.laposte_suivi import LaPosteSuiviClient, get_shared_limiter
from app.carriers.pickup_cache import RedisPickupCache
from app.carriers.registry import build_registry
from app.config import settings
from app.db.session import SessionLocal
from app.shipping.quoting import quote_for_request
from app.shipping.service import ShippingService
from app.tracking.poller import TrackingPoller

_client = httpx.Client()


@lru_cache
def get_registry() -> dict[str, CarrierAdapter]:
    """Build the carrier registry once per process, with the Redis pickup cache."""
    cache = RedisPickupCache(
        # Short timeouts: a slow or missing Redis must degrade to a cache miss quickly.
        redis.Redis.from_url(
            settings.redis_url, socket_connect_timeout=0.5, socket_timeout=0.5
        ),
        settings.pickup_cache_ttl_seconds,
    )
    return build_registry(settings, _client, pickup_cache=cache)


def get_shipping_service() -> ShippingService:
    """ShippingService backed by the app session factory and the carrier registry."""
    return ShippingService(
        SessionLocal,
        get_registry(),
        quoter=quote_for_request,
        fallback_policy=FallbackPolicy(
            max_extra_eur=settings.fallback_max_extra_eur,
            max_extra_ratio=settings.fallback_max_extra_ratio,
        ),
    )


@lru_cache
def get_tracking_poller() -> TrackingPoller:
    """The process-wide poller; manual refreshes share its La Poste token bucket."""
    client = LaPosteSuiviClient(
        _client,
        settings.laposte_suivi_base_url,
        settings.laposte_okapi_key,
        limiter=get_shared_limiter(),
    )
    return TrackingPoller(
        SessionLocal,
        client,
        stale_business_days=settings.tracking_stale_business_days,
    )
