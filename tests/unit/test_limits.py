import math

import pytest
from hypothesis import given, strategies as st

from core.controls.limits import BOOK_LIMITS, evaluate_limits, limits_version, normalise_book
from core.risk.dv01 import calculate_bond_dv01

MAX_N = BOOK_LIMITS["RATES"]["max_trade_notional"]
MAX_D = BOOK_LIMITS["RATES"]["max_book_dv01"]


def test_small_trade_passes():
    assert evaluate_limits("RATES", 1e6, 850.0, 0.0).status == "PASS"


@pytest.mark.parametrize("sign", [1, -1])
def test_oversized_trade_blocked_in_both_directions(sign):
    """v1: a SELL of 1bn had negative notional and PASSED."""
    d = evaluate_limits("RATES", sign * 5e9, sign * 1e5, 0.0)
    assert d.status == "BLOCK" and "LIM_TRADE_NOTIONAL_EXCEEDED" in d.reasons


def test_short_book_cannot_exceed_limit_either():
    d = evaluate_limits("RATES", -1e6, -850.0, -1_500.0)       # would reach -2,350
    assert d.status == "BLOCK" and "LIM_BOOK_DV01_EXCEEDED" in d.reasons


@pytest.mark.parametrize("book", ["rates", "RATES ", "", "FX", "Rates2"])
def test_unknown_book_blocks_unless_it_normalises_to_a_configured_one(book):
    d = evaluate_limits(book, 1e9, 1e6, 0.0)
    if normalise_book(book) in BOOK_LIMITS:
        assert d.status == "BLOCK"                              # configured => normal limits apply
    else:
        assert d.status == "BLOCK" and d.reasons == ["RISK_BOOK_NOT_CONFIGURED"]


def test_unknown_book_with_a_tiny_trade_still_blocks():
    assert evaluate_limits("FX", 1.0, 0.01, 0.0).status == "BLOCK"


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
@pytest.mark.parametrize("slot", [0, 1, 2])
def test_non_finite_inputs_block(bad, slot):
    """v1: NaN made every comparison False, so it PASSED (and poisoned the stored book)."""
    args = [1e6, 850.0, 0.0]
    args[slot] = bad
    assert evaluate_limits("RATES", *args).status == "BLOCK"


def test_warn_near_limit_and_pass_below():
    assert evaluate_limits("RATES", 1e6, 100.0, 1_550.0).status == "WARN"     # 1,650 > 80% of 2,000
    assert evaluate_limits("RATES", 1e6, 100.0, 1_000.0).status == "PASS"


def test_risk_reducing_trade_allowed_when_book_already_over_limit():
    d = evaluate_limits("RATES", -1e6, -500.0, 2_500.0)           # 2,500 -> 2,000.. still >limit? 2,000 not >
    assert d.status != "BLOCK"
    d = evaluate_limits("RATES", -1e6, -300.0, 2_500.0)           # 2,200: over limit but reducing
    assert d.status == "WARN" and "WARN_BOOK_OVER_LIMIT_RISK_REDUCING" in d.reasons
    assert evaluate_limits("RATES", 1e6, 300.0, 2_500.0).status == "BLOCK"    # increasing: blocked


@given(
    notional=st.floats(allow_nan=True, allow_infinity=True, width=64),
    dv01=st.floats(allow_nan=True, allow_infinity=True, width=64),
    book=st.floats(allow_nan=True, allow_infinity=True, width=64),
)
def test_never_passes_anything_that_breaches_a_limit(notional, dv01, book):
    """Property: for ANY float inputs, PASS/WARN implies finite inputs, within the notional limit, and
    either within the DV01 limit or reducing it."""
    d = evaluate_limits("RATES", notional, dv01, book)
    if d.status != "BLOCK":
        assert all(math.isfinite(x) for x in (notional, dv01, book))
        assert abs(notional) <= MAX_N
        assert abs(book + dv01) <= MAX_D or abs(book + dv01) < abs(book)


def test_dv01_is_signed_and_rejects_non_finite():
    assert calculate_bond_dv01("UKT10Y", -1_000_000, 100).dv01 == pytest.approx(-850.0)
    with pytest.raises(ValueError):
        calculate_bond_dv01("UKT10Y", float("nan"), 100)
    with pytest.raises(ValueError):
        calculate_bond_dv01("XYZ", 1, 100)


def test_limits_version_is_stable():
    assert limits_version() == limits_version() and len(limits_version()) == 16
