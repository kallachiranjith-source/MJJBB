"""Persistence helpers. Inserts are idempotent: re-ingesting the same candle is a no-op."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Candle, FeedEvent, OrderBookSnapshot, SentimentObservation
from app.timeframes import now_ms


def _insert(session: AsyncSession, model):
    dialect = session.bind.dialect.name
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    return insert(model)


async def upsert_candles(
    session: AsyncSession, exchange: str, symbol: str, tf: str, rows: list[list], source: str = "native"
) -> int:
    if not rows:
        return 0
    ingested = now_ms()
    values = [
        dict(
            exchange=exchange, symbol=symbol, timeframe=tf, ts=int(r[0]),
            open=r[1], high=r[2], low=r[3], close=r[4], volume=r[5],
            source=source, ingested_at=ingested,
        )
        for r in rows
    ]
    total = 0
    for i in range(0, len(values), 1000):
        stmt = _insert(session, Candle).values(values[i : i + 1000]).on_conflict_do_nothing()
        res = await session.execute(stmt)
        total += res.rowcount or 0
    await session.commit()
    return total


async def last_candle_ts(session: AsyncSession, exchange: str, symbol: str, tf: str) -> int | None:
    return (
        await session.execute(
            select(func.max(Candle.ts)).where(
                Candle.exchange == exchange, Candle.symbol == symbol, Candle.timeframe == tf
            )
        )
    ).scalar()


async def load_candles(
    session: AsyncSession, exchange: str, symbol: str, tf: str,
    start: int | None = None, end: int | None = None, limit: int = 1000,
) -> list[Candle]:
    q = select(Candle).where(Candle.exchange == exchange, Candle.symbol == symbol, Candle.timeframe == tf)
    if start is not None:
        q = q.where(Candle.ts >= start)
    if end is not None:
        q = q.where(Candle.ts <= end)
    q = q.order_by(Candle.ts.desc()).limit(limit)
    rows = list((await session.execute(q)).scalars())
    rows.reverse()
    return rows


async def record_event(
    session: AsyncSession, exchange: str, kind: str, detail: str = "", symbol: str | None = None
) -> None:
    session.add(FeedEvent(ts=now_ms(), exchange=exchange, symbol=symbol, kind=kind, detail=detail[:2000]))
    await session.commit()


async def insert_book_snapshot(session: AsyncSession, **values) -> None:
    stmt = _insert(session, OrderBookSnapshot).values(**values).on_conflict_do_nothing()
    await session.execute(stmt)
    await session.commit()


async def insert_sentiment(session: AsyncSession, rows: list[dict]) -> int:
    if not rows:
        return 0
    stmt = _insert(session, SentimentObservation).values(rows).on_conflict_do_nothing()
    res = await session.execute(stmt)
    await session.commit()
    return res.rowcount or 0
