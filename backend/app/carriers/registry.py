"""Carrier registry: adding a 5th carrier = a new adapter class + a tariff file + one line here."""

from __future__ import annotations

from urllib.parse import urlparse

import httpx

from app.carriers.base import CarrierAdapter
from app.carriers.chronopost import ChronopostAdapter
from app.carriers.colissimo import ColissimoAdapter
from app.carriers.dpd import DpdAdapter
from app.carriers.gls import GlsAdapter
from app.carriers.guarded import GuardedAdapter
from app.carriers.mondial_relay import MondialRelayAdapter
from app.carriers.pickup_cache import PickupCache
from app.carriers.ratelimit import TokenBucket
from app.config import Settings

_MOCK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def adapter_mode(base_url: str | None) -> str:
    """Return ``mock`` when the adapter points at a local/mock host, else ``real``."""
    if not base_url:
        return "real"
    host = (urlparse(base_url).hostname or "").lower()
    if host in _MOCK_HOSTS or host.startswith("mock-"):
        return "mock"
    return "real"


def build_registry(
    settings: Settings,
    client: httpx.Client,
    pickup_cache: PickupCache | None = None,
) -> dict[str, CarrierAdapter]:
    adapters: list[CarrierAdapter] = [
        ColissimoAdapter(
            client,
            settings.colissimo_base_url,
            settings.colissimo_contract_number,
            settings.colissimo_password,
        ),
        MondialRelayAdapter(
            client,
            settings.mondial_relay_base_url,
            settings.mondial_relay_enseigne,
            settings.mondial_relay_private_key,
        ),
        ChronopostAdapter(),
        DpdAdapter(),
        GlsAdapter(),
    ]
    registry: dict[str, CarrierAdapter] = {}
    for adapter in adapters:
        rate = settings.carrier_rate_overrides.get(
            adapter.code, settings.carrier_rate_per_second
        )
        limiter = TokenBucket(
            rate,
            settings.carrier_rate_burst,
            carrier=adapter.code,
        )
        registry[adapter.code] = GuardedAdapter(
            adapter,
            limiter,
            pickup_cache=pickup_cache,
            mode=adapter_mode(getattr(adapter, "base_url", None)),
        )
    return registry
