from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from apps.api.routes.events import event_to_dict
from core.risk.aggregate import portfolio_dv01
from infra.db.models import Event, Trade
from infra.db.session import get_db

router = APIRouter()


@router.get("/summary")
def dashboard_summary(db: Session = Depends(get_db)) -> dict[str, Any]:
    trades = db.query(Trade).all()
    trade_dicts = [{"symbol": t.symbol, "quantity": t.quantity, "price": t.price} for t in trades]
    risk = portfolio_dv01(trade_dicts) if trade_dicts else {"message": "No trades available"}
    events = db.query(Event).order_by(Event.id.desc()).limit(10).all()
    return {"trade_count": len(trades), "risk": risk, "latest_events": [event_to_dict(e) for e in events]}
