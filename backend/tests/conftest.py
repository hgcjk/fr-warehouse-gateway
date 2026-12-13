"""Shared fixtures.

Tests marked ``pg`` run against PostgreSQL (TEST_DATABASE_URL, from
deploy/docker-compose.yml). When it is unreachable they are skipped with a clear
reason locally; CI starts a postgres service so they always run there.
"""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from alembic import command
from app.api.auth_deps import get_principal
from app.config import settings
from app.core.security import Principal, Role
from app.main import app

BACKEND_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _default_principal(request: pytest.FixtureRequest) -> Iterator[None]:
    """Authenticate API tests as an operator; ``real_auth`` tests keep the real deps."""
    if request.node.get_closest_marker("real_auth") is not None:
        yield
        return
    app.dependency_overrides[get_principal] = lambda: Principal(
        "test-operator", Role.OPERATOR, None
    )
    try:
        yield
    finally:
        app.dependency_overrides.pop(get_principal, None)


@pytest.fixture(scope="session")
def pg_engine() -> Iterator[Engine]:
    url = settings.test_database_url
    engine = create_engine(url, pool_pre_ping=True)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except OperationalError as exc:
        if os.environ.get("CI"):
            raise
        pytest.skip(f"PostgreSQL not reachable at TEST_DATABASE_URL ({exc.__class__.__name__})")

    # Build the schema with the real migrations, so they are tested too.
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.attributes["database_url"] = url
    command.upgrade(cfg, "head")
    yield engine
    engine.dispose()


@pytest.fixture
def pg_session(pg_engine: Engine) -> Iterator[Session]:
    """A session whose work is rolled back after each test (savepoints allowed)."""
    with pg_engine.connect() as conn:
        trans = conn.begin()
        with Session(bind=conn, join_transaction_mode="create_savepoint") as session:
            yield session
        trans.rollback()
