import time
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError

from apps.api.auth import require_actor
from apps.api.routes.dashboard_api import router as dashboard_api_router
from apps.api.routes.dashboard_page import router as dashboard_page_router
from apps.api.routes.events import router as events_router
from apps.api.routes.limits_api import router as limits_api_router
from apps.api.routes.report_api import router as report_api_router
from apps.api.routes.risk import router as risk_router
from apps.api.routes.risk_runs_api import router as risk_runs_api_router
from apps.api.routes.status_api import router as status_api_router
from apps.api.routes.trades import router as trades_router
from infra.audit import install_append_only_guard
from infra.db.models import Base
from infra.db.session import engine


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    for _attempt in range(30):
        try:
            Base.metadata.create_all(bind=engine)   # TODO: replace with Alembic migrations
            install_append_only_guard(engine)
            break
        except OperationalError:
            time.sleep(1)
    else:
        raise RuntimeError("Database did not become ready in time.")
    yield


app = FastAPI(title="Risk & Trade Platform", version="0.2.0", lifespan=lifespan)

@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
    """422 without echoing the offending input: FastAPI's default includes it, and a NaN there cannot be
    encoded as JSON (the server crashed with a 500 while rejecting the bad request)."""
    errors = [{"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})


secured = [Depends(require_actor)]    # every data endpoint requires an API key (see apps/api/auth.py)

# UI shell (static HTML; its API calls are authenticated like any other client)
app.include_router(dashboard_page_router, tags=["dashboard"])

app.include_router(trades_router, prefix="/trades", tags=["trades"], dependencies=secured)
app.include_router(risk_router, prefix="/risk", tags=["risk"], dependencies=secured)
app.include_router(events_router, prefix="/events", tags=["events"], dependencies=secured)
app.include_router(dashboard_api_router, prefix="/api", tags=["dashboard"], dependencies=secured)
app.include_router(status_api_router, prefix="/api", tags=["dashboard"], dependencies=secured)
app.include_router(limits_api_router, prefix="/api", tags=["dashboard"], dependencies=secured)
app.include_router(report_api_router, prefix="/api", tags=["dashboard"], dependencies=secured)
app.include_router(risk_runs_api_router, tags=["risk-runs"], dependencies=secured)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
