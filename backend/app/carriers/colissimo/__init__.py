"""Colissimo adapter (REST/JSON). Label creation talks to the SLS mock in v1.

Request format follows the public SLS web-service spec (generateLabel). Our
shipment reference goes in ``letter.service.orderNumber`` and never changes
across retries, so an unknown outcome can be settled by looking it up.
"""

from __future__ import annotations

import base64
from datetime import date
from decimal import ROUND_CEILING, Decimal
from typing import Any

import httpx

from app.carriers.base import (
    DEFAULT_TIMEOUT,
    CarrierAdapter,
    Label,
    LabelRequest,
    PickupPoint,
    TrackingEvent,
    classify_http_status,
    send,
)
from app.carriers.errors import PermanentError

SLS_PATH = "/sls-ws/SlsServiceWSRest/2.0"
# Our service code -> SLS productCode (DOM: home without signature, BPR: post office pickup).
PRODUCT_CODES = {"colissimo_home": "DOM", "colissimo_pickup": "BPR"}


def build_generate_label_payload(
    request: LabelRequest, contract_number: str, password: str
) -> dict[str, Any]:
    try:
        product_code = PRODUCT_CODES[request.service]
    except KeyError:
        raise PermanentError("colissimo", f"unknown service {request.service!r}") from None
    if product_code == "BPR" and not request.pickup_point_id:
        raise PermanentError("colissimo", "pickup service needs pickup_point_id")
    weight = request.parcel.weight_kg.quantize(Decimal("0.01"), rounding=ROUND_CEILING)
    sender, recipient = request.sender, request.recipient
    parcel: dict[str, Any] = {"weight": str(weight)}
    if request.pickup_point_id:
        parcel["pickupLocationId"] = request.pickup_point_id
    return {
        "contractNumber": contract_number,
        "password": password,
        "outputFormat": {"x": 0, "y": 0, "outputPrintingType": "PDF_10x15_300dpi"},
        "letter": {
            "service": {
                "productCode": product_code,
                "depositDate": (request.ship_date or date.today()).isoformat(),
                "orderNumber": request.reference,
                "commercialName": sender.company or sender.name,
            },
            "parcel": parcel,
            "sender": {
                "senderParcelRef": request.reference,
                "address": {
                    "companyName": sender.company or sender.name,
                    "line2": sender.line1,
                    "countryCode": sender.country,
                    "city": sender.city,
                    "zipCode": sender.postcode,
                },
            },
            "addressee": {
                "addresseeParcelRef": request.reference,
                "address": {
                    "lastName": recipient.name,
                    "line2": recipient.line1,
                    "countryCode": recipient.country,
                    "city": recipient.city,
                    "zipCode": recipient.postcode,
                    "email": recipient.email or "",
                    "mobileNumber": recipient.phone or "",
                },
            },
        },
    }


def _first_error(body: Any) -> tuple[str | None, str]:
    for msg in (body or {}).get("messages", []) if isinstance(body, dict) else []:
        if msg.get("type") == "ERROR":
            return str(msg.get("id")), str(msg.get("messageContent", ""))
    return None, "no error message in response"


def parse_generate_label_response(reference: str, body: dict[str, Any]) -> Label:
    result = body.get("labelV2Response") or {}
    parcel_number = result.get("parcelNumber")
    if not parcel_number:
        code, message = _first_error(body)
        raise PermanentError("colissimo", f"no parcelNumber in response: {message}", code)
    pdf = body.get("label")
    return Label(
        carrier="colissimo",
        reference=reference,
        tracking_number=parcel_number,
        label_url=result.get("pdfUrl"),
        label_pdf=base64.b64decode(pdf) if pdf else None,
    )


class ColissimoAdapter(CarrierAdapter):
    code = "colissimo"

    def __init__(
        self, client: httpx.Client, base_url: str, contract_number: str, password: str
    ) -> None:
        self.client = client
        self.base_url = base_url.rstrip("/")
        self.contract_number = contract_number
        self.password = password

    def _raise_for_status(self, response: httpx.Response) -> None:
        if response.is_success:
            return
        try:
            code, message = _first_error(response.json())
        except ValueError:
            code, message = None, response.text[:200]
        err = classify_http_status(self.code, response, message)
        err.code = code or err.code
        raise err

    def create_label(self, request: LabelRequest) -> Label:
        payload = build_generate_label_payload(request, self.contract_number, self.password)
        http_request = self.client.build_request(
            "POST",
            f"{self.base_url}{SLS_PATH}/generateLabel",
            json=payload,
            timeout=DEFAULT_TIMEOUT,
        )
        response = send(self.code, self.client, http_request, creates_label=True)
        self._raise_for_status(response)
        return parse_generate_label_response(request.reference, response.json())

    def find_label(self, reference: str) -> Label | None:
        """Look up by orderNumber.

        SLS itself has no such endpoint; the mock offers one so the unknown-outcome
        flow of ADR 0002 can be demonstrated. A real integration would use the
        carrier's shipment listing or tracking by reference instead.
        """
        http_request = self.client.build_request(
            "GET",
            f"{self.base_url}{SLS_PATH}/labels",
            params={"orderNumber": reference},
            timeout=DEFAULT_TIMEOUT,
        )
        response = send(self.code, self.client, http_request, creates_label=False)
        self._raise_for_status(response)
        labels = response.json().get("labels", [])
        if not labels:
            return None
        first = labels[0]
        return Label(self.code, reference, first["parcelNumber"], first.get("pdfUrl"))

    def cancel_label(self, reference: str, tracking_number: str | None) -> None:
        """Cancel the label; the local SLS mock has no cancellation endpoint.

        A real Colissimo integration must call the carrier's cancellation API here.
        """

    def track(self, tracking_number: str) -> list[TrackingEvent]:
        raise NotImplementedError("Colissimo tracking goes through La Poste Suivi v2 (week 2)")

    def find_pickup_points(
        self, postcode: str, country: str = "FR", limit: int = 10
    ) -> list[PickupPoint]:
        raise NotImplementedError("Colissimo pickup point search is not in scope for v1")
