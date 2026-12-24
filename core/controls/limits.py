"""
Pre-trade limit checks.

Design rules (each one fixes a bypass found in review):
  1. FAIL CLOSED. Anything the checker cannot positively approve is BLOCKed: unknown book, unsupported
     symbol, non-finite numbers. v1 answered WARN and let the trade through for an unknown book name,
     so a typo or lowercase book name disabled every limit.
  2. DIRECTION-AWARE. Quantity is signed (+ buy, - sell). Limits apply to absolute exposure; v1 compared the
     signed value, so a 1bn SELL looked like negative notional and passed, and a hugely short book
     could then absorb unlimited longs.
  3. NEVER decide on NaN. NaN makes every comparison False, i.e. 'not over the limit'. Non-finite inputs
     BLOCK, and the same guard covers a NaN already sitting in the stored book.
  4. Risk-reducing trades are allowed even if the book is already over its limit (otherwise a breach could
     never be cured).
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from typing import List

STATUS_PASS, STATUS_WARN, STATUS_BLOCK = "PASS", "WARN", "BLOCK"


@dataclass(frozen=True)
class LimitDecision:
    status: str  # PASS | WARN | BLOCK
    reasons: List[str]


# Per-book limits. Keys are normalised book names (see normalise_book). Move to the DB/config service later.
BOOK_LIMITS = {
    "RATES": {
        "max_trade_notional": 2_000_000.0,   # £2m market value per trade (absolute)
        "max_book_dv01": 2_000.0,            # £2k per bp, absolute net book DV01
        "warn_ratio": 0.8,                   # WARN when projected |DV01| exceeds 80% of the limit
    }
}


def normalise_book(book: str) -> str:
    return book.strip().upper()


def limits_version() -> str:
    """Stable fingerprint of the limit configuration, stored on every audit decision so a decision can
    be tied to the exact limits that produced it."""
    canonical = json.dumps(BOOK_LIMITS, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]


def evaluate_limits(
    book: str,
    trade_notional: float,
    trade_dv01: float,
    current_book_dv01: float,
) -> LimitDecision:
    if not all(isinstance(x, (int, float)) and math.isfinite(x)
               for x in (trade_notional, trade_dv01, current_book_dv01)):
        return LimitDecision(STATUS_BLOCK, ["RISK_NON_FINITE_INPUT"])

    limits = BOOK_LIMITS.get(normalise_book(book))
    if limits is None:
        return LimitDecision(STATUS_BLOCK, ["RISK_BOOK_NOT_CONFIGURED"])

    reasons: List[str] = []
    status = STATUS_PASS

    if abs(trade_notional) > limits["max_trade_notional"]:
        reasons.append("LIM_TRADE_NOTIONAL_EXCEEDED")
        status = STATUS_BLOCK

    projected = current_book_dv01 + trade_dv01
    max_dv01 = limits["max_book_dv01"]
    if abs(projected) > max_dv01:
        if abs(projected) < abs(current_book_dv01):
            # Over the limit but moving the right way: let the book be cured.
            reasons.append("WARN_BOOK_OVER_LIMIT_RISK_REDUCING")
            status = STATUS_WARN if status == STATUS_PASS else status
        else:
            reasons.append("LIM_BOOK_DV01_EXCEEDED")
            status = STATUS_BLOCK
    elif abs(projected) > limits["warn_ratio"] * max_dv01:
        reasons.append("WARN_BOOK_DV01_NEAR_LIMIT")
        status = STATUS_WARN if status == STATUS_PASS else status

    return LimitDecision(status=status, reasons=reasons)
