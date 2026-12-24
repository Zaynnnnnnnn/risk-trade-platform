"""
Tamper-evident audit log: every event stores the hash of the previous event, so editing, deleting or
re-ordering history breaks every later hash, and verify_chain() reports the first broken row.
(v1 called the log 'immutable' but it was an ordinary table.) On PostgreSQL a trigger additionally
rejects UPDATE/DELETE/TRUNCATE; see install_append_only_guard().

Honest limit: a database superuser can still drop the trigger and rewrite the whole chain. Real
immutability needs the application to connect as a role that cannot do that, plus periodic export of the
latest hash to somewhere the application cannot write.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from infra.db.locks import advisory_lock
from infra.db.models import Event, utcnow

GENESIS_HASH = "0" * 64


def canonical_json(obj: Any) -> str:
    # allow_nan=False: NaN/Infinity can never enter the audit trail
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False, default=str)


def _ts(dt: datetime) -> str:
    """Timestamp string that is identical before and after a database round trip."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")


def compute_hash(prev_hash: str, event_type: str, actor: str, created_at: datetime, payload_json: str) -> str:
    material = "\x1f".join([prev_hash, event_type, actor, _ts(created_at), payload_json])
    return hashlib.sha256(material.encode()).hexdigest()


def append_event(db: Session, event_type: str, payload: Dict[str, Any], actor: str) -> Event:
    """Append inside the caller's transaction. Takes the global chain lock so chain order is total."""
    advisory_lock(db, "audit-chain")
    last = db.query(Event).order_by(Event.id.desc()).first()
    prev = last.hash if last else GENESIS_HASH
    created = utcnow()
    payload_json = canonical_json(payload)
    ev = Event(event_type=event_type, actor=actor, payload=payload_json, created_at=created,
               prev_hash=prev, hash=compute_hash(prev, event_type, actor, created, payload_json))
    db.add(ev)
    db.flush()
    return ev


def verify_chain(db: Session) -> Dict[str, Any]:
    prev = GENESIS_HASH
    n = 0
    for ev in db.query(Event).order_by(Event.id.asc()).yield_per(500):
        expected = compute_hash(prev, ev.event_type, ev.actor, ev.created_at, ev.payload)
        if ev.prev_hash != prev or ev.hash != expected:
            return {"ok": False, "checked": n, "first_bad_event_id": ev.id, "head": None}
        prev = ev.hash
        n += 1
    return {"ok": True, "checked": n, "first_bad_event_id": None, "head": prev}


def install_append_only_guard(engine: Engine) -> None:
    """PostgreSQL only: reject UPDATE, DELETE and TRUNCATE on the events table."""
    if engine.dialect.name != "postgresql":
        return
    with engine.begin() as conn:
        conn.execute(text("""
            CREATE OR REPLACE FUNCTION events_append_only() RETURNS trigger AS $$
            BEGIN
                RAISE EXCEPTION 'events is append-only (% not allowed)', TG_OP;
            END; $$ LANGUAGE plpgsql;
        """))
        conn.execute(text("DROP TRIGGER IF EXISTS events_no_update_delete ON events"))
        conn.execute(text("""CREATE TRIGGER events_no_update_delete BEFORE UPDATE OR DELETE ON events
                             FOR EACH ROW EXECUTE FUNCTION events_append_only()"""))
        conn.execute(text("DROP TRIGGER IF EXISTS events_no_truncate ON events"))
        conn.execute(text("""CREATE TRIGGER events_no_truncate BEFORE TRUNCATE ON events
                             FOR EACH STATEMENT EXECUTE FUNCTION events_append_only()"""))
