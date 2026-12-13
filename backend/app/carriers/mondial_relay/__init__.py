"""Mondial Relay adapter (SOAP Web Service v5.6, WSI2_CreationEtiquette).

Mondial Relay answers HTTP 200 even on errors; the outcome is the ``STAT`` field.
This adapter is where those codes become our error classes (ADR 0003).
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from decimal import ROUND_CEILING, Decimal, InvalidOperation
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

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
from app.carriers.errors import CarrierError, PermanentError, RetryableError

NS = "http://www.mondialrelay.fr/webservice/"
SOAP_NS = "http://schemas.xmlsoap.org/soap/envelope/"

# Parameter order of WSI2_CreationEtiquette; the security key hashes values in this order.
CREATION_ETIQUETTE_PARAMS = (
    "Enseigne", "ModeCol", "ModeLiv", "NDossier", "NClient",
    "Expe_Langage", "Expe_Ad1", "Expe_Ad2", "Expe_Ad3", "Expe_Ad4",
    "Expe_Ville", "Expe_CP", "Expe_Pays", "Expe_Tel1", "Expe_Tel2", "Expe_Mail",
    "Dest_Langage", "Dest_Ad1", "Dest_Ad2", "Dest_Ad3", "Dest_Ad4",
    "Dest_Ville", "Dest_CP", "Dest_Pays", "Dest_Tel1", "Dest_Tel2", "Dest_Mail",
    "Poids", "Longueur", "Taille", "NbColis",
    "CRT_Valeur", "CRT_Devise", "Exp_Valeur", "Exp_Devise",
    "COL_Rel_Pays", "COL_Rel", "LIV_Rel_Pays", "LIV_Rel",
    "TAvisage", "TReprise", "Montage", "TRDV", "Assurance", "Instructions",
)  # fmt: skip

# Parameter order of WSI4_PointRelais_Recherche. The security key hashes the values
# in this order, then the private key (same scheme as creation). Order is taken from
# the v5.6 documentation and must be checked against the doc (see task T005).
RECHERCHE_PARAMS = (
    "Enseigne", "Pays", "NumPointRelais", "Ville", "CP", "Latitude", "Longitude",
    "Taille", "Poids", "Action", "DelaiEnvoi", "RayonRecherche", "TypeActivite",
    "NACE", "NombreResultats",
)  # fmt: skip

# Our service code -> ModeLiv ("24R": Point Relais, "HOM": home delivery).
DELIVERY_MODES = {"mondial_relay_pickup": "24R", "mondial_relay_home": "HOM"}

# STAT codes that are worth retrying (temporary service errors); 0 is success,
# everything else is a request / business error that a retry cannot fix.
RETRYABLE_STATS = {"98", "99"}


def security_key(values: Mapping[str, str], order: tuple[str, ...], private_key: str) -> str:
    """Concatenate parameter values in order + private key, MD5, upper-case hex."""
    raw = "".join(values.get(name, "") for name in order) + private_key
    return hashlib.md5(raw.encode("utf-8")).hexdigest().upper()  # noqa: S324 (carrier protocol)


def build_creation_params(request: LabelRequest, enseigne: str) -> dict[str, str]:
    try:
        mode_liv = DELIVERY_MODES[request.service]
    except KeyError:
        raise PermanentError("mondial_relay", f"unknown service {request.service!r}") from None
    if mode_liv == "24R" and not request.pickup_point_id:
        raise PermanentError("mondial_relay", "Point Relais service needs pickup_point_id")
    grams = (request.parcel.weight_kg * 1000).to_integral_value(rounding=ROUND_CEILING)
    s, r = request.sender, request.recipient
    params = {
        "Enseigne": enseigne,
        "ModeCol": "CCC",
        "ModeLiv": mode_liv,
        "NDossier": request.reference,
        "NClient": "",
        "Expe_Langage": "FR",
        "Expe_Ad1": (s.company or s.name).upper(),
        "Expe_Ad3": s.line1.upper(),
        "Expe_Ville": s.city.upper(),
        "Expe_CP": s.postcode,
        "Expe_Pays": s.country,
        "Expe_Tel1": s.phone or "",
        "Dest_Langage": "FR",
        "Dest_Ad1": r.name.upper(),
        "Dest_Ad3": r.line1.upper(),
        "Dest_Ville": r.city.upper(),
        "Dest_CP": r.postcode,
        "Dest_Pays": r.country,
        "Dest_Tel1": r.phone or "",
        "Dest_Mail": r.email or "",
        "Poids": str(int(grams)),
        "NbColis": "1",
        "CRT_Valeur": "0",
    }
    if request.parcel.longest_side_cm is not None:
        params["Longueur"] = str(int(request.parcel.longest_side_cm.to_integral_value()))
    if mode_liv == "24R":
        params["LIV_Rel_Pays"] = r.country
        params["LIV_Rel"] = request.pickup_point_id or ""
    return params


def build_recherche_params(
    postcode: str, country: str, limit: int, enseigne: str
) -> dict[str, str]:
    """Build WSI4_PointRelais_Recherche fields; v1 only searches by postcode."""
    limit = min(max(limit, 1), 30)
    params = dict.fromkeys(RECHERCHE_PARAMS, "")
    params.update(
        {
            "Enseigne": enseigne,
            "Pays": country,
            "CP": postcode,
            "NombreResultats": str(limit),
        }
    )
    return params


def soap_envelope(method: str, params: Mapping[str, str]) -> str:
    fields = "".join(f"<{k}>{escape(v)}</{k}>" for k, v in params.items())
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        f'<soap:Envelope xmlns:soap="{SOAP_NS}"><soap:Body>'
        f'<{method} xmlns="{NS}">{fields}</{method}>'
        "</soap:Body></soap:Envelope>"
    )


def parse_result_element(xml_text: str, method: str) -> ET.Element:
    """Return the ``<method>Result`` node, keeping nested nodes for pickup parsing."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise RetryableError("mondial_relay", f"unreadable SOAP response: {exc}") from exc
    result = root.find(f".//{{{NS}}}{method}Result")
    if result is None:
        raise RetryableError("mondial_relay", f"no {method}Result in SOAP response")
    return result


