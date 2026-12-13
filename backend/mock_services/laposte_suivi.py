"""La Poste Suivi v2 mock used by contract tests and local demos.

Run: uvicorn mock_services.laposte_suivi:app --port 8083
The parcel number's last digit picks the fixture (1 in transit, 2 delivery failed,
3 delivered, anything else unknown); the ``-SIM429`` suffix simulates a rate
limit. Fixture messages live in fixtures/carriers/laposte_suivi/.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx

from mock_services import asgi_app

FIXTURE_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "carriers" / "laposte_suivi"
PATH_PREFIX = "/suivi/v2/idships/"
SAMPLES = {
    "1": "idships_in_transit.json",
    "2": "idships_delivery_failed.json",
    "3": "idships_delivered.json",
}


def _fixture(name: str) -> dict[str, Any]:
    # Load per call: handlers mutate idShip, so sharing one dict would leak state.
    return json.loads((FIXTURE_DIR / name).read_text("utf-8"))


def _json(status: int, body: dict[str, Any], **headers: str) -> httpx.Response:
    return httpx.Response(status, json=body, headers=headers)


class LaPosteSuiviMock:
    def __init__(self) -> None:
        self.calls = 0
        self.requested: list[str] = []
        self.last_request: httpx.Request | None = None

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        self.last_request = request
        path = request.url.path
        if request.method != "GET" or not path.startswith(PATH_PREFIX):
            return _json(404, _fixture("idships_404.json"))

        id_ship = path[len(PATH_PREFIX) :]
        self.requested.append(id_ship)

        if id_ship.endswith("-SIM429"):
            return _json(
                429,
                {"returnCode": 429, "returnMessage": "Trop de requêtes"},
                **{"Retry-After": "2"},
            )

        sample = SAMPLES.get(id_ship[-1:])
        if sample is None:
            body = _fixture("idships_404.json")
            body["idShip"] = id_ship
            return _json(404, body)

        body = _fixture(sample)
        body["shipment"]["idShip"] = id_ship
        return _json(200, body)


mock = LaPosteSuiviMock()
# Port 8083, next to the Colissimo (8081) and Mondial Relay (8082) mocks.
app = asgi_app("La Poste Suivi v2 mock", mock.handle, delay_s=12)
