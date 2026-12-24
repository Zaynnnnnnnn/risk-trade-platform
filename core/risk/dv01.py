import math
from dataclasses import dataclass


@dataclass
class BondRiskResult:
    symbol: str
    notional: float   # signed market value: face * price / 100 (negative = short). NOT face value.
    dv01: float       # signed, in currency per basis point


# Simple duration assumptions (hardcoded for now - later we externalise)
DURATION_MAP = {
    "UKT10Y": 8.5,
    "UKT5Y": 4.7,
    "UKT30Y": 18.0,
}


def calculate_bond_dv01(symbol: str, quantity: float, price: float) -> BondRiskResult:
    """
    Approx DV01 = market value x modified duration x 0.0001, using a fixed duration per symbol
    (no yield, coupon or maturity roll-down: an approximation, not a pricing model).
    quantity is signed face value (+ buy / - sell); price is quoted per 100.
    """
    if symbol not in DURATION_MAP:
        raise ValueError(f"No duration configured for {symbol}")
    if not (math.isfinite(quantity) and math.isfinite(price)):
        raise ValueError("quantity and price must be finite numbers")

    notional = quantity * price / 100.0
    dv01 = notional * DURATION_MAP[symbol] * 0.0001
    return BondRiskResult(symbol=symbol, notional=notional, dv01=dv01)
