from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse

from app.api import routes_auth, routes_market, routes_risk, routes_system
from app.config import get_markets_config, get_settings
from app.db.session import dispose, init_db, sessionmaker
from app.risk import service as risk_service
from app.runtime import Runtime, set_runtime
from app.security.ratelimit import limit_api

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("littlelearning")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    await init_db()
    async with sessionmaker()() as s:
        st = await risk_service.load(s)  # restores persisted kill switch / halts
        log.info("risk state restored: kill_switch=%s halted=%s mode=%s", st.kill_switch, st.halted, st.trading_mode)
    rt = Runtime(settings, get_markets_config())
    set_runtime(rt)
    if settings.run_collector:
        await rt.start()
    try:
        yield
    finally:
        if rt.started:
            await rt.stop()
        set_runtime(None)
        await dispose()


def create_app() -> FastAPI:
    settings = get_settings()
    docs = settings.environment != "production"
    app = FastAPI(
        title="Little Learning 2.0",
        version="0.1.0",
        lifespan=lifespan,
        dependencies=[Depends(limit_api)],
        docs_url="/api/docs" if docs else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if docs else None,
    )

    @app.middleware("http")
    async def security_headers(request, call_next):
        resp = await call_next(request)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.exception_handler(Exception)
    async def unhandled(request, exc):  # never leak internals / secrets in error bodies
        log.exception("unhandled error on %s", request.url.path)
        return JSONResponse({"detail": "internal error"}, status_code=500)

    for r in (routes_system.router, routes_auth.router, routes_market.router, routes_risk.router):
        app.include_router(r)
    return app


app = create_app()
