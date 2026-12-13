"""Shared FastAPI dependencies."""

from __future__ import annotations

from functools import lru_cache

import httpx
import redis

from app.carriers.base import CarrierAdapter
from app.carriers.pickup_cache import RedisPickupCache
from app.carriers.registry import build_registry
from app.config import settings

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
