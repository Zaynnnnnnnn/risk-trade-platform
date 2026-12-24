import pytest
from sqlalchemy import text

from infra.db.session import engine
from tests.conftest import IS_POSTGRES, needs_postgres, trade


def _tamper(sql: str, **params):
    with engine.begin() as conn:
        if IS_POSTGRES:
            conn.execute(text("ALTER TABLE events DISABLE TRIGGER USER"))   # superuser-only: simulates an attacker with DB rights
        conn.execute(text(sql), params)
        if IS_POSTGRES:
            conn.execute(text("ALTER TABLE events ENABLE TRIGGER USER"))


def _seed(client, n=4):
    for i in range(n):
        client.post("/trades/", json=trade(quantity=100_000 + i))


def test_chain_verifies_when_untouched(client):
    _seed(client)
    v = client.get("/events/verify").json()
    assert v["ok"] and v["checked"] == 8 and len(v["head"]) == 64


def test_editing_a_past_event_is_detected(client):
    _seed(client)
    target = client.get("/events/?limit=100").json()[-3]["id"]               # a middle event
    _tamper("UPDATE events SET payload = :p WHERE id = :i", p='{"decision":{"status":"PASS"}}', i=target)
    v = client.get("/events/verify").json()
    assert v["ok"] is False and v["first_bad_event_id"] == target


def test_deleting_an_event_is_detected(client):
    _seed(client)
    target = client.get("/events/?limit=100").json()[-4]["id"]
    _tamper("DELETE FROM events WHERE id = :i", i=target)
    assert client.get("/events/verify").json()["ok"] is False


def test_events_cannot_hold_nan(client):
    from infra.audit import canonical_json
    with pytest.raises(ValueError):
        canonical_json({"x": float("nan")})


@needs_postgres
def test_postgres_trigger_blocks_update_delete_truncate(client):
    _seed(client, 1)
    for sql in ("UPDATE events SET payload = '{}'", "DELETE FROM events", "TRUNCATE events"):
        with pytest.raises(Exception, match="append-only"):
            with engine.begin() as conn:
                conn.execute(text(sql))
    assert client.get("/events/verify").json()["ok"]


# ---- authentication fails closed --------------------------------------------------------------------
@pytest.fixture()
def secured(monkeypatch, client):
    monkeypatch.delenv("RISK_AUTH_DISABLED", raising=False)
    monkeypatch.setenv("RISK_API_KEYS", "key-alice:alice,key-bob:bob")
    return client


def test_no_key_or_wrong_key_is_401(secured):
    assert secured.post("/trades/", json=trade()).status_code == 401
    assert secured.post("/trades/", json=trade(), headers={"X-API-Key": "nope"}).status_code == 401
    assert secured.get("/events/").status_code == 401
    assert secured.get("/health").status_code == 200                           # liveness stays open


def test_actor_is_recorded_on_trade_and_audit_events(secured):
    assert secured.post("/trades/", json=trade(), headers={"X-API-Key": "key-alice"}).status_code == 200
    events = secured.get("/events/", headers={"X-API-Key": "key-bob"}).json()
    assert {e["actor"] for e in events} == {"alice"}
    assert secured.get("/trades/", headers={"X-API-Key": "key-bob"}).json()[0]["actor"] == "alice"


def test_unconfigured_service_rejects_everything_instead_of_opening_up(monkeypatch, client):
    monkeypatch.delenv("RISK_AUTH_DISABLED", raising=False)
    monkeypatch.delenv("RISK_API_KEYS", raising=False)
    assert client.get("/trades/").status_code == 401
