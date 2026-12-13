"""Colissimo SLS mock (generateLabel) that can reproduce "timed out but label created".

Run: uvicorn mock_services.colissimo:app --port 8081
Format follows the public SLS spec; the real service answers multipart (MTOM) with
the PDF as an attachment, the mock simplifies to JSON with the PDF in base64 under
``label``. ``GET .../labels?orderNumber=`` is a mock-only lookup used to settle
unknown outcomes (see ColissimoAdapter.find_label).

Like the real service, every successful generateLabel creates a NEW parcel number,
so a blind retry after a timeout produces a duplicate label.
"""

from __future__ import annotations

import base64
import itertools
import json
import os
from typing import Any

import httpx

from mock_services import TIMEOUT, asgi_app

PATH = "/sls-ws/SlsServiceWSRest/2.0"
FAKE_PDF = b"%PDF-1.4\n% DEMONSTRATION - mock Colissimo label\n%%EOF\n"
PRODUCT_CODES = {"DOM", "DOS", "BPR", "A2P"}


def _messages(id_: str, content: str, type_: str = "ERROR") -> dict[str, Any]:
    return {"messages": [{"id": id_, "type": type_, "messageContent": content}]}


def _json(status: int, body: dict[str, Any], **headers: str) -> httpx.Response:
    return httpx.Response(status, json=body, headers=headers)


class ColissimoMock:
    def __init__(self, contract_number: str, password: str) -> None:
        self.contract_number = contract_number
        self.password = password
        self.labels: dict[str, list[str]] = {}  # orderNumber -> parcel numbers
        self.calls = 0
        self._seq = itertools.count(1)

    def handle(self, request: httpx.Request) -> httpx.Response | object:
        self.calls += 1
        if request.method == "POST" and request.url.path == f"{PATH}/generateLabel":
            return self._generate_label(request)
        if request.method == "GET" and request.url.path == f"{PATH}/labels":
            order_number = request.url.params.get("orderNumber", "")
            labels = [
                {"parcelNumber": n, "pdfUrl": None} for n in self.labels.get(order_number, [])
            ]
            return _json(200, {"labels": labels})
        return _json(404, _messages("404", "Not found"))

    def _generate_label(self, request: httpx.Request) -> httpx.Response | object:
        try:
            body = json.loads(request.content)
            letter = body["letter"]
            order_number = letter["service"]["orderNumber"]
        except (ValueError, KeyError, TypeError):
            return _json(400, _messages("30000", "Requête invalide"))

        if order_number.endswith("-SIM500"):
            return _json(500, _messages("50000", "Erreur technique"))
        if order_number.endswith("-SIM429"):
            return _json(429, _messages("42900", "Trop de requêtes"), **{"Retry-After": "2"})
        if (
            body.get("contractNumber") != self.contract_number
            or body.get("password") != self.password
        ):
            return _json(400, _messages("30001", "Identifiant ou mot de passe incorrect"))
        if letter["service"].get("productCode") not in PRODUCT_CODES:
            return _json(400, _messages("30100", "Le code produit est incorrect"))
        try:
            weight = float(letter["parcel"]["weight"])
        except (KeyError, TypeError, ValueError):
            weight = -1
        if not 0 < weight <= 30:
            return _json(400, _messages("30200", "Le poids du colis est incorrect"))
        zip_code = letter["addressee"]["address"].get("zipCode", "")
        if len(zip_code) != 5 or not zip_code.isdigit():
            return _json(400, _messages("30220", "Le code postal du destinataire est incorrect"))

        parcel_number = f"6A{next(self._seq):011d}"
        self.labels.setdefault(order_number, []).append(parcel_number)
        if order_number.endswith("-SIMTIMEOUT"):
            return TIMEOUT  # created on our side, the caller never hears back
        return _json(
            200,
            {
                **_messages("0", "La requête a été traitée avec succès", "INFO"),
                "labelV2Response": {
                    "parcelNumber": parcel_number,
                    "parcelNumberPartner": None,
                    "pdfUrl": None,
                },
                "label": base64.b64encode(FAKE_PDF).decode("ascii"),
            },
        )


mock = ColissimoMock(
    os.environ.get("COLISSIMO_CONTRACT_NUMBER", "123456"),
    os.environ.get("COLISSIMO_PASSWORD", "mock-password"),
)
app = asgi_app("Colissimo SLS mock", mock.handle, delay_s=12)
