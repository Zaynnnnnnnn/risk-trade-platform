from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, Float, Integer, String, Text
from sqlalchemy.orm import declarative_base

Base = declarative_base()


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Trade(Base):
    __tablename__ = "trades"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    symbol = Column(String, nullable=False)
    quantity = Column(Float, nullable=False)     # signed face value: + buy / - sell
    price = Column(Float, nullable=False)
    book = Column(String, nullable=False, index=True)   # normalised (upper-case, trimmed)
    actor = Column(String, nullable=False, default="unknown")
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class Event(Base):
    """Append-only, hash-chained audit record. See infra/audit.py."""
    __tablename__ = "events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    event_type = Column(String, nullable=False)
    actor = Column(String, nullable=False, default="unknown")
    payload = Column(Text, nullable=False)        # canonical JSON string
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    prev_hash = Column(String(64), nullable=False)
    hash = Column(String(64), nullable=False)


class RiskRun(Base):
    __tablename__ = "risk_runs"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    book = Column(String, nullable=False)
    report = Column(Text, nullable=False)         # JSON string
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class IdempotencyRecord(Base):
    __tablename__ = "idempotency_records"

    key = Column(String, primary_key=True)
    request_hash = Column(String(64), nullable=False)   # a key may only ever be used with ONE request body
    status_code = Column(Integer, nullable=False)       # replay returns the original HTTP status
    response = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
