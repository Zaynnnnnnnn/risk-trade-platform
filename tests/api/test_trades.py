import json

from tests.conftest import event_types, trade


def decision_of(r):
    body = r.json()
    return (body.get("detail") or body)["status"]


# ---- every case below PASSED (or was never audited) in v1 --------------------------------------------
def test_baseline_small_trade_passes_and_is_recorded(client):
    r = client.post("/trades/", json=trade())
    assert r.status_code == 200 and r.json()["status"] == "PASS" and r.json()["trade_id"]
    assert event_types(client) == ["TRADE_EVALUATED", "TRADE_CREATED"]


def test_huge_sell_is_blocked(client):
    r = client.post("/trades/", json=trade(quantity=-1_000_000_000))
    assert r.status_code == 409 and "LIM_TRADE_NOTIONAL_EXCEEDED" in r.json()["detail"]["reasons"]
    assert client.get("/trades/").json() == []


def test_book_dv01_limit_applies_to_shorts_too(client):
    assert client.post("/trades/", json=trade(quantity=-1_900_000)).status_code == 200      # -1,615
    r = client.post("/trades/", json=trade(quantity=-1_900_000))                           # would be -3,230
    assert r.status_code == 409 and "LIM_BOOK_DV01_EXCEEDED" in r.json()["detail"]["reasons"]


def test_going_short_does_not_unlock_unlimited_longs(client):
    client.post("/trades/", json=trade(quantity=-1_900_000))
    assert client.post("/trades/", json=trade(quantity=1_900_000)).status_code == 200       # nets to 0
    assert client.post("/trades/", json=trade(quantity=1_900_000)).status_code == 200       # +1,615
    assert client.post("/trades/", json=trade(quantity=1_900_000)).status_code == 409       # +3,230


def test_unknown_book_fails_closed_and_is_audited(client):
    r = client.post("/trades/", json=trade(book="FX"))
    assert r.status_code == 409 and r.json()["detail"]["reasons"] == ["RISK_BOOK_NOT_CONFIGURED"]
    assert client.get("/trades/").json() == []
    ev = client.get("/events/?limit=1").json()[0]
    assert ev["event_type"] == "TRADE_EVALUATED" and ev["payload"]["decision"]["status"] == "BLOCK"


def test_book_name_variants_normalise_to_the_real_book_and_hit_its_limits(client):
    for variant in ("rates", "RATES ", " Rates"):
        r = client.post("/trades/", json=trade(book=variant, quantity=100_000_000))
        assert r.status_code == 409 and "LIM_TRADE_NOTIONAL_EXCEEDED" in r.json()["detail"]["reasons"]


def test_unsupported_symbol_is_blocked_and_audited_not_a_bare_400(client):
    r = client.post("/trades/", json=trade(symbol="BUND10Y"))
    assert r.status_code == 409 and r.json()["detail"]["reasons"] == ["RISK_SYMBOL_UNSUPPORTED"]
    assert event_types(client) == ["TRADE_EVALUATED"]


def test_nan_and_infinity_rejected_before_they_reach_the_book(client):
    for bad in ("NaN", "Infinity", "-Infinity"):
        raw = '{"symbol":"UKT5Y","book":"RATES","quantity":%s,"price":100}' % bad
        r = client.post("/trades/", content=raw, headers={"content-type": "application/json"})
        assert r.status_code == 422
    assert client.get("/trades/").json() == []


def test_other_invalid_requests_rejected(client):
    for bad in (trade(quantity=0), trade(price=0), trade(price=-5), trade(symbol=" "),
                {**trade(), "surprise": 1}):
        assert client.post("/trades/", json=bad).status_code == 422


def test_warn_when_near_limit(client):
    r = client.post("/trades/", json=trade(quantity=1_900_000))                            # 1,615 > 80% of 2,000
    assert r.status_code == 200 and r.json()["status"] == "WARN"
    assert "WARN_BOOK_DV01_NEAR_LIMIT" in r.json()["reasons"]


def test_risk_reducing_trade_allowed_to_cure_a_breach(client):
    # Build an over-limit book directly (as legacy data could be), then reduce it.
    from infra.db.models import Trade
    from infra.db.session import SessionLocal
    with SessionLocal() as db:
        db.add(Trade(symbol="UKT10Y", quantity=3_000_000, price=100, book="RATES", actor="seed"))  # 2,550
        db.commit()
    assert client.post("/trades/", json=trade(quantity=1_000_000)).status_code == 409        # more risk
    r = client.post("/trades/", json=trade(quantity=-1_000_000))                             # 1,700: reducing
    assert r.status_code == 200


def test_audit_events_carry_trade_id_and_limits_version(client):
    tid = client.post("/trades/", json=trade()).json()["trade_id"]
    created = [e for e in client.get("/events/").json() if e["event_type"] == "TRADE_CREATED"][0]
    evaluated = [e for e in client.get("/events/").json() if e["event_type"] == "TRADE_EVALUATED"][0]
    assert created["payload"]["trade_id"] == tid
    assert len(evaluated["payload"]["limits_version"]) == 16


# ---- idempotency ------------------------------------------------------------------------------------
def test_replay_returns_identical_response_without_a_second_trade(client):
    h = {"Idempotency-Key": "k-1"}
    a = client.post("/trades/", json=trade(), headers=h)
    b = client.post("/trades/", json=trade(), headers=h)
    assert a.status_code == b.status_code == 200 and a.json() == b.json()
    assert b.headers["Idempotent-Replay"] == "true"
    assert len(client.get("/trades/").json()) == 1
    assert event_types(client) == ["TRADE_EVALUATED", "TRADE_CREATED"]            # replay is not re-audited


def test_replayed_block_is_still_409_not_200(client):
    """v1: the first call returned 409 but the replay returned 200 with status BLOCK."""
    h = {"Idempotency-Key": "k-block"}
    a = client.post("/trades/", json=trade(quantity=-1_000_000_000), headers=h)
    b = client.post("/trades/", json=trade(quantity=-1_000_000_000), headers=h)
    assert a.status_code == b.status_code == 409 and a.json() == b.json()


def test_same_key_with_different_body_is_rejected_not_silently_replayed(client):
    h = {"Idempotency-Key": "k-2"}
    assert client.post("/trades/", json=trade(quantity=1_000_000), headers=h).status_code == 200
    r = client.post("/trades/", json=trade(quantity=5_000), headers=h)
    assert r.status_code == 422 and r.json()["detail"]["error"] == "IDEMPOTENCY_KEY_REUSED"
    assert len(client.get("/trades/").json()) == 1


# ---- API contract the README and dashboard rely on --------------------------------------------------
def test_risk_run_snapshot_contract(client):
    client.post("/trades/", json=trade())
    r = client.post("/risk-runs?book=RATES")                                    # v1: 405 (route was /risk-runs/run)
    assert r.status_code == 200
    run_id = r.json()["run_id"]
    assert client.get(f"/risk-runs/{run_id}").json()["trade_count"] == 1
    assert client.get("/risk-runs/does-not-exist").status_code == 404           # v1: 200 {"error": ...}
    assert client.post("/risk-runs?book=NOPE").status_code == 422


def test_snapshot_is_frozen_after_later_trades(client):
    client.post("/trades/", json=trade())
    run_id = client.post("/risk-runs?book=RATES").json()["run_id"]
    client.post("/trades/", json=trade(quantity=500_000))
    assert client.get(f"/risk-runs/{run_id}").json()["trade_count"] == 1
