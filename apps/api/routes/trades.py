from __future__ import annotations

import hashlib
import json
from typing import Any, Optional

from fastapi import APIRouter, Depends, Header
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from apps.api.auth import require_actor
from apps.api.schemas import TradeRequest
from core.controls.limits import STATUS_BLOCK, LimitDecision, evaluate_limits, limits_version
from core.risk.book import current_book_dv01
from core.risk.dv01 import calculate_bond_dv01
from infra.audit import append_event, canonical_json
from infra.db.locks import advisory_lock
from infra.db.models import IdempotencyRecord, Trade
from infra.db.session import get_db

router = APIRouter()


def _replay(rec: IdempotencyRecord, request_hash: str) -> JSONResponse:
    if rec.request_hash != request_hash:
        return JSONResponse(
            status_code=422,
            content={"detail": {"error": "IDEMPOTENCY_KEY_REUSED",
                                "message": "this Idempotency-Key was already used with a different request"}},
        )
    return JSONResponse(status_code=rec.status_code, content=json.loads(rec.response),
                        headers={"Idempotent-Replay": "true"})


@router.post("/")
def create_trade(
    trade: TradeRequest,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key", max_length=128),
    db: Session = Depends(get_db),
    actor: str = Depends(require_actor),
) -> JSONResponse:
    """
    Evaluate and (if allowed) record a trade, atomically.

    Everything below happens in ONE transaction: the idempotency record, the decision audit event, the
    trade row and its audit event commit together or not at all. Locks are taken in a fixed order
    (idempotency key -> book -> audit chain) so concurrent requests cannot jointly breach a limit.
    """
    request_hash = hashlib.sha256(canonical_json(trade.model_dump()).encode()).hexdigest()

    try:
        if idempotency_key:
            advisory_lock(db, f"idem:{idempotency_key}")
            existing = db.get(IdempotencyRecord, idempotency_key)
            if existing:
                db.rollback()
                return _replay(existing, request_hash)

        advisory_lock(db, f"book:{trade.book}")

        # ---- decide (fail closed on every error path) ----
        risk = None
        book_dv01_now: Optional[float] = None
        try:
            risk = calculate_bond_dv01(trade.symbol, trade.quantity, trade.price)
            book_dv01_now = current_book_dv01(db, trade.book)
            decision = evaluate_limits(trade.book, risk.notional, risk.dv01, book_dv01_now)
        except ValueError as exc:
            reason = "RISK_SYMBOL_UNSUPPORTED" if "No duration" in str(exc) else "RISK_BOOK_STATE_INVALID"
            decision = LimitDecision(STATUS_BLOCK, [reason])

        after = (book_dv01_now + risk.dv01) if (risk is not None and book_dv01_now is not None) else None
        append_event(db, "TRADE_EVALUATED", {
            "trade": trade.model_dump(),
            "trade_notional": risk.notional if risk else None,
            "trade_dv01": risk.dv01 if risk else None,
            "book_dv01_before": book_dv01_now,
            "decision": {"status": decision.status, "reasons": decision.reasons},
            "limits_version": limits_version(),
            "idempotency_key": idempotency_key,
        }, actor)

        # ---- act ----
        body: dict[str, Any] = {"status": decision.status, "reasons": decision.reasons,
                                "book_dv01_before": book_dv01_now, "book_dv01_after": after}
        if decision.status == STATUS_BLOCK:
            status_code, content = 409, {"detail": body}
        else:
            db_trade = Trade(symbol=trade.symbol, quantity=trade.quantity, price=trade.price,
                             book=trade.book, actor=actor)
            db.add(db_trade)
            db.flush()                                   # assigns the id so the audit event can reference it
            append_event(db, "TRADE_CREATED", {"trade_id": db_trade.id, **trade.model_dump()}, actor)
            body["trade_id"] = db_trade.id
            status_code, content = 200, body

        if idempotency_key:
            db.add(IdempotencyRecord(key=idempotency_key, request_hash=request_hash,
                                     status_code=status_code, response=canonical_json(content)))
        db.commit()
        return JSONResponse(status_code=status_code, content=content)

    except IntegrityError:
        # Two requests raced on the same idempotency key (backstop for databases without advisory locks).
        db.rollback()
        if idempotency_key:
            existing = db.get(IdempotencyRecord, idempotency_key)
            if existing:
                return _replay(existing, request_hash)
        raise
    except Exception:
        db.rollback()
        raise


@router.get("/")
def list_trades(limit: int = 500, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    limit = max(1, min(limit, 5000))
    rows = db.query(Trade).order_by(Trade.created_at.desc()).limit(limit).all()
    return [{"id": t.id, "symbol": t.symbol, "quantity": t.quantity, "price": t.price,
             "book": t.book, "actor": t.actor} for t in rows]
