import math

from sqlalchemy.orm import Session

from core.risk.dv01 import calculate_bond_dv01
from infra.db.models import Trade


def current_book_dv01(db: Session, book: str) -> float:
    """Signed net DV01 of a book. Raises ValueError if any stored trade is invalid (e.g. legacy NaN rows);
    the caller must treat that as a BLOCK, not as zero."""
    total = 0.0
    for t in db.query(Trade).filter(Trade.book == book).all():
        total += calculate_bond_dv01(symbol=t.symbol, quantity=t.quantity, price=t.price).dv01
    if not math.isfinite(total):
        raise ValueError("book DV01 is not finite")
    return total
