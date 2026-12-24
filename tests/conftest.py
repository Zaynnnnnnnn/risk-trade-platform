import os
import tempfile

# Must be set BEFORE the app is imported. Point TEST_DATABASE_URL at PostgreSQL to also run the
# concurrency and append-only-trigger tests; by default tests use a throwaway SQLite file.
TEST_DB = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{tempfile.mkdtemp()}/test.db"
os.environ["DATABASE_URL"] = TEST_DB
os.environ["RISK_AUTH_DISABLED"] = "1"

import pytest
from fastapi.testclient import TestClient

from apps.api.main import app
from infra.audit import install_append_only_guard
from infra.db.models import Base
from infra.db.session import engine

IS_POSTGRES = engine.dialect.name == "postgresql"
needs_postgres = pytest.mark.skipif(not IS_POSTGRES, reason="set TEST_DATABASE_URL to a PostgreSQL URL")


@pytest.fixture()
def client():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    install_append_only_guard(engine)
    with TestClient(app) as c:
        yield c


def trade(symbol="UKT10Y", quantity=1_000_000, price=100, book="RATES"):
    return {"symbol": symbol, "quantity": quantity, "price": price, "book": book}


def event_types(client):
    return [e["event_type"] for e in reversed(client.get("/events/?limit=100").json())]
