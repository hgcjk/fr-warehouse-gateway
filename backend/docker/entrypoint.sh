#!/bin/sh
# Container entrypoint: migrate, optionally seed an empty demo database, serve.
set -e

# Run from the application root regardless of the caller's working directory.
cd "$(dirname "$0")/../.."

alembic upgrade head

if [ "${SEED_ON_START:-false}" = "true" ]; then
    if python - <<'PY'
from sqlalchemy import func, select

from app.db.session import SessionLocal
from app.models.order import Order

with SessionLocal() as session:
    count = session.scalar(select(func.count()).select_from(Order)) or 0
raise SystemExit(0 if count == 0 else 1)
PY
    then
        python scripts/reset_demo.py --with-shipments
    fi
fi

exec uvicorn app.main:app \
    --host 0.0.0.0 \
    --port 8000 \
    --proxy-headers \
    --forwarded-allow-ips='*'
