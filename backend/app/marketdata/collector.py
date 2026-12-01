"""Live market data collection: WebSocket where enabled, REST polling otherwise.

Resilience:
* Each (exchange, symbol, stream) runs in its own task with exponential-backoff reconnect.
* If a WebSocket stream fails repeatedly it falls back to REST polling.
* A heartbeat monitor marks feeds stale and records stale/recovered events.
* Clock offsets are re-measured periodically; large skew is reported.
* Trades are de-duplicated by trade id.
"""
from __future__ import annotations

import asyncio
import logging
import random

from app.config import MarketsConfig, Settings
from app.db.session import sessionmaker
from app.marketdata import store
from app.marketdata.exchanges import ExchangeAdapter, ExchangeRegistry
from app.marketdata.state import MarketState, compute_book_metrics
from app.metrics import CLOCK_OFFSET, FEED_ERRORS, QUOTE_AGE, RECONNECTS, TICKS
from app.timeframes import now_ms

log = logging.getLogger(__name__)

WS_FAILURES_BEFORE_FALLBACK = 5


class LiveCollector:
    def __init__(self, cfg: MarketsConfig, settings: Settings, registry: ExchangeRegistry, state: MarketState):
        self.cfg = cfg
        self.settings = settings
        self.registry = registry
        self.state = state
        self.stop = asyncio.Event()
        self.tasks: list[asyncio.Task] = []
        self._stale: set[tuple[str, str]] = set()

    async def _event(self, exchange: str, kind: str, detail: str = "", symbol: str | None = None) -> None:
        try:
            async with sessionmaker()() as s:
                await store.record_event(s, exchange, kind, detail, symbol)
        except Exception:  # never let event logging kill a feed
            log.exception("failed to record feed event")

    async def _sleep(self, seconds: float) -> bool:
        """Sleep unless stopping. Returns False if stop was requested."""
        try:
            await asyncio.wait_for(self.stop.wait(), timeout=seconds)
            return False
        except asyncio.TimeoutError:
            return True

    # ---------------- WebSocket streams ----------------
    async def _ws_loop(self, a: ExchangeAdapter, symbol: str) -> None:
        failures = 0
        while not self.stop.is_set():
            try:
                await asyncio.gather(self._ws_ticker(a, symbol), self._ws_book(a, symbol), self._ws_trades(a, symbol))
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                failures += 1
                RECONNECTS.labels(a.id).inc()
                FEED_ERRORS.labels(a.id, "websocket").inc()
                await self._event(a.id, "reconnect", f"websocket: {type(exc).__name__}: {str(exc)[:200]}", symbol)
                if failures >= WS_FAILURES_BEFORE_FALLBACK:
                    await self._event(a.id, "fallback_rest", f"{failures} websocket failures; polling REST", symbol)
                    await self._rest_loop(a, symbol)
                    return
                backoff = min(60.0, 2 ** failures) + random.random()
                if not await self._sleep(backoff):
                    return

    async def _ws_ticker(self, a: ExchangeAdapter, symbol: str) -> None:
        while not self.stop.is_set():
            t = await a.client.watch_ticker(symbol)
            self.state.update_ticker(a.id, symbol, t, "websocket")
            TICKS.labels(a.id, "ticker", "websocket").inc()

    async def _ws_book(self, a: ExchangeAdapter, symbol: str) -> None:
        while not self.stop.is_set():
            ob = await a.client.watch_order_book(symbol, 25 if a.id == "kraken" else None)
            m = compute_book_metrics(ob["bids"], ob["asks"])
            if m:
                self.state.update_book(a.id, symbol, m)
                TICKS.labels(a.id, "book", "websocket").inc()
            else:
                FEED_ERRORS.labels(a.id, "invalid_book").inc()

    async def _ws_trades(self, a: ExchangeAdapter, symbol: str) -> None:
        if not a.client.has.get("watchTrades"):
            return
        q = self.state.quote(a.id, symbol)
        while not self.stop.is_set():
            trades = await a.client.watch_trades(symbol)
            for t in trades:
                q.flow.add(t.get("id"), int(t["timestamp"] or now_ms()), t.get("side"), float(t["amount"] or 0))
            TICKS.labels(a.id, "trades", "websocket").inc()

    # ---------------- REST polling ----------------
    async def _rest_loop(self, a: ExchangeAdapter, symbol: str) -> None:
        failures = 0
        q = self.state.quote(a.id, symbol)
        trade_since: int | None = None
        while not self.stop.is_set():
            try:
                t, ob = await asyncio.gather(a.client.fetch_ticker(symbol), a.client.fetch_order_book(symbol, 100))
                self.state.update_ticker(a.id, symbol, t, "rest")
                m = compute_book_metrics(ob["bids"], ob["asks"])
                if m:
                    self.state.update_book(a.id, symbol, m)
                else:
                    FEED_ERRORS.labels(a.id, "invalid_book").inc()
                if a.client.has.get("fetchTrades"):
                    trades = await a.client.fetch_trades(symbol, since=trade_since, limit=200)
                    for tr in trades:
                        q.flow.add(tr.get("id"), int(tr["timestamp"] or 0), tr.get("side"), float(tr["amount"] or 0))
                    if trades:
                        trade_since = max(int(tr["timestamp"] or 0) for tr in trades)
                TICKS.labels(a.id, "ticker", "rest").inc()
                if failures:
                    await self._event(a.id, "recovered", f"REST recovered after {failures} failure(s)", symbol)
                failures = 0
                delay = a.cfg.poll_seconds
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                failures += 1
                FEED_ERRORS.labels(a.id, "rest").inc()
                if failures in (1, 5) or failures % 20 == 0:
                    await self._event(a.id, "error", f"REST: {type(exc).__name__}: {str(exc)[:200]}", symbol)
                delay = min(60.0, a.cfg.poll_seconds * 2 ** min(failures, 5)) + random.random()
            if not await self._sleep(delay):
                return

    # ---------------- monitors ----------------
    async def _heartbeat(self) -> None:
        while await self._sleep(2.0):
            now = now_ms()
            for (ex, sym), q in list(self.state.quotes.items()):
                age = self.state.age_ms(ex, sym, now)
                if age is None:
                    continue
                QUOTE_AGE.labels(ex, sym).set(age / 1000)
                key = (ex, sym)
                if age > self.state.stale_after_ms and key not in self._stale:
                    self._stale.add(key)
                    await self._event(ex, "stale", f"no update for {age / 1000:.1f}s", sym)
                elif age <= self.state.stale_after_ms and key in self._stale:
                    self._stale.discard(key)
                    await self._event(ex, "recovered", "feed fresh again", sym)
            for a in self.registry:
                self.state.feed_status[a.id] = {
                    "available": a.id not in self.registry.errors,
                    "error": self.registry.errors.get(a.id),
                    "clock_offset_ms": a.clock.offset_ms,
                    "clock_rtt_ms": a.clock.rtt_ms,
                    "clock_measured_at": a.clock.measured_at,
                    "websocket": a.cfg.websocket,
                    "role": a.cfg.role,
                    "stale_symbols": sorted(s for e, s in self._stale if e == a.id),
                }

    async def _clock_and_retry(self) -> None:
        """Re-sync clocks every 5 minutes; retry exchanges that failed to initialise."""
        while await self._sleep(300.0):
            for a in self.registry:
                try:
                    if not a.markets_loaded:
                        await a.load_markets()
                        self.registry.errors.pop(a.id, None)
                        self._spawn_symbol_tasks(a)
                    c = await a.sync_clock()
                    if c:
                        CLOCK_OFFSET.labels(a.id).set(c.offset_ms)
                        if abs(c.offset_ms) > self.settings.clock_skew_warn_ms:
                            await self._event(a.id, "clock_skew", f"offset {c.offset_ms} ms")
                except Exception as exc:
                    self.registry.errors[a.id] = f"{type(exc).__name__}: {str(exc)[:200]}"

    async def _book_snapshots(self) -> None:
        while await self._sleep(self.settings.orderbook_snapshot_seconds):
            now = now_ms()
            try:
                async with sessionmaker()() as s:
                    for (ex, sym), q in list(self.state.quotes.items()):
                        if not q.book or not self.state.is_fresh(ex, sym):
                            continue  # never persist stale snapshots as if current
                        buy, sell = q.flow.volumes(now)
                        b = q.book
                        await store.insert_book_snapshot(
                            s, exchange=ex, symbol=sym, ts=q.book_received_at, exchange_ts=q.exchange_ts,
                            bid=b.bid, ask=b.ask, spread_bps=b.spread_bps, bid_depth_1pct=b.bid_depth_1pct,
                            ask_depth_1pct=b.ask_depth_1pct, imbalance=b.imbalance,
                            buy_volume_60s=buy, sell_volume_60s=sell,
                        )
            except Exception:
                log.exception("order book snapshot persistence failed")

    # ---------------- lifecycle ----------------
    def _spawn_symbol_tasks(self, a: ExchangeAdapter) -> None:
        loop = self._ws_loop if a.cfg.websocket else self._rest_loop
        for sym in a.cfg.symbols(self.cfg.assets):
            if a.has_symbol(sym):
                self.tasks.append(asyncio.create_task(loop(a, sym), name=f"feed:{a.id}:{sym}"))
            else:
                log.info("%s does not list %s; skipping", a.id, sym)

    def start(self) -> None:
        for a in self.registry:
            if a.markets_loaded:
                self._spawn_symbol_tasks(a)
        for coro in (self._heartbeat(), self._clock_and_retry(), self._book_snapshots()):
            self.tasks.append(asyncio.create_task(coro))

    async def shutdown(self) -> None:
        self.stop.set()
        for t in self.tasks:
            t.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
