from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from infra.audit import verify_chain
from infra.db.models import Event
from infra.db.session import get_db

router = APIRouter()


def event_to_dict(e: Event) -> dict[str, Any]:
    return {"id": e.id, "event_type": e.event_type, "actor": e.actor, "payload": json.loads(e.payload),
            "created_at": e.created_at.isoformat(), "hash": e.hash, "prev_hash": e.prev_hash}


@router.get("/")
def list_events(limit: int = 50, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """Most recent events (audit trail), newest first."""
    limit = max(1, min(limit, 1000))
    return [event_to_dict(e) for e in db.query(Event).order_by(Event.id.desc()).limit(limit).all()]


@router.get("/verify")
def verify(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Recompute the whole hash chain. ok=false means history was altered; first_bad_event_id says where."""
    return verify_chain(db)
