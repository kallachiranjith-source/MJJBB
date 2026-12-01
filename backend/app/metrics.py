from prometheus_client import Counter, Gauge

TICKS = Counter("ll_market_updates_total", "Market data updates received", ["exchange", "kind", "transport"])
RECONNECTS = Counter("ll_feed_reconnects_total", "Feed reconnect attempts", ["exchange"])
FEED_ERRORS = Counter("ll_feed_errors_total", "Feed errors", ["exchange", "kind"])
QUOTE_AGE = Gauge("ll_quote_age_seconds", "Age of latest quote", ["exchange", "symbol"])
CLOCK_OFFSET = Gauge("ll_exchange_clock_offset_ms", "Exchange clock minus local clock", ["exchange"])
CANDLES_STORED = Counter("ll_candles_stored_total", "New candles persisted", ["exchange", "timeframe"])
CANDLES_REJECTED = Counter("ll_candles_rejected_total", "Candles rejected by validation", ["exchange"])
KILL_SWITCH = Gauge("ll_kill_switch_engaged", "1 if the kill switch is engaged")
TRADING_HALTED = Gauge("ll_trading_halted", "1 if new positions are suspended")
