"""Carrier registry: adding a 5th carrier = a new adapter class + a tariff file + one line here."""

from __future__ import annotations

import httpx

from app.carriers.base import CarrierAdapter
from app.carriers.chronopost import ChronopostAdapter
from app.carriers.colissimo import ColissimoAdapter
from app.carriers.dpd import DpdAdapter
from app.carriers.gls import GlsAdapter
from app.carriers.mondial_relay import MondialRelayAdapter
from app.config import Settings


def build_registry(settings: Settings, client: httpx.Client) -> dict[str, CarrierAdapter]:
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
    return {a.code: a for a in adapters}