def flat_fields(result: ET.Element) -> dict[str, str]:
    """Return the direct text children of a result node (STAT, ExpeditionNum, ...)."""
    return {child.tag.split("}")[-1]: (child.text or "") for child in result}


def parse_result(xml_text: str, method: str) -> dict[str, str]:
    """Return the flat fields of ``<method>Result`` (STAT, ExpeditionNum, ...)."""
    return flat_fields(parse_result_element(xml_text, method))


DAY_FIELDS = (
    ("Horaires_Lundi", "mon"),
    ("Horaires_Mardi", "tue"),
    ("Horaires_Mercredi", "wed"),
    ("Horaires_Jeudi", "thu"),
    ("Horaires_Vendredi", "fri"),
    ("Horaires_Samedi", "sat"),
    ("Horaires_Dimanche", "sun"),
)


def _local_name(node: ET.Element) -> str:
    return node.tag.split("}")[-1]


def _text(node: ET.Element | None) -> str:
    return "" if node is None else (node.text or "").strip()


def _decimal_or_none(value: str) -> Decimal | None:
    """Parse the carrier's comma decimal (``41,9192``); an empty field means None."""
    value = value.strip().replace(",", ".")
    if not value:
        return None
    try:
        return Decimal(value)
    except InvalidOperation:
        return None


def _opening_hours(node: ET.Element) -> dict[str, str]:
    """Turn pairs of ``0900``/``1200`` into ``09:00-12:00`` per weekday.

    ``0000``/``0000`` means closed, so that day is left out of the mapping.
    """
    hours: dict[str, str] = {}
    for tag, day in DAY_FIELDS:
        day_node = node.find(f"{{{NS}}}{tag}")
        if day_node is None:
            day_node = next((child for child in node if _local_name(child) == tag), None)
        if day_node is None:
            continue
        values = [_text(slot) for slot in day_node if _local_name(slot) == "string"]
        slots: list[str] = []
        for start, end in zip(values[::2], values[1::2], strict=False):
            if start == end == "0000":
                continue
            if len(start) != 4 or len(end) != 4:
                continue
            slots.append(f"{start[:2]}:{start[2:]}-{end[:2]}:{end[2:]}")
        if slots:
            hours[day] = ", ".join(slots)
    return hours


