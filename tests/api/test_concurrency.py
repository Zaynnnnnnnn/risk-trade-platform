"""Run against real PostgreSQL:  TEST_DATABASE_URL=postgresql+psycopg2://... pytest tests/api/test_concurrency.py
These call the route function directly from many threads, each with its own DB session, so they exercise the
real transaction and advisory-lock behaviour without HTTP in the way."""
import json
import threading
from collections import Counter

from apps.api.routes.trades import create_trade
from apps.api.schemas import TradeRequest
from infra.audit import verify_chain
from infra.db.models import Trade
from infra.db.session import SessionLocal
from tests.conftest import needs_postgres


def _submit(results, i, key=None, qty=1_900_000):
    req = TradeRequest(symbol="UKT10Y", quantity=qty, price=100, book="RATES")
    with SessionLocal() as db:
        r = create_trade(req, key, db, "thread-%d" % i)
        results.append((r.status_code, r.body))


def _run_threads(n, target):
    results, barrier = [], threading.Barrier(n)

    def go(i):
        barrier.wait()
        target(results, i)

    ts = [threading.Thread(target=go, args=(i,)) for i in range(n)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    return results


@needs_postgres
def test_simultaneous_trades_cannot_jointly_breach_the_book_limit(client):
    """v1: 2 of 16 accepted (book DV01 3,230 vs limit 2,000). Each trade is 1,615 DV01, so exactly 1 fits."""
    results = _run_threads(16, _submit)
    assert Counter(code for code, _ in results) == {200: 1, 409: 15}
    with SessionLocal() as db:
        assert db.query(Trade).count() == 1
        assert verify_chain(db)["ok"]


@needs_postgres
def test_same_idempotency_key_sent_concurrently_creates_one_trade(client):
    results = _run_threads(8, lambda res, i: _submit(res, i, key="same-key", qty=100_000))
    assert {code for code, _ in results} == {200}
    assert len({json.dumps(json.loads(body), sort_keys=True) for _, body in results}) == 1   # same content
    with SessionLocal() as db:
        assert db.query(Trade).count() == 1
        assert verify_chain(db)["ok"]
