"""Transaction-scoped advisory locks (PostgreSQL). They serialise 'read the book, decide, write' so two
concurrent requests cannot both approve trades that are only acceptable one at a time (v1 accepted 2 of 16
simultaneous trades whose combined DV01 was 3,230 against a 2,000 limit).

Lock ORDER must be consistent everywhere to avoid deadlock:  idempotency key -> book -> audit chain.
Locks release automatically at COMMIT/ROLLBACK. On SQLite (unit tests only) this is a no-op: SQLite is not a
supported production database for this service.
"""
from sqlalchemy import text
from sqlalchemy.orm import Session


def advisory_lock(db: Session, name: str) -> None:
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:n, 0))"), {"n": name})
