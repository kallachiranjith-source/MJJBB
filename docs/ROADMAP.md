# Roadmap

Each phase ends with tests, a verification run on real data, and an honest write-up of results,
including failures. Live trading is the last phase and is never unlocked automatically.

## Phase 1: Market data foundation ✅ (this release)
Real-time collection, historical storage, exchange connectivity, scanner, risk engine,
authentication, dashboard and deployment. See the README.

## Phase 2: Analysis & baseline prediction
- Feature store built from stored candles. Every feature is computed only from data available at
  time T. Leakage tests are required.
- Technical analysis brain: RSI, MACD, EMA/SMA, Bollinger, ATR, ADX, VWAP, Stoch RSI, MFI, OBV,
  support/resistance, candlestick patterns, breakout/fake-breakout labelling, volume profile.
  Per-regime feature-usefulness reports.
- Regime brain: volatility models, trend detection, clustering. Labels for bull, bear, sideways,
  high-vol, low-vol, crisis and abnormal-move.
- Baseline models: logistic regression, then LightGBM/XGBoost. Triple-barrier labels (target
  before stop), probability calibration (isotonic/Platt), uncertainty estimates.
- Model registry (MLflow) with versioning, approval status and rollback.
- Move collectors to a worker process and add Redis.

## Phase 3: Validation & strategies
- Event-driven backtester with fees, spread, slippage, latency, partial fills, minimum sizes,
  rejections and delistings.
- Chronological splits, purged/embargoed CV, walk-forward, and an untouched final holdout that is
  run once.
- Benchmarks: BTC buy-and-hold, cash, SMA crossover, simple momentum.
- Metrics with confidence intervals, plus cost and parameter sensitivity. Failed backtests are kept
  and shown.
- Strategy brain: trend, momentum, mean-reversion, breakout, pullback, range, volatility. Each
  strategy is enabled only while its out-of-sample edge holds.
- News/social NLP with source reliability, verified-vs-rumour classification and publish/ingest
  timestamps. Untrusted text is data only; it never reaches tools, secrets or controls.
- Order-book brain built on the snapshots collected since Phase 1.
- Optional: LSTM/TCN/Transformer, promoted only if they beat the baselines out of sample.

## Phase 4: Paper trading & decisions
- Master decision engine: BUY / SELL / HOLD / NO TRADE with calibrated confidence, net expected
  return after costs, stop, target, size, horizon, expiry, explanation and model version. Every
  decision goes through `risk/engine.py`.
- Paper wallet ($1,000 default, configurable) using live prices with simulated fees, slippage and
  partial fills. Fully separate from live accounts.
- Prediction/trade journal, outcome attribution, calibration tracking, drift detection,
  champion/challenger testing, scheduled retraining in an isolated environment.
- Telegram/email notifications. Daily, weekly and monthly reports from verified records.
- Dashboard Portfolio, AI Brain and Trades views go live, showing paper results only, clearly labelled.

## Phase 5: Assistant & research
- Conversational assistant that answers only from stored records (retrieval over the journal,
  decisions, market data). It cannot place orders or change settings.
- Reinforcement-learning research sandbox (PPO/SAC) using historical and paper data only.

## Phase 6: Live execution (gated)
Starts only when **all** of these hold:
- ≥ 30 days of forward paper trading **and** a strategy-specific minimum number of closed trades.
  The period is extended if the evidence is insufficient.
- Positive net expectancy after realistic costs, acceptable drawdown, stable out-of-sample
  performance, and statistical evidence (e.g. bootstrap CI of expectancy excludes zero).
- Exchange-failure and risk-control drills pass: disconnects, timeouts, stale data, kill switch,
  restart mid-order.
- Explicit human approval with 2FA. Starts with a small, separately approved capital allocation
  that never increases automatically.

Execution design: idempotent client order IDs; reconcile with the exchange on timeouts before
retrying; reconcile on startup; trade-only API keys with withdrawals disabled and an IP
restriction; plan for stops filling at worse prices or failing during exchange outages.
