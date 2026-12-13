"""Schema checks on PostgreSQL: the constraints module 2 and module 4 rely on."""

from decimal import Decimal

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError

from app.models import Alert, Merchant, Shipment, ShipmentStatus

pytestmark = pytest.mark.pg


@pytest.fixture
def merchant(pg_session):
    m = Merchant(code="DEMO", name="Demo shop", api_key_hash="x" * 64)
    pg_session.add(m)
    pg_session.flush()
    return m


def shipment_values(merchant_id, order_ref="A001", reference="REF-1", **extra):
    return {
        "merchant_id": merchant_id,
        "order_ref": order_ref,
        "reference": reference,
        "carrier": "colissimo",
        "service": "colissimo_home",
        "status": ShipmentStatus.PENDING.value,
        "request_hash": "h" * 64,
        "attempts": 0,
        **extra,
    }


def test_runs_on_postgresql(pg_session):
    assert pg_session.execute(text("SELECT version()")).scalar().startswith("PostgreSQL")


def test_on_conflict_do_nothing_keeps_one_shipment(pg_session, merchant):
    # ADR 0006: the business key is a partial unique index, so the conflict target
    # must stay unspecified (claim() does the same).
    stmt = (
        insert(Shipment)
        .on_conflict_do_nothing()
        .returning(Shipment.id)
    )
    first = pg_session.execute(stmt.values(**shipment_values(merchant.id))).scalar()
    second = pg_session.execute(
        stmt.values(**shipment_values(merchant.id, reference="REF-2"))
    ).scalar()
    assert first is not None
    assert second is None  # the loser gets no row back and must read the winner's result
    count = pg_session.scalar(select(func.count()).select_from(Shipment))
    assert count == 1


def test_two_active_shipments_for_one_order_are_rejected(pg_session, merchant):
    pg_session.add(Shipment(**shipment_values(merchant.id)))
    pg_session.flush()

    pg_session.add(Shipment(**shipment_values(merchant.id, reference="REF-2")))
    with pytest.raises(IntegrityError):
        pg_session.flush()


def test_cancelled_and_active_shipments_can_coexist(pg_session, merchant):
    pg_session.add(
        Shipment(
            **shipment_values(
                merchant.id,
                status=ShipmentStatus.CANCELLED.value,
            )
        )
    )
    pg_session.flush()
    pg_session.add(Shipment(**shipment_values(merchant.id, reference="REF-2")))
    pg_session.flush()

    count = pg_session.scalar(select(func.count()).select_from(Shipment))
    assert count == 2


def test_same_order_ref_allowed_for_another_merchant(pg_session, merchant):
    other = Merchant(code="OTHER", name="Other", api_key_hash="y" * 64)
    pg_session.add(other)
    pg_session.flush()
    pg_session.add_all(
        [
            Shipment(**shipment_values(merchant.id)),
            Shipment(**shipment_values(other.id, reference="REF-2")),
        ]
    )
    pg_session.flush()


def test_reference_is_unique(pg_session, merchant):
    pg_session.add(Shipment(**shipment_values(merchant.id)))
    pg_session.flush()
    pg_session.add(Shipment(**shipment_values(merchant.id, order_ref="A002")))
    with pytest.raises(IntegrityError):
        pg_session.flush()


def test_status_check_constraint(pg_session, merchant):
    pg_session.add(Shipment(**shipment_values(merchant.id, status="lost")))
    with pytest.raises(IntegrityError):
        pg_session.flush()


def test_price_is_exact_decimal(pg_session, merchant):
    s = Shipment(**shipment_values(merchant.id, price_eur=Decimal("15.63")))
    pg_session.add(s)
    pg_session.flush()
    pg_session.expire(s)
    assert s.price_eur == Decimal("15.63")


def test_one_alert_per_shipment_and_type(pg_session, merchant):
    s = Shipment(**shipment_values(merchant.id))
    pg_session.add(s)
    pg_session.flush()
    pg_session.add(Alert(shipment_id=s.id, alert_type="stale"))
    pg_session.flush()
    pg_session.add(Alert(shipment_id=s.id, alert_type="stale"))
    with pytest.raises(IntegrityError):
        pg_session.flush()


def test_migrations_match_models(pg_engine):
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from app.db.base import Base

    with pg_engine.connect() as conn:
        ctx = MigrationContext.configure(conn, opts={"compare_type": True})
        assert compare_metadata(ctx, Base.metadata) == []
