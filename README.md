# Pre-trade risk gate

A small FastAPI and PostgreSQL service that checks each proposed bond trade against per-book limits and answers PASS, WARN or BLOCK. Every decision is written to an audit log that can be checked for tampering.

```bash
docker compose up --build            # API on :8000, dashboard at /, docs at /docs (dev mode, auth off)
pip install -e ".[dev]" && pytest    # 48 tests on SQLite; set TEST_DATABASE_URL to Postgres for all 51
```

## How a trade is decided

| Situation | Result |
|---|---|
| Unknown book, unsupported symbol, or any number that is not finite | BLOCK |
| Absolute market value of the trade is over the per-trade limit | BLOCK |
| Absolute projected book DV01 is over the limit | BLOCK, unless the trade reduces the book's exposure |
| Projected absolute DV01 is over 80% of the limit | WARN (allowed, flagged) |
| Anything else | PASS |

`quantity` is signed face value: positive is a buy, negative is a sell. Limits apply to absolute exposure. Book and symbol names are trimmed and upper-cased. Every decision, including blocked ones, goes into the audit log with the actor, the numbers used and a fingerprint of the limits in force.

## What it guarantees, and the test behind each one

- A trade that breaches a limit cannot pass. A Hypothesis test throws arbitrary floats at it, including NaN and infinity.
- Concurrent requests cannot add up to a breach. The check, the decision, the trade and the audit event happen in one transaction under Postgres advisory locks. The test sends 16 trades at once and exactly one is accepted.
- Retries are safe. An `Idempotency-Key` is tied to the request body. A replay returns the original status and body, and the same key with a different body is rejected with a 422.
- The audit log is hash-chained with SHA-256. `GET /events/verify` recomputes the chain and reports the first altered row. On Postgres a trigger also rejects UPDATE, DELETE and TRUNCATE on the events table.
- Requests carry an identity. `X-API-Key` maps to an actor that is recorded on every trade and event. If no keys are configured, every request gets a 401.

## API

`POST /trades/` (optional `Idempotency-Key`), `GET /trades/`, `GET /events/`, `GET /events/verify`, `POST /risk-runs?book=RATES` (stores a frozen snapshot), `GET /risk-runs`, `GET /risk-runs/{id}`, `GET /risk/summary`, `GET /api/limits`, `GET /health` (no key needed). Interactive docs are at `/docs`.

## Limitations

- DV01 uses one fixed modified duration per symbol (three UK gilts). There is no yield, coupon, convexity, curve or roll-down. "Notional" here means market value, which is face x price / 100.
- There is one configured book, `RATES`. Limits live in `core/controls/limits.py`, so changing them needs a deploy. A fingerprint of the limits is stored with each decision.
- Net DV01 only. There are no netting rules, per-trader limits, per-instrument limits or gross exposure limit.
- The hash chain shows tampering. It does not stop someone with database superuser rights from dropping the trigger and rewriting the whole chain. Running the app as a restricted role and exporting the head hash somewhere the app cannot write would cover that.
- Money is stored as floats, and the schema is created with `create_all`. There are no migrations yet.
- The concurrency control needs PostgreSQL. SQLite is for unit tests only.
- Requests that fail schema validation (422) are rejected before the audit log, so only evaluated trades are recorded.
- API keys are static secrets, not a full identity system.

## Bugs fixed from the first version

- A 1bn sell passed, because its notional was negative.
- An unknown or lower-case book name switched off every limit.
- A NaN quantity passed, was stored, and permanently disabled that book's DV01 check.
- Simultaneous requests could breach the limit. 2 of 16 were accepted.
- A replayed blocked trade came back as HTTP 200, and reusing an idempotency key with a different body silently returned the old answer.
- The "immutable" audit log was an ordinary table with no actor.
- Most routes leaked database sessions.
- The dashboard button and the README called `POST /risk-runs`, which returned 405.
- `pip install .` failed, so the Docker image could not build.
