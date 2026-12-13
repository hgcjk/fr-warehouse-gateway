"""Shared sample data for carrier contract tests (fake people, real postcodes)."""

from datetime import date
from decimal import Decimal as D
from pathlib import Path

from app.carriers.base import Address, LabelRequest
from app.config import REPO_ROOT
from app.rating.pipeline import Parcel

FIXTURES = REPO_ROOT / "fixtures" / "carriers"

SENDER = Address(
    name="Entrepot Demo", company="ENTREPOT DEMO", line1="12 rue des Docks",
    postcode="93200", city="Saint-Denis", phone="0102030405",
)  # fmt: skip
RECIPIENT = Address(
    name="Camille Martin", line1="3 cours Napoleon", postcode="20000", city="Ajaccio",
    phone="0601020304", email="camille.martin@example.com",
)  # fmt: skip


def label_request(reference: str = "OW-DEMO-A001", service: str = "colissimo_home", **kw):
    return LabelRequest(
        reference=reference,
        service=service,
        sender=SENDER,
        recipient=RECIPIENT,
        parcel=Parcel(D("2.3"), D("30"), D("20"), D("15")),
        ship_date=date(2026, 12, 14),
        **kw,
    )


def fixture(path: str) -> Path:
    return FIXTURES / path
