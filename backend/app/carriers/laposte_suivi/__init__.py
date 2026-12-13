"""La Poste Suivi v2 client (real API shape, X-Okapi-Key), used by tracking polls.

Endpoint and event-code table are described in
``fixtures/carriers/laposte_suivi/README.md``. Events are returned oldest first
regardless of the order the carrier sends them in.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

from app.carriers.base import DEFAULT_TIMEOUT, classify_http_status, send
from app.tracking.status_map import TrackingStatus, map_laposte

SUIVI_PATH = "/suivi/v2/idships"
# La Poste answers HTTP 404 with this returnCode when the parcel number is unknown.
UNKNOWN_ID_SHIP_RETURN_CODE = 104


@dataclass(frozen=True)
class SuiviEvent:
    occurred_at: datetime
    code: str
    label: str
    status: TrackingStatus


@dataclass(frozen=True)
class SuiviResult:
    id_ship: str
    is_final: bool
    events: tuple[SuiviEvent, ...]
    found: bool


def _error_details(response: httpx.Response) -> tuple[str | None, str]:
    """Best-effort extraction of the carrier's returnCode/returnMessage."""
    try:
        body = response.json()
    except ValueError:
        return None, response.text[:200]
    if not isinstance(body, dict):
        return None, response.text[:200]
    code = body.get("returnCode")
    message = body.get("returnMessage") or response.text[:200]
    return (str(code) if code is not None else None), str(message)


def _parse_event(raw: dict[str, Any]) -> SuiviEvent:
    occurred_at = datetime.fromisoformat(str(raw["date"]))
    if occurred_at.tzinfo is None:
        occurred_at = occurred_at.replace(tzinfo=UTC)
    code = str(raw.get("code", ""))
    return SuiviEvent(
        occurred_at=occurred_at,
        code=code,
        label=str(raw.get("label", "")),
        status=map_laposte(code),
    )


class LaPosteSuiviClient:
    """Read tracking events from La Poste Suivi v2."""

    code = "laposte_suivi"

    def __init__(self, client: httpx.Client, base_url: str, api_key: str) -> None:
        self.client = client
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key

    def _raise_for_status(self, response: httpx.Response) -> None:
        if response.is_success:
            return
        code, message = _error_details(response)
        err = classify_http_status(self.code, response, message)
        if code is not None:
            err.code = code
        raise err

    def track(self, id_ship: str) -> SuiviResult:
        """Return the parcel's events; an unknown idShip yields ``found=False``."""
        request = self.client.build_request(
            "GET",
            f"{self.base_url}{SUIVI_PATH}/{id_ship}",
            params={"lang": "fr_FR"},
            headers={"X-Okapi-Key": self.api_key, "Accept": "application/json"},
            timeout=DEFAULT_TIMEOUT,
        )
        response = send(self.code, self.client, request, creates_label=False)

        if response.status_code == 404:
            try:
                body = response.json()
            except ValueError:
                body = {}
            if isinstance(body, dict) and body.get("returnCode") == UNKNOWN_ID_SHIP_RETURN_CODE:
                return SuiviResult(id_ship=id_ship, is_final=False, events=(), found=False)

        self._raise_for_status(response)
        body = response.json()
        shipment = body.get("shipment") or {}
        parsed = [_parse_event(raw) for raw in shipment.get("event", [])]
        events = tuple(sorted(parsed, key=lambda event: event.occurred_at))
        return SuiviResult(
            id_ship=str(shipment.get("idShip") or id_ship),
            is_final=bool(shipment.get("isFinal", False)),
            events=events,
            found=True,
        )
