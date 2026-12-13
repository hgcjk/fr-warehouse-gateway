"""幂等地创建演示商户 DEMO 并导入 fixtures/orders/demo_orders.csv。"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402

from app.api.routes.orders import import_order_rows, parse_orders_csv  # noqa: E402
from app.config import REPO_ROOT  # noqa: E402
from app.core.security import hash_api_key  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.models.merchant import Merchant  # noqa: E402
from app.schemas.orders import OrderImportResult  # noqa: E402

DEMO_CSV = REPO_ROOT / "fixtures" / "orders" / "demo_orders.csv"


def seed_into(session: Session) -> OrderImportResult:
    """Create the DEMO merchant when needed and import the demo orders.

    The caller owns the transaction, so the reset script can truncate and reseed
    in one transaction; the result is not committed here.
    """
    rows, errors = parse_orders_csv(DEMO_CSV.read_text("utf-8-sig"))
    merchant = session.scalar(select(Merchant).where(Merchant.code == "DEMO"))
    if merchant is None:
        merchant = Merchant(
            code="DEMO",
            name="演示商户",
            api_key_hash=hash_api_key("demo-key"),
        )
        session.add(merchant)
        session.flush()
    return import_order_rows(session, merchant.id, rows, errors)


def seed(
    session_factory: sessionmaker[Session] = SessionLocal,
) -> OrderImportResult:
    with session_factory() as session:
        result = seed_into(session)
        session.commit()
    print(
        f"演示数据导入完成：created={result.created}, "
        f"skipped={len(result.skipped)}, errors={len(result.errors)}"
    )
    return result


if __name__ == "__main__":
    seed()
