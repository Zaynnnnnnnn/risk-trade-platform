from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from apps.api.auth import require_actor
from core.controls.limits import BOOK_LIMITS, normalise_book
from core.risk.aggregate import portfolio_dv01
from infra.audit import append_event
from infra.db.locks import advisory_lock
from infra.db.models import RiskRun, Trade, utcnow
from infra.db.session import get_db

router = APIRouter()


@router.post("/risk-runs")
def run_risk(book: str = "RATES", db: Session = Depends(get_db), actor: str = Depends(require_actor)) -> dict:
    """Store a frozen snapshot of a book's risk (the stored report never changes after creation)."""
    book = normalise_book(book)
    if book not in BOOK_LIMITS:
        raise HTTPException(status_code=422, detail=f"unknown book: {book}")

    advisory_lock(db, f"book:{book}")      # snapshot sees a consistent book, same lock order as trades
    trades = db.query(Trade).filter(Trade.book == book).all()
    trade_dicts = [{"symbol": t.symbol, "quantity": t.quantity, "price": t.price} for t in trades]
    risk: Any = {"message": "No trades available"} if not trade_dicts else portfolio_dv01(trade_dicts)

    generated_at = utcnow().isoformat()
    payload = {"generated_at": generated_at, "book": book, "trade_count": len(trades), "risk": risk}
    run = RiskRun(book=book, report=json.dumps(payload, allow_nan=False))
    db.add(run)
    db.flush()
    append_event(db, "RISK_RUN_CREATED", {"run_id": run.id, "book": book, "trade_count": len(trades)}, actor)
    db.commit()
    return {"run_id": run.id, "book": book, "generated_at": generated_at}


@router.get("/risk-runs")
def list_runs(book: str = "RATES", limit: int = 5, db: Session = Depends(get_db)) -> list[dict]:
    limit = max(1, min(limit, 100))
    runs = (db.query(RiskRun).filter(RiskRun.book == normalise_book(book))
            .order_by(RiskRun.created_at.desc()).limit(limit).all())
    return [{"run_id": r.id, "book": r.book, "created_at": r.created_at.isoformat()} for r in runs]


@router.get("/risk-runs/{run_id}")
def get_run(run_id: str, db: Session = Depends(get_db)) -> dict:
    run = db.get(RiskRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    return json.loads(run.report)
