from __future__ import annotations

import logging
from collections.abc import AsyncIterator

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.config import get_settings
from app.db.models import Base

log = logging.getLogger(__name__)

_engine: AsyncEngine | None = None
_sessionmaker: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    global _engine, _sessionmaker
    if _engine is None:
        settings = get_settings()
        kwargs: dict = {"pool_pre_ping": True}
        if settings.is_sqlite:
            kwargs = {"connect_args": {"timeout": 30}}
        _engine = create_async_engine(settings.database_url, **kwargs)
        if settings.is_sqlite:

            @event.listens_for(_engine.sync_engine, "connect")
            def _sqlite_pragmas(dbapi_conn, _):  # pragma: no cover - trivial
                cur = dbapi_conn.cursor()
                cur.execute("PRAGMA journal_mode=WAL")
                cur.execute("PRAGMA synchronous=NORMAL")
                cur.close()

        _sessionmaker = async_sessionmaker(_engine, expire_on_commit=False)
    return _engine


def sessionmaker() -> async_sessionmaker[AsyncSession]:
    get_engine()
    assert _sessionmaker is not None
    return _sessionmaker


async def get_session() -> AsyncIterator[AsyncSession]:
    async with sessionmaker()() as session:
        yield session


async def init_db() -> None:
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        if engine.dialect.name == "postgresql":
            await _maybe_enable_timescale(conn)


async def _maybe_enable_timescale(conn) -> None:
    """Convert time-series tables to hypertables when TimescaleDB is installed."""
    has_ts = (
        await conn.execute(text("SELECT 1 FROM pg_available_extensions WHERE name='timescaledb'"))
    ).scalar()
    if not has_ts:
        log.info("TimescaleDB not available; using plain PostgreSQL tables")
        return
    await conn.execute(text("CREATE EXTENSION IF NOT EXISTS timescaledb"))
    week_ms = 7 * 86_400_000
    for table in ("candles", "orderbook_snapshots"):
        await conn.execute(
            text(
                f"SELECT create_hypertable('{table}', 'ts', chunk_time_interval => {week_ms}, "
                "if_not_exists => TRUE, migrate_data => TRUE)"
            )
        )
    log.info("TimescaleDB hypertables ready")


async def dispose() -> None:
    global _engine, _sessionmaker
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _sessionmaker = None
