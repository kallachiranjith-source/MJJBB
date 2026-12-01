from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Candle, FeedEvent, SentimentObservation
from app.db.session import get_session
from app.marketdata import store
from app.marketdata.scanner import scan
from app.runtime import Runtime, get_runtime
from app.security.auth import audit, client_ip, current_user, require_admin
from app.timeframes import tf_ms

router = APIRouter(prefix="/api/market", tags=["market"], dependencies=[Depends(current_user)])


def rt() -> Runtime:
    return get_runtime()


@router.get("/config")
async def market_config(r: Runtime = Depends(rt)):
    return {
        "assets": r.cfg.assets,
        "timeframes": r.cfg.timeframes,
        "exchanges": [
            {
                "id": a.id,
                "quote": a.cfg.quote,
                "role": a.cfg.role,
                "websocket": a.cfg.websocket,
                "available": a.id not in r.registry.errors,
                "error": r.registry.errors.get(a.id),
                "symbols": [s for s in a.cfg.symbols(r.cfg.assets) if a.has_symbol(s)],
                "native_timeframes": [t for t in r.cfg.timeframes if a.supports_timeframe(t)],
            }
            for a in r.registry
        ],
    }


@router.get("/tickers")
async def tickers(r: Runtime = Depends(rt)):
    return {"quotes": r.state.snapshot(), "feeds": r.state.feed_status}


@router.get("/orderbook")
async def orderbook(exchange: str, symbol: str, r: Runtime = Depends(rt)):
    book = r.state.book(exchange, symbol)
    if book is None:
        raise HTTPException(404, "no order book yet for this market")
    return book


@router.get("/candles")
async def candles(
    exchange: str,
    symbol: str,
    timeframe: str,
    limit: int = Query(500, ge=1, le=5000),
    end: int | None = None,
    session: AsyncSession = Depends(get_session),
):
    try:
        tf_ms(timeframe)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    rows = await store.load_candles(session, exchange, symbol, timeframe, end=end, limit=limit)
    return {
        "exchange": exchange,
        "symbol": symbol,
        "timeframe": timeframe,
        "candles": [[c.ts, c.open, c.high, c.low, c.close, c.volume] for c in rows],
        "source": rows[-1].source if rows else None,
        "note": "closed candles only; the forming candle is not persisted",
    }


@router.get("/cross-exchange")
async def cross_exchange(r: Runtime = Depends(rt)):
    """Price differences between exchanges per asset (USD vs USDT quotes are flagged)."""
    by_asset: dict[str, list] = {}
    for q in r.state.snapshot():
        if q["last"] is None or not q["fresh"]:
            continue
        base, quote = q["symbol"].split("/")
        by_asset.setdefault(base, []).append({"exchange": q["exchange"], "quote": quote,
                                              "mid": ((q["bid"] or q["last"]) + (q["ask"] or q["last"])) / 2})
    out = []
    for base, legs in sorted(by_asset.items()):
        if len(legs) < 2:
            continue
        ref = sum(l["mid"] for l in legs) / len(legs)
        out.append({
            "asset": base,
            "legs": [{**l, "diff_bps": (l["mid"] - ref) / ref * 10_000} for l in legs],
            "max_spread_bps": (max(l["mid"] for l in legs) - min(l["mid"] for l in legs)) / ref * 10_000,
            "mixed_quotes": len({l["quote"] for l in legs}) > 1,
        })
    return {"assets": out, "note": "USDT and USD are different currencies; differences partly reflect the USDT/USD rate."}


@router.get("/data-status")
async def data_status(r: Runtime = Depends(rt), session: AsyncSession = Depends(get_session)):
    counts = (
        await session.execute(
            select(Candle.exchange, Candle.symbol, Candle.timeframe, func.count(), func.min(Candle.ts), func.max(Candle.ts))
            .group_by(Candle.exchange, Candle.symbol, Candle.timeframe)
        )
    ).all()
    stored = {(e, s, t): {"count": n, "first_ts": lo, "last_ts": hi} for e, s, t, n, lo, hi in counts}
    series = []
    for st in r.history.snapshot():
        series.append({**st, **stored.get((st["exchange"], st["symbol"], st["timeframe"]), {"count": 0})})
    return {"series": series}


@router.get("/events")
async def events(limit: int = Query(100, le=500), kind: str | None = None, session: AsyncSession = Depends(get_session)):
    q = select(FeedEvent).order_by(desc(FeedEvent.ts)).limit(limit)
    if kind:
        q = q.where(FeedEvent.kind == kind)
    rows = (await session.execute(q)).scalars()
    return [{"ts": e.ts, "exchange": e.exchange, "symbol": e.symbol, "kind": e.kind, "detail": e.detail} for e in rows]


@router.get("/sentiment")
async def sentiment(limit: int = Query(30, le=3650), session: AsyncSession = Depends(get_session)):
    rows = (
        await session.execute(
            select(SentimentObservation).order_by(desc(SentimentObservation.published_at)).limit(limit)
        )
    ).scalars()
    return [
        {"source": s.source, "metric": s.metric, "value": s.value, "label": s.label,
         "published_at": s.published_at, "ingested_at": s.ingested_at, "verified": s.verified}
        for s in rows
    ]


@router.get("/scanner")
async def scanner_results(r: Runtime = Depends(rt)):
    return r.scan_results


@router.post("/scanner/run")
async def scanner_run(exchange: str, r: Runtime = Depends(rt), user=Depends(require_admin),
                      session: AsyncSession = Depends(get_session)):
    if exchange not in r.registry.adapters:
        raise HTTPException(404, "unknown exchange")
    a = r.registry.get(exchange)
    if not a.markets_loaded:
        raise HTTPException(503, f"{exchange} is unavailable: {r.registry.errors.get(exchange)}")
    result = await scan(a, r.cfg.scanner)
    r.scan_results[exchange] = result
    await audit(session, "scanner_run", user.username, None, exchange=exchange, eligible=result.get("eligible"))
    return result
