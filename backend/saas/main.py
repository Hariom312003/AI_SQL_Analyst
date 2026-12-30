"""The multi-tenant platform API: `uvicorn backend.saas.main:app`."""
from __future__ import annotations

import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from loguru import logger
from sqlalchemy import text

from backend.logging_config import configure_logging
from backend.saas import tenancy
from backend.saas.api import auth, chat, datasets, insights, org
from backend.saas.config import get_settings
from backend.saas.db import engine, init_db
from backend.saas.security import cache

settings = get_settings()
configure_logging("INFO")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


class BodyLimit:
    """Rejects oversized requests while they arrive, before they fill the disk."""

    def __init__(self, app, limit: int):
        self.app, self.limit = app, limit

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        length = dict(scope["headers"]).get(b"content-length", b"0")
        if length.isdigit() and int(length) > self.limit:
            return await JSONResponse({"detail": "Request too large."}, 413)(scope, receive, send)
        seen = 0

        async def limited():
            nonlocal seen
            message = await receive()
            seen += len(message.get("body", b""))
            if seen > self.limit:
                return {"type": "http.disconnect"}
            return message

        await self.app(scope, limited, send)


app = FastAPI(title="Enterprise AI Analyst", version="1.0.0", lifespan=lifespan,
              docs_url=None if settings.environment == "production" else "/docs", redoc_url=None,
              openapi_url=None if settings.environment == "production" else "/openapi.json")
app.add_middleware(BodyLimit, limit=(settings.max_upload_mb + 1) * 1024 * 1024)
if settings.cors_origins:
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins.split(","), allow_credentials=True,
                       allow_methods=["GET", "POST", "PATCH", "DELETE"],
                       allow_headers=["authorization", "content-type"])


@app.middleware("http")
async def observe(request: Request, call_next):
    request_id = uuid.uuid4().hex[:12]
    start = time.perf_counter()
    try:
        response = await call_next(request)
    except tenancy.QueryError as exc:
        response = JSONResponse({"detail": f"The query could not be run: {exc}"}, 422)
    except Exception:  # noqa: BLE001
        logger.exception("Unhandled error request_id={}", request_id)
        response = JSONResponse({"detail": "Internal server error.", "request_id": request_id}, 500)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers.setdefault("Cache-Control", "no-store")
    logger.info("request_id={} {} {} -> {} in {:.0f}ms", request_id, request.method, request.url.path,
                response.status_code, (time.perf_counter() - start) * 1000)
    return response


@app.get("/api/v1/health")
def live():
    return {"status": "ok"}


def _ping_db() -> None:
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))


@app.get("/api/v1/ready")
def ready():
    checks = {}
    for name, probe in (("database", lambda: _ping_db()),
                        ("redis", lambda: cache().ping())):
        try:
            probe()
            checks[name] = "ok"
        except Exception:  # noqa: BLE001
            checks[name] = "unavailable"
    return JSONResponse(checks, 200 if checks["database"] == "ok" else 503)


for router in (auth.router, org.router, datasets.router, chat.router, insights.router):
    app.include_router(router, prefix="/api/v1")
