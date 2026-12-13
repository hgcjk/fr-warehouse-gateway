"""Reset the demo data set, optionally creating labels for the first four orders.

    .\\.venv\\Scripts\\python.exe scripts\\reset_demo.py [--with-shipments]

The reset keeps merchants (and the DEMO merchant's API key) but truncates the
transactional tables and reseeds the orders from fixtures. Label creation is
best effort: a carrier failure is logged and never aborts the reset.
"""

from __future__ import annotations

import argparse
import logging
import sys
from dataclasses import replace
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select, text  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402

from app.carriers.base import Address  # noqa: E402
from app.config import settings  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.models.merchant import Merchant  # noqa: E402
from app.models.order import Order  # noqa: E402
from app.models.shipment import ShipmentStatus  # noqa: E402
from app.rating.pipeline import Parcel  # noqa: E402
from app.shipping.quoting import quote_for_request, sender_address  # noqa: E402
from app.shipping.service import ShipmentRequest, ShippingService  # noqa: E402
from scripts import seed_demo  # noqa: E402

logger = logging.getLogger(__name__)

TRUNCATE_SQL = "TRUNCATE alerts, tracking_events, shipments, orders RESTART IDENTITY CASCADE"
DEMO_MERCHANT_CODE = "DEMO"
DEMO_SHIPMENT_COUNT = 4
DEMO_CARRIER = "colissimo"
DEMO_SERVICE = "colissimo_home"


def _request_from_order(merchant: Merchant, order: Order) -> ShipmentRequest:
    """Build the Colissimo home request used to demo a created shipment."""
    request = ShipmentRequest(
        merchant_id=merchant.id,
        merchant_code=merchant.code,
        order_ref=order.order_ref,
        carrier=DEMO_CARRIER,
        service=DEMO_SERVICE,
        sender=sender_address(),
        recipient=Address(
            name=order.recipient_name,
            line1=order.address_line,
            postcode=order.postcode,
            city=order.city,
            country=order.country,
        ),
        parcel=Parcel(
            weight_kg=order.weight_kg,
            length_cm=order.length_cm,
            width_cm=order.width_cm,
            height_cm=order.height_cm,
        ),
        order_id=order.id,
        delivery_mode="home",
    )
    quote = next(
        (
            q
            for q in quote_for_request(request)
            if q.carrier == DEMO_CARRIER and q.service == DEMO_SERVICE
        ),
        None,
    )
    if quote is None:
        raise LookupError(f"{DEMO_CARRIER}/{DEMO_SERVICE} has no quote for {order.order_ref}")
    return replace(request, price_eur=quote.price, delivery_mode=quote.delivery_mode)


def get_shipping_service() -> ShippingService:
    """Build the app shipping service, resolved at call time so tests can stub it."""
    from app.api.deps import get_shipping_service as build_service

    return build_service()


def _create_demo_shipments(session_factory: sessionmaker[Session]) -> None:
    with session_factory() as session:
        merchant = session.scalar(
            select(Merchant).where(Merchant.code == DEMO_MERCHANT_CODE)
        )
        if merchant is None:
            logger.warning("demo_reset: DEMO merchant is missing, skipping shipments")
            return
        orders = list(
            session.scalars(
                select(Order)
                .where(Order.merchant_id == merchant.id)
                .order_by(Order.id)
                .limit(DEMO_SHIPMENT_COUNT)
            )
        )

    try:
        service = get_shipping_service()
    except Exception:
        logger.exception("demo_reset: cannot build the shipping service")
        return

    for order in orders:
        try:
            outcome = service.create(_request_from_order(merchant, order))
        except Exception:
            logger.exception(
                "demo_reset: shipment creation failed", extra={"order_ref": order.order_ref}
            )
            continue
        if outcome.status is not ShipmentStatus.CREATED:
            logger.warning(
                "demo_reset: shipment not created",
                extra={"order_ref": order.order_ref, "status": outcome.status.value},
            )


def reset(session_factory: sessionmaker[Session], *, with_shipments: bool) -> int:
    """Truncate transactional demo data, reseed orders and return their count."""
    with session_factory() as session:
        session.execute(text(TRUNCATE_SQL))
        result = seed_demo.seed_into(session)
        session.commit()

    logger.info(
        "demo_reset",
        extra={"orders": result.created, "with_shipments": with_shipments},
    )
    if with_shipments:
        _create_demo_shipments(session_factory)
    return result.created


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--with-shipments",
        action="store_true",
        help="also create Colissimo home labels for the first four demo orders",
    )
    args = parser.parse_args()
    configure_logging(settings.log_level, settings.log_json)
    created = reset(SessionLocal, with_shipments=args.with_shipments)
    print(f"演示数据重置完成：orders={created}, with_shipments={args.with_shipments}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
