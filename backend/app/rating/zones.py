"""Postcode -> zone classification (France only in v1).

Corsica: postcodes starting with "20" (departments 2A / 2B) -> surcharge zone.
Overseas departments: 971-976 -> many services simply do not deliver there,
so a tariff without an ``overseas`` zone makes the service *unavailable*.
"""

import re
from enum import StrEnum


class Zone(StrEnum):
    MAINLAND = "mainland"
    CORSICA = "corsica"
    OVERSEAS = "overseas"
    UNSUPPORTED = "unsupported"


_POSTCODE_RE = re.compile(r"^\d{5}$")
_OVERSEAS_PREFIXES = ("971", "972", "973", "974", "975", "976")


def classify_postcode(postcode: str, country: str = "FR") -> Zone:
    """Return the rating zone for a French postcode.

    Anything we cannot place (foreign country, malformed postcode, overseas
    collectivities 977-988 except Monaco 980xx) is UNSUPPORTED.
    """
    code = postcode.strip().replace(" ", "")
    if country.upper() != "FR" or not _POSTCODE_RE.match(code):
        return Zone.UNSUPPORTED
    if code.startswith(_OVERSEAS_PREFIXES):
        return Zone.OVERSEAS
    if code.startswith("20"):
        return Zone.CORSICA
    if code.startswith("980"):  # Monaco is served as mainland France by La Poste
        return Zone.MAINLAND
    if code.startswith(("97", "98")) or code.startswith("00"):
        return Zone.UNSUPPORTED
    return Zone.MAINLAND
