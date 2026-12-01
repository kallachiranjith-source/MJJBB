"""Historical OHLCV backfill, incremental updates, gap repair and resampling."""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime

from app.config import MarketsConfig
from app.db.session import sessionmaker
from app.marketdata import store
from app.marketdata.exchanges import ExchangeAdapter, ExchangeRegistry
from app.marketdata.quality import best_resample_source, find_gaps, resample, validate_candles
from app.metrics import CANDLES_STORED, CANDLES_REJECTED
from app.timeframes import align, now_ms, tf_ms

log = logging.getLogger(__name__)

PAGE_LIMIT = 1000


def _iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, UTC).strftime("%Y-%m-%d %H:%M UTC")


@dataclass
class SeriesStatus:
    exchange: str
    symbol: str
    timeframe: str
    source: str  # native | resampled:<src>
    last_ts: int | None = None
    last_update: int | None = None
    backfilled: bool = False
    gaps_reported: int = 0
    last_error: str | None = None


class HistoryManager:
    def __init__(self, cfg: MarketsConfig, registry: ExchangeRegistry):
        self.cfg = cfg
        self.registry = registry
        self.status: dict[tuple[str, str, str], SeriesStatus] = {}
        self._reported_gaps: set[tuple] = set()

    # ---------- planning ----------
    def plan(self, adapter: ExchangeAdapter) -> list[tuple[str, str, str]]:
        """Return (symbol, timeframe, source) tuples. Native timeframes come first so that
        resampled series can be built from fresh source data."""
        native = [tf for tf in self.cfg.timeframes if adapter.supports_timeframe(tf)]
        out = []
        for sym in adapter.cfg.symbols(self.cfg.assets):
            if not adapter.has_symbol(sym):
                continue
            for tf in native:
                out.append((sym, tf, "native"))
            for tf in self.cfg.timeframes:
                if tf in native:
                    continue
                src = best_resample_source(tf, native)
                if src:
                    out.append((sym, tf, f"resampled:{src}"))
        return out

    def target_start(self, adapter: ExchangeAdapter, tf: str) -> int:
        now = adapter.exchange_now_ms()
        if adapter.id in self.cfg.backfill_exchanges:
            days = self.cfg.backfill_days.get(tf, 30)
            return align(now - days * 86_400_000, tf, adapter.cfg.week_anchor)
        return align(now - self.cfg.recent_bars_other_exchanges * tf_ms(tf), tf, adapter.cfg.week_anchor)

    # ---------- fetching ----------
    async def _fetch_range(self, adapter: ExchangeAdapter, symbol: str, tf: str, since: int) -> int:
        """Page forward from `since` until caught up. Returns number of new rows stored."""
        step = tf_ms(tf)
        stored = 0
        while True:
            ex_now = adapter.exchange_now_ms()
            if since + step > ex_now:
                break
            batch = await adapter.client.fetch_ohlcv(symbol, tf, since=since, limit=PAGE_LIMIT)
            if not batch:
                break
            res = validate_candles(batch, tf, ex_now, adapter.cfg.week_anchor)
            if res.rejected:
                CANDLES_REJECTED.labels(adapter.id).inc(len(res.rejected))
                async with sessionmaker()() as s:
                    await store.record_event(
                        s, adapter.id, "candle_rejected",
                        f"{tf}: {len(res.rejected)} rejected, e.g. {res.rejected[0][1]}", symbol,
                    )
            async with sessionmaker()() as s:
                n = await store.upsert_candles(s, adapter.id, symbol, tf, res.valid)
            stored += n
            CANDLES_STORED.labels(adapter.id, tf).inc(n)
            newest = max(int(r[0]) for r in batch)
            if newest < since:
                break  # exchange ignored `since` and returned older data; stop
            next_since = newest + step
            if next_since <= since or len(batch) < 2:
                break
            since = next_since
            if res.forming_dropped and not res.valid:
                break
        return stored

    async def _update_native(self, adapter: ExchangeAdapter, symbol: str, tf: str, st: SeriesStatus) -> None:
        step = tf_ms(tf)
        target = self.target_start(adapter, tf)
        async with sessionmaker()() as s:
            last = await store.last_candle_ts(s, adapter.id, symbol, tf)
        if last is None:
            await self._fetch_range(adapter, symbol, tf, target)
        elif adapter.exchange_now_ms() >= last + 2 * step:
            await self._fetch_range(adapter, symbol, tf, last + step)
        if not st.backfilled:
            await self._repair_gaps(adapter, symbol, tf, target)
            st.backfilled = True

    async def _repair_gaps(self, adapter: ExchangeAdapter, symbol: str, tf: str, start: int) -> None:
        async with sessionmaker()() as s:
            rows = await store.load_candles(s, adapter.id, symbol, tf, start=start, limit=1_000_000)
        gaps = find_gaps([r.ts for r in rows], tf)
        for g_start, g_end in gaps[:50]:
            await self._fetch_range_bounded(adapter, symbol, tf, g_start, g_end)
        async with sessionmaker()() as s:
            rows = await store.load_candles(s, adapter.id, symbol, tf, start=start, limit=1_000_000)
            remaining = find_gaps([r.ts for r in rows], tf)
            for g in remaining:
                key = (adapter.id, symbol, tf, g)
                if key in self._reported_gaps:
                    continue
                self._reported_gaps.add(key)
                missing = (g[1] - g[0]) // tf_ms(tf) + 1
                await store.record_event(
                    s, adapter.id, "gap", f"{tf}: {missing} bar(s) missing, {_iso(g[0])} to {_iso(g[1])}", symbol
                )
            self.status[(adapter.id, symbol, tf)].gaps_reported = len(remaining)

    async def _fetch_range_bounded(self, adapter, symbol, tf, start, end) -> None:
        batch = await adapter.client.fetch_ohlcv(symbol, tf, since=start, limit=min(PAGE_LIMIT, (end - start) // tf_ms(tf) + 1))
        res = validate_candles([r for r in batch if start <= r[0] <= end], tf, adapter.exchange_now_ms(), adapter.cfg.week_anchor)
        async with sessionmaker()() as s:
            await store.upsert_candles(s, adapter.id, symbol, tf, res.valid)

    async def _update_resampled(self, adapter: ExchangeAdapter, symbol: str, tf: str, src: str) -> None:
        step = tf_ms(tf)
        async with sessionmaker()() as s:
            last = await store.last_candle_ts(s, adapter.id, symbol, tf)
            start = (last + step) if last is not None else self.target_start(adapter, tf)
            src_rows = await store.load_candles(s, adapter.id, symbol, src, start=align(start, tf, adapter.cfg.week_anchor), limit=2_000_000)
            rows = resample(
                [[r.ts, r.open, r.high, r.low, r.close, r.volume] for r in src_rows],
                src, tf, adapter.exchange_now_ms(), adapter.cfg.week_anchor,
            )
            n = await store.upsert_candles(s, adapter.id, symbol, tf, rows, source="resampled")
            CANDLES_STORED.labels(adapter.id, tf).inc(n)

    async def update_series(self, adapter: ExchangeAdapter, symbol: str, tf: str, source: str) -> None:
        key = (adapter.id, symbol, tf)
        st = self.status.setdefault(key, SeriesStatus(adapter.id, symbol, tf, source))
        try:
            if source == "native":
                await self._update_native(adapter, symbol, tf, st)
            else:
                await self._update_resampled(adapter, symbol, tf, source.split(":", 1)[1])
            async with sessionmaker()() as s:
                st.last_ts = await store.last_candle_ts(s, adapter.id, symbol, tf)
            st.last_update = now_ms()
            st.last_error = None
        except Exception as exc:
            st.last_error = f"{type(exc).__name__}: {str(exc)[:200]}"
            log.warning("history %s %s %s failed: %s", adapter.id, symbol, tf, st.last_error)

    async def run_exchange(self, adapter: ExchangeAdapter, stop: asyncio.Event, interval: float = 20.0) -> None:
        while not stop.is_set():
            if adapter.markets_loaded:
                for symbol, tf, source in self.plan(adapter):
                    if stop.is_set():
                        return
                    await self.update_series(adapter, symbol, tf, source)
            try:
                await asyncio.wait_for(stop.wait(), timeout=interval)
            except asyncio.TimeoutError:
                pass

    def snapshot(self) -> list[dict]:
        now = now_ms()
        out = []
        for st in sorted(self.status.values(), key=lambda s: (s.exchange, s.symbol, tf_ms(s.timeframe))):
            lag = None
            if st.last_ts is not None:
                # bars behind: how many fully-closed bars exist after the last stored one
                lag = max(0, (now - st.last_ts) // tf_ms(st.timeframe) - 1)
            out.append({**st.__dict__, "bars_behind": lag})
        return out
