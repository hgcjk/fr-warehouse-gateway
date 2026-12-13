"""幂等地创建演示商户 DEMO 并导入 fixtures/orders/demo_orders.csv。"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select  # noqa: E402

from app.api.routes.orders import import_order_rows, parse_orders_csv  # noqa: E402
from app.config import REPO_ROOT  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.models.merchant import Merchant  # noqa: E402

DEMO_CSV = REPO_ROOT / "fixtures" / "orders" / "demo_orders.csv"


def seed() -> None:
    rows, errors = parse_orders_csv(DEMO_CSV.read_text("utf-8-sig"))
    with SessionLocal() as session:
        merchant = session.scalar(select(Merchant).where(Merchant.code == "DEMO"))
        if merchant is None:
            merchant = Merchant(
                code="DEMO",
                name="演示商户",
                api_key_hash=hashlib.sha256(b"demo-key").hexdigest(),
            )
            session.add(merchant)
            session.flush()
        result = import_order_rows(session, merchant.id, rows, errors)
        session.commit()
    print(
        f"演示数据导入完成：created={result.created}, "
        f"skipped={len(result.skipped)}, errors={len(result.errors)}"
    )


if __name__ == "__main__":
    seed()
