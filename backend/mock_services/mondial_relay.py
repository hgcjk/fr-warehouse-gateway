"""Mondial Relay mock: WSI2_CreationEtiquette + WSI4_PointRelais_Recherche.

Run: uvicorn mock_services.mondial_relay:app --port 8082
SOAP 1.1 as in Web Service doc v5.6. The security key is recomputed here from the
documented parameter order (kept separately from the adapter on purpose: the mock
plays the server). STAT codes used:
  0 ok, 1 invalid brand, 20 invalid weight, 30/31 invalid destination or postcode,
  80 tracking code registered (only via -SIM80), 95 brand account not enabled
  (real-credential sample only), 97 invalid security key, 99 generic service error
  (via -SIM99). Meanings to be re-checked against the doc.
"""

from __future__ import annotations

import hashlib
import itertools
import os
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

import httpx

from mock_services import TIMEOUT, asgi_app

NS = "http://www.mondialrelay.fr/webservice/"
SOAP_NS = "http://schemas.xmlsoap.org/soap/envelope/"
ORDER = (
    "Enseigne ModeCol ModeLiv NDossier NClient Expe_Langage Expe_Ad1 Expe_Ad2 Expe_Ad3 "
    "Expe_Ad4 Expe_Ville Expe_CP Expe_Pays Expe_Tel1 Expe_Tel2 Expe_Mail Dest_Langage "
    "Dest_Ad1 Dest_Ad2 Dest_Ad3 Dest_Ad4 Dest_Ville Dest_CP Dest_Pays Dest_Tel1 Dest_Tel2 "
    "Dest_Mail Poids Longueur Taille NbColis CRT_Valeur CRT_Devise Exp_Valeur Exp_Devise "
    "COL_Rel_Pays COL_Rel LIV_Rel_Pays LIV_Rel TAvisage TReprise Montage TRDV Assurance "
    "Instructions"
).split()
RECHERCHE_ORDER = (
    "Enseigne Pays NumPointRelais Ville CP Latitude Longitude Taille Poids Action "
    "DelaiEnvoi RayonRecherche TypeActivite NACE NombreResultats"
).split()
CITY_NAMES = {"20000": "AJACCIO", "75011": "PARIS"}
OPENING_HOURS = (("0900", "1200"), ("1400", "1900"))
SATURDAY_HOURS = (("0900", "1200"),)
CLOSED = (("0000", "0000"),)


def _envelope(method: str, fields: dict[str, str]) -> httpx.Response:
    inner = "".join(f"<{k}>{escape(v)}</{k}>" for k, v in fields.items())
    xml = (
        '<?xml version="1.0" encoding="utf-8"?>'
        f'<soap:Envelope xmlns:soap="{SOAP_NS}"><soap:Body>'
        f'<{method}Response xmlns="{NS}"><{method}Result>{inner}</{method}Result>'
        f"</{method}Response></soap:Body></soap:Envelope>"
    )
    return httpx.Response(200, content=xml.encode(), headers={"Content-Type": "text/xml"})


def _fault(status: int, text: str) -> httpx.Response:
    xml = (
        f'<?xml version="1.0" encoding="utf-8"?><soap:Envelope xmlns:soap="{SOAP_NS}">'
        f"<soap:Body><soap:Fault><faultcode>soap:Server</faultcode>"
        f"<faultstring>{escape(text)}</faultstring></soap:Fault></soap:Body></soap:Envelope>"
    )
    return httpx.Response(status, content=xml.encode(), headers={"Content-Type": "text/xml"})


def _fields(node: ET.Element) -> dict[str, str]:
    return {child.tag.split("}")[-1]: (child.text or "") for child in node}


def _hours_xml(day: str, slots: tuple[tuple[str, str], ...]) -> str:
    values = "".join(f"<string>{start}</string><string>{end}</string>" for start, end in slots)
    return f"<Horaires_{day}>{values}</Horaires_{day}>"


def _point_xml(index: int, postcode: str, country: str) -> str:
    """One fake relay: 6-digit number, comma decimals, open Monday to Saturday."""
    number = f"{(int(postcode) + index) % 1_000_000:06d}"
    latitude = f"{41.9192 + index / 100:.4f}".replace(".", ",")
    longitude = f"{8.7386 + index / 100:.4f}".replace(".", ",")
    hours = "".join(
        [
            _hours_xml("Lundi", OPENING_HOURS),
            _hours_xml("Mardi", OPENING_HOURS),
            _hours_xml("Mercredi", OPENING_HOURS),
            _hours_xml("Jeudi", OPENING_HOURS),
            _hours_xml("Vendredi", OPENING_HOURS),
            _hours_xml("Samedi", SATURDAY_HOURS),
            _hours_xml("Dimanche", CLOSED),
        ]
    )
    return (
        "<PointRelais_Details>"
        f"<Num>{number}</Num>"
        f"<LgAdr1>RELAIS TABAC {postcode}-{index}</LgAdr1>"
        "<LgAdr2></LgAdr2>"
        f"<LgAdr3>{index} RUE DU RELAIS</LgAdr3>"
        "<LgAdr4></LgAdr4>"
        f"<CP>{postcode}</CP>"
        f"<Ville>{CITY_NAMES.get(postcode, 'VILLE')}</Ville>"
        f"<Pays>{escape(country)}</Pays>"
        f"<Latitude>{latitude}</Latitude>"
        f"<Longitude>{longitude}</Longitude>"
        "<TypeActivite>REL</TypeActivite>"
        "<NACE>5320Z</NACE>"
        f"{hours}"
        "</PointRelais_Details>"
    )


