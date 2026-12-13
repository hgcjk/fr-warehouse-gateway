"""Mondial Relay WSI2_CreationEtiquette mock, including HTTP 200 + STAT != 0 failures.

Run: uvicorn mock_services.mondial_relay:app --port 8082
SOAP 1.1 as in Web Service doc v5.6. The security key is recomputed here from the
documented parameter order (kept separately from the adapter on purpose: the mock
plays the server). STAT codes used:
  0 ok, 1 invalid brand, 20 invalid weight, 30/31 invalid destination,
  80 tracking code registered (only via -SIM80), 97 invalid security key,
  99 generic service error (via -SIM99). Meanings to be re-checked against the doc.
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
        if action != f"{NS}WSI2_CreationEtiquette":
            return _fault(500, f"Unknown SOAPAction {action!r}")
        try:
            root = ET.fromstring(request.content)
        except ET.ParseError:
            return _fault(400, "Malformed XML")
        node = root.find(f".//{{{NS}}}WSI2_CreationEtiquette")
        if node is None:
            return _fault(400, "Missing WSI2_CreationEtiquette")
        p = {child.tag.split("}")[-1]: (child.text or "") for child in node}
        return self._create(p)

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


mock = MondialRelayMock(
    os.environ.get("MONDIAL_RELAY_ENSEIGNE", "MOCKMR01"),
    os.environ.get("MONDIAL_RELAY_PRIVATE_KEY", "mock-private-key"),
)
app = asgi_app("Mondial Relay WSI2 mock", mock.handle, delay_s=12)
