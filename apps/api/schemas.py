from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TradeRequest(BaseModel):
    """quantity is SIGNED face value: positive = buy, negative = sell. NaN/Infinity are rejected."""
    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(min_length=1, max_length=32)
    quantity: float = Field(allow_inf_nan=False, ge=-1e12, le=1e12)
    price: float = Field(allow_inf_nan=False, gt=0, le=1e6)
    book: str = Field(min_length=1, max_length=64)

    @field_validator("symbol", "book")
    @classmethod
    def _normalise(cls, v: str) -> str:
        v = v.strip().upper()
        if not v:
            raise ValueError("must not be blank")
        return v

    @field_validator("quantity")
    @classmethod
    def _nonzero(cls, v: float) -> float:
        if v == 0:
            raise ValueError("quantity must be non-zero")
        return v