def _recherche_envelope(stat: str, points: list[str]) -> httpx.Response:
    method = "WSI4_PointRelais_Recherche"
    inner = f"<STAT>{stat}</STAT><PointsRelais>{''.join(points)}</PointsRelais>"
    xml = (
        '<?xml version="1.0" encoding="utf-8"?>'
        f'<soap:Envelope xmlns:soap="{SOAP_NS}"><soap:Body>'
        f'<{method}Response xmlns="{NS}"><{method}Result>{inner}</{method}Result>'
        f"</{method}Response></soap:Body></soap:Envelope>"
    )
    return httpx.Response(200, content=xml.encode(), headers={"Content-Type": "text/xml"})


class MondialRelayMock:
    def __init__(self, enseigne: str, private_key: str) -> None:
        self.enseigne = enseigne
        self.private_key = private_key
        self.labels: dict[str, list[str]] = {}
        self.calls = 0
        self._seq = itertools.count(1)

    def handle(self, request: httpx.Request) -> httpx.Response | object:
        self.calls += 1
        action = request.headers.get("SOAPAction", "").strip('"')
        try:
            root = ET.fromstring(request.content)
        except ET.ParseError:
            return _fault(400, "Malformed XML")
        if action == f"{NS}WSI2_CreationEtiquette":
            node = root.find(f".//{{{NS}}}WSI2_CreationEtiquette")
            if node is None:
                return _fault(400, "Missing WSI2_CreationEtiquette")
            return self._create(_fields(node))
        if action == f"{NS}WSI4_PointRelais_Recherche":
            node = root.find(f".//{{{NS}}}WSI4_PointRelais_Recherche")
            if node is None:
                return _fault(400, "Missing WSI4_PointRelais_Recherche")
            return self._recherche(_fields(node))
        return _fault(500, f"Unknown SOAPAction {action!r}")

    def _create(self, p: dict[str, str]) -> httpx.Response | object:
        method = "WSI2_CreationEtiquette"
        ref = p.get("NDossier", "")
        if ref.endswith("-SIM500"):
            return _fault(500, "Server was unable to process request")
        if ref.endswith("-SIM429"):
            response = _fault(429, "Too many requests")
            response.headers["Retry-After"] = "2"
            return response
        if ref.endswith("-SIM99"):
            return _envelope(method, {"STAT": "99"})
        if ref.endswith("-SIM80"):
            return _envelope(method, {"STAT": "80"})
        if p.get("Enseigne", "").strip() != self.enseigne:
            return _envelope(method, {"STAT": "1"})
        raw = "".join(p.get(name, "") for name in ORDER) + self.private_key
        expected = hashlib.md5(raw.encode("utf-8")).hexdigest().upper()  # noqa: S324
        if p.get("Security") != expected:
            return _envelope(method, {"STAT": "97"})
        if not p.get("Poids", "").isdigit() or not 10 <= int(p["Poids"]) <= 30000:
            return _envelope(method, {"STAT": "20"})
        if len(p.get("Dest_CP", "")) != 5:
            return _envelope(method, {"STAT": "30"})
        if p.get("ModeLiv") == "24R" and not p.get("LIV_Rel"):
            return _envelope(method, {"STAT": "31"})

        number = f"{next(self._seq):08d}"
        self.labels.setdefault(ref, []).append(number)
        if ref.endswith("-SIMTIMEOUT"):
            return TIMEOUT
        url = f"/ww2/PDF/StickerMaker2.aspx?ens={self.enseigne}&expedition={number}&format=10x15"
        return _envelope(method, {"STAT": "0", "ExpeditionNum": number, "URL_Etiquette": url})

    def _recherche(self, p: dict[str, str]) -> httpx.Response:
        if p.get("Enseigne", "").strip() != self.enseigne:
            return _recherche_envelope("1", [])
        raw = "".join(p.get(name, "") for name in RECHERCHE_ORDER) + self.private_key
        expected = hashlib.md5(raw.encode("utf-8")).hexdigest().upper()  # noqa: S324
        if p.get("Security") != expected:
            return _recherche_envelope("97", [])
        postcode = p.get("CP", "").strip()
        if len(postcode) != 5 or not postcode.isdigit():
            return _recherche_envelope("30", [])
        if postcode.startswith("00"):
            return _recherche_envelope("0", [])
        try:
            requested = int(p.get("NombreResultats") or 5)
        except ValueError:
            requested = 5
        count = max(0, min(requested, 5))
        country = p.get("Pays", "").strip() or "FR"
        points = [_point_xml(index, postcode, country) for index in range(1, count + 1)]
        return _recherche_envelope("0", points)


mock = MondialRelayMock(
    os.environ.get("MONDIAL_RELAY_ENSEIGNE", "MOCKMR01"),
    os.environ.get("MONDIAL_RELAY_PRIVATE_KEY", "mock-private-key"),
)
app = asgi_app("Mondial Relay mock", mock.handle, delay_s=12)
