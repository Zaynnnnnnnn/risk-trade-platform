from __future__ import annotations

import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy.orm import Session

from core.risk.aggregate import portfolio_dv01
from infra.db.models import Trade
from infra.db.session import get_db

router = APIRouter()


@router.get("/report")
def report(db: Session = Depends(get_db)) -> Response:
    trades = db.query(Trade).all()
    trade_dicts = [{"symbol": t.symbol, "quantity": t.quantity, "price": t.price} for t in trades]
    risk = {"message": "No trades available"} if not trade_dicts else portfolio_dv01(trade_dicts)
    now = datetime.now(timezone.utc)
    body = json.dumps({"generated_at": now.isoformat(), "trade_count": len(trades), "risk": risk}, indent=2)
    return Response(content=body, media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="risk_report_{now:%Y%m%d_%H%M%S}.json"'})
