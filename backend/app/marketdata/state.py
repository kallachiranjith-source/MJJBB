"""In-memory live market state with explicit freshness tracking.

Every quote records the local receive time. Freshness is judged on receive time because
some exchanges (e.g. Kraken tickers) do not provide an exchange timestamp. Downstream
consumers MUST call `is_fresh` before acting on a quote.
"""
from __future__ import annotations

import time
from collections import deque
from dataclasses import asdict, dataclass, field


@dataclass
class BookMetrics:
    bid: float
    ask: float
    mid: float
    spread_bps: float
    bid_depth_1pct: float
    ask_depth_1pct: float
    imbalance: float
    bids: list[tuple[float, float]]
    asks: list[tuple[float, float]]


def compute_book_metrics(bids: list, asks: list, levels: int = 20) -> BookMetrics | None:
    """Derive liquidity metrics from raw order book levels. Returns None for invalid books."""
    bids = [(float(b[0]), float(b[1])) for b in bids[: max(levels, 200)] if b[1] and b[1] > 0]
    asks = [(float(a[0]), float(a[1])) for a in asks[: max(levels, 200)] if a[1] and a[1] > 0]
    if not bids or not asks:
        return None
    best_bid, best_ask = bids[0][0], asks[0][0]
    if best_bid <= 0 or best_ask <= 0 or best_bid >= best_ask:
        return None  # crossed / locked / corrupt book
    mid = (best_bid + best_ask) / 2
    lo, hi = mid * 0.99, mid * 1.01
    bid_depth = sum(p * q for p, q in bids if p >= lo)
    ask_depth = sum(p * q for p, q in asks if p <= hi)
    total = bid_depth + ask_depth
    return BookMetrics(
        bid=best_bid,
        ask=best_ask,
        mid=mid,
        spread_bps=(best_ask - best_bid) / mid * 10_000,
        bid_depth_1pct=bid_depth,
        ask_depth_1pct=ask_depth,
        imbalance=(bid_depth - ask_depth) / total if total else 0.0,
        bids=bids[:levels],
        asks=asks[:levels],
    )


@dataclass
class TradeFlow:
    """Rolling aggressor-side volume (base units) over a window, de-duplicated by trade id."""

    window_ms: int = 60_000
    trades: deque = field(default_factory=deque)  # (ts, side, amount)
    seen_ids: deque = field(default_factory=lambda: deque(maxlen=5000))
    _seen_set: set = field(default_factory=set)
    last_trade_ts: int = 0

    def add(self, trade_id: str | None, ts: int, side: str | None, amount: float) -> bool:
        if trade_id is not None:
            if trade_id in self._seen_set:
                return False
            if len(self.seen_ids) == self.seen_ids.maxlen:
                self._seen_set.discard(self.seen_ids[0])
            self.seen_ids.append(trade_id)
            self._seen_set.add(trade_id)
        elif ts <= self.last_trade_ts:
            return False  # without ids, only accept strictly newer trades
        if side not in ("buy", "sell"):
            return False
        self.trades.append((ts, side, amount))
        self.last_trade_ts = max(self.last_trade_ts, ts)
        return True

    def volumes(self, now_ms: int) -> tuple[float, float]:
        cutoff = now_ms - self.window_ms
        while self.trades and self.trades[0][0] < cutoff:
            self.trades.popleft()
        buy = sum(a for _, s, a in self.trades if s == "buy")
        sell = sum(a for _, s, a in self.trades if s == "sell")
        return buy, sell


@dataclass
class Quote:
    exchange: str
    symbol: str
    last: float | None = None
    bid: float | None = None
    ask: float | None = None
    change_24h_pct: float | None = None
    quote_volume_24h: float | None = None
    exchange_ts: int | None = None
    received_at: int = 0
    book: BookMetrics | None = None
    book_received_at: int = 0
    flow: TradeFlow = field(default_factory=TradeFlow)
    transport: str = "rest"  # rest | websocket


class MarketState:
    def __init__(self, stale_after_seconds: float = 15.0):
        self.stale_after_ms = int(stale_after_seconds * 1000)
        self.quotes: dict[tuple[str, str], Quote] = {}
        self.feed_status: dict[str, dict] = {}

    def quote(self, exchange: str, symbol: str) -> Quote:
        key = (exchange, symbol)
        if key not in self.quotes:
            self.quotes[key] = Quote(exchange=exchange, symbol=symbol)
        return self.quotes[key]

    def update_ticker(self, exchange: str, symbol: str, ticker: dict, transport: str) -> None:
        q = self.quote(exchange, symbol)
        last = ticker.get("last") or ticker.get("close")
        if last is None or last <= 0:
            return  # ignore empty / corrupt tickers
        q.last = float(last)
        q.bid = ticker.get("bid") or q.bid
        q.ask = ticker.get("ask") or q.ask
        q.change_24h_pct = ticker.get("percentage")
        q.quote_volume_24h = ticker.get("quoteVolume")
        q.exchange_ts = ticker.get("timestamp")
        q.received_at = int(time.time() * 1000)
        q.transport = transport

    def update_book(self, exchange: str, symbol: str, metrics: BookMetrics) -> None:
        q = self.quote(exchange, symbol)
        q.book = metrics
        q.book_received_at = int(time.time() * 1000)
        q.bid, q.ask = metrics.bid, metrics.ask

    def age_ms(self, exchange: str, symbol: str, now_ms: int | None = None) -> int | None:
        q = self.quotes.get((exchange, symbol))
        if not q or not q.received_at:
            return None
        now_ms = now_ms or int(time.time() * 1000)
        return now_ms - max(q.received_at, q.book_received_at)

    def is_fresh(self, exchange: str, symbol: str, max_age_ms: int | None = None) -> bool:
        age = self.age_ms(exchange, symbol)
        return age is not None and age <= (max_age_ms or self.stale_after_ms)

    def snapshot(self) -> list[dict]:
        now = int(time.time() * 1000)
        out = []
        for (ex, sym), q in sorted(self.quotes.items()):
            buy, sell = q.flow.volumes(now)
            age = self.age_ms(ex, sym, now)
            out.append(
                {
                    "exchange": ex,
                    "symbol": sym,
                    "last": q.last,
                    "bid": q.bid,
                    "ask": q.ask,
                    "spread_bps": q.book.spread_bps if q.book else None,
                    "change_24h_pct": q.change_24h_pct,
                    "quote_volume_24h": q.quote_volume_24h,
                    "imbalance": q.book.imbalance if q.book else None,
                    "bid_depth_1pct": q.book.bid_depth_1pct if q.book else None,
                    "ask_depth_1pct": q.book.ask_depth_1pct if q.book else None,
                    "buy_volume_60s": buy,
                    "sell_volume_60s": sell,
                    "exchange_ts": q.exchange_ts,
                    "received_at": q.received_at,
                    "age_ms": age,
                    "fresh": age is not None and age <= self.stale_after_ms,
                    "transport": q.transport,
                }
            )
        return out

    def book(self, exchange: str, symbol: str) -> dict | None:
        q = self.quotes.get((exchange, symbol))
        if not q or not q.book:
            return None
        d = asdict(q.book)
        d["received_at"] = q.book_received_at
        d["fresh"] = self.is_fresh(exchange, symbol)
        return d
