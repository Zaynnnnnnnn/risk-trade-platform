from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from core.risk.aggregate import portfolio_dv01
from infra.db.models import Trade
from infra.db.session import get_db

router = APIRouter()


@router.get("/summary")
def risk_summary(db: Session = Depends(get_db)) -> dict:
    trades = [{"symbol": t.symbol, "quantity": t.quantity, "price": t.price} for t in db.query(Trade).all()]
    if not trades:
        return {"message": "No trades available"}
    return portfolio_dv01(trades)