def parse_points(fields_xml: ET.Element | str) -> list[PickupPoint]:
    """Parse ``.../PointsRelais/PointRelais_Details`` into pickup points.

    The argument is usually the ``WSI4_PointRelais_RechercheResult`` element; XML
    text and any ancestor element are accepted too.
    """
    if isinstance(fields_xml, str):
        fields_xml = parse_result_element(fields_xml, "WSI4_PointRelais_Recherche")
    points: list[PickupPoint] = []
    for node in fields_xml.iter():
        if _local_name(node) != "PointRelais_Details":
            continue
        children = {_local_name(child): child for child in node}
        points.append(
            PickupPoint(
                id=_text(children.get("Num")),
                name=_text(children.get("LgAdr1")),
                address=_text(children.get("LgAdr3")),
                postcode=_text(children.get("CP")),
                city=_text(children.get("Ville")),
                country=_text(children.get("Pays")) or "FR",
                latitude=_decimal_or_none(_text(children.get("Latitude"))),
                longitude=_decimal_or_none(_text(children.get("Longitude"))),
                opening_hours=_opening_hours(node),
            )
        )
    return points


def error_for_stat(stat: str) -> CarrierError | None:
    """Translate a STAT code; None means success."""
    if stat == "0":
        return None
    if stat in RETRYABLE_STATS:
        return RetryableError("mondial_relay", "temporary service error", stat)
    if stat == "97":
        return PermanentError("mondial_relay", "invalid security key", stat)
    return PermanentError("mondial_relay", "request rejected", stat)


class MondialRelayAdapter(CarrierAdapter):
    code = "mondial_relay"

    def __init__(
        self, client: httpx.Client, base_url: str, enseigne: str, private_key: str
    ) -> None:
        self.client = client
        self.base_url = base_url
        self.enseigne = enseigne
        self.private_key = private_key

    def _call_node(
        self, method: str, params: dict[str, str], *, creates_label: bool
    ) -> ET.Element:
        """POST one SOAP call and return its result node after checking ``STAT``."""
        http_request = self.client.build_request(
            "POST",
            self.base_url,
            content=soap_envelope(method, params).encode("utf-8"),
            headers={
                "Content-Type": "text/xml; charset=utf-8",
                "SOAPAction": f'"{NS}{method}"',
            },
            timeout=DEFAULT_TIMEOUT,
        )
        response = send(self.code, self.client, http_request, creates_label=creates_label)
        if not response.is_success:
            raise classify_http_status(self.code, response, f"HTTP {response.status_code}")
        result = parse_result_element(response.text, method)
        error = error_for_stat(flat_fields(result).get("STAT", ""))
        if error is not None:
            raise error
        return result

    def _call(self, method: str, params: dict[str, str], *, creates_label: bool) -> dict[str, str]:
        return flat_fields(self._call_node(method, params, creates_label=creates_label))

    def create_label(self, request: LabelRequest) -> Label:
        params = build_creation_params(request, self.enseigne)
        params["Security"] = security_key(params, CREATION_ETIQUETTE_PARAMS, self.private_key)
        fields = self._call("WSI2_CreationEtiquette", params, creates_label=True)
        url = fields.get("URL_Etiquette") or None
        return Label(
            carrier=self.code,
            reference=request.reference,
            tracking_number=fields["ExpeditionNum"],
            label_url=f"https://www.mondialrelay.com{url}" if url and url.startswith("/") else url,
        )

    # find_label: MR has no lookup by our NDossier -> base class raises LookupNotSupportedError.

    def cancel_label(self, reference: str, tracking_number: str | None) -> None:
        """Cancel the label; the local Mondial Relay mock has no cancel endpoint.

        A real Mondial Relay integration must call the carrier's cancellation API here.
        """

    def track(self, tracking_number: str) -> list[TrackingEvent]:
        raise NotImplementedError("tracking goes through La Poste Suivi v2 / WSI2_TracingColis")

    def find_pickup_points(
        self, postcode: str, country: str = "FR", limit: int = 10
    ) -> list[PickupPoint]:
        params = build_recherche_params(postcode, country, limit, self.enseigne)
        params["Security"] = security_key(params, RECHERCHE_PARAMS, self.private_key)
        result = self._call_node(
            "WSI4_PointRelais_Recherche", params, creates_label=False
        )
        return parse_points(result)
