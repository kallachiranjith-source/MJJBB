# Architecture

## Data flow (Phase 1)

```
 Kraken WS ─┐                      ┌─> MarketState (in-memory, freshness-tracked) ─> /api/market/tickers, /orderbook
 Coinbase ──┼─> LiveCollector ─────┤
 Binance* ──┘   (WS → REST fallback)└─> orderbook_snapshots (every 10 s, fresh books only)
                                         feed_events (reconnect / stale / recovered / error / clock_skew)

 Exchanges ──> HistoryManager ──validate──> candles (closed bars only, idempotent upsert)
               (backfill → incremental → gap repair → resample)   └─> feed_events (gap, candle_rejected)

 alternative.me ──> fear_greed ──> sentiment_observations (published_at + ingested_at)

 Risk engine (pure) <── RiskState (DB: kill switch, halts, mode, limits)
```
`*` Binance through the public data mirror `data-api.binance.vision`, for data only.

## Principles enforced in code

1. **No fabricated data.** Invalid candles are rejected, not repaired. Gaps are reported, not
   filled. A resampled bar exists only if every source bar exists. Empty dashboard sections stay
   empty and say why.
2. **No look-ahead.** Every observation has the time it refers to and the time the system learned
   it. Forming candles are never stored.
3. **Stale data is never actionable.** `MarketState.is_fresh` uses local receive time because some
   venues (Kraken tickers) provide no exchange timestamp. The risk engine rejects quotes older than
   `max_data_age_ms`.
4. **The risk engine is independent.** `risk/engine.py` has no I/O, no randomness and no override
   argument. Models can only propose. The engine can veto anything. Hard ceilings cap configuration.
   Unknown correlations are treated as high.
5. **Safety state survives restarts.** The kill switch, halts, mode and limits live in the database.
   A daily or weekly halt lifts automatically at the period boundary. A drawdown halt or manual
   pause needs a human with 2FA.
6. **Exits are easier than entries.** Engaging the kill switch or pausing needs only a session.
   Anything that loosens protection needs a fresh TOTP code. SELL orders that reduce existing longs
   pass during halts. Stale data and unhealthy exchanges still block them.

## Timestamps
UTC epoch milliseconds everywhere. Weekly candle anchors differ by venue (Binance/Coinbase:
Monday, Kraken: Thursday). This is configured per exchange as `week_anchor` and verified by validation.

## Storage
PostgreSQL with TimescaleDB hypertables on `candles` and `orderbook_snapshots` when the extension
is present; SQLite for development and tests. The schema is created with `create_all`. Before
Phase 2 changes any existing table, add Alembic migrations.

## Why no Redis yet
Phase 1 runs one API process that hosts the collectors, so live state is in memory and rate
limiting is in-process. Redis comes in when collectors move to their own worker process (Phase 2),
for pub/sub of live state and shared rate limits.

## Known limitations
- Funding rates, open interest and liquidations are not collected. Derivatives endpoints were
  geo-blocked from the build server. Enable them per venue once eligibility is confirmed.
- Kraken's OHLC endpoint returns only the latest 720 bars, so deep history comes from Binance (USDT).
  Models trained on USDT data and executed on USD venues must account for the USDT/USD basis.
- Coinbase thin markets (e.g. BNB/USD 1m) have minutes without trades. These appear as gaps by design.
- The scanner's history depth is checked up to 400 daily bars (shown as "400+").
- Market capitalisation is not available: no permitted source is configured.
