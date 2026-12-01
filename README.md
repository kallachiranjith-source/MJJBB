# Little Learning 2.0

A cryptocurrency market-intelligence and trading platform, built in phases. Each phase must be
working and verified on real market data before the next one starts.

> **Current state: Phase 1 (market data foundation).** The system collects, validates and stores
> real exchange data, shows it on a secured dashboard, and has an independent risk engine with a
> persisted kill switch. **It does not generate trading signals or place orders yet**, and it
> never shows simulated results. See [docs/ROADMAP.md](docs/ROADMAP.md).

Nothing in this repository guarantees profit. Crypto trading can lose money, including all of it.

## What works today

| Area | Status |
|---|---|
| Live prices, order books, trade flow | Kraken over WebSocket; Coinbase and Binance (public data mirror) over REST; automatic reconnects with fallback from WebSocket to REST |
| Freshness | Every quote carries a local receive time. Feeds are flagged stale after 15 s, and the risk engine rejects quotes older than 5 s |
| Historical OHLCV | 1m, 5m, 15m, 30m, 1h, 4h, 1d, 1w. Only closed candles are stored. Inserts are idempotent. Invalid bars are rejected and logged. Gaps are reported, never filled |
| Resampling | Timeframes an exchange lacks (e.g. Coinbase 30m/4h/1w) are built only from complete sets of smaller bars |
| Clock sync | Exchange clock offset is measured every 5 minutes; skew is reported |
| Market scanner | Filters on volume, spread, history length (excludes new listings), a volatility band (excludes unstable and pegged assets) and data completeness. Manipulation heuristics are shown as flags |
| Sentiment input | Fear & Greed index with publication **and** ingestion timestamps (no look-ahead) |
| Risk engine | Pure and deterministic. Risk-based sizing, caps on allocation, exposure, correlation, liquidity and order size. Daily, weekly and drawdown circuit breakers. Loss-streak cooldown. Long-only spot; leverage, shorting and futures are locked off |
| Security | Argon2id passwords + mandatory TOTP (Google Authenticator) with replay protection; httpOnly SameSite=strict session cookie; account lockout; rate limits; step-up 2FA for any action that loosens protection; Fernet-encrypted credentials with key rotation; audit log; optional IP allowlist |
| Ops | Docker Compose (TimescaleDB, Caddy auto-HTTPS, daily backups, log rotation, health checks, auto-restart), Prometheus metrics, optional Grafana |

Exchange eligibility, checked from the build server on 2026-12-01:
`api.binance.com` returned **HTTP 451** and Bybit returned **403** (regional blocks). Binance is
used for public market data only, through `data-api.binance.vision`. **Run
`python -m app.cli check-exchanges` from your own server**, because eligibility depends on where it runs.

## Quick start (development)

```bash
cd backend
python3.13 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
export LL_MASTER_KEYS=$(python -m app.cli gen-master-key)
export LL_JWT_SECRET=$(python -m app.cli gen-jwt-secret)
export LL_COOKIE_SECURE=false            # dev over plain http only
python -m app.cli create-user admin      # prints a TOTP secret / QR for your authenticator
python -m app.cli check-exchanges
uvicorn app.main:app --port 8000         # starts collectors + backfill
pytest                                   # 54 tests
```

```bash
cd frontend
npm ci
npm run dev                              # http://localhost:3000 (proxies /api to :8000)
```

Keep the `LL_MASTER_KEYS` value. Without it, stored TOTP secrets and API keys cannot be decrypted.

## Production (Linux VPS / Oracle Cloud / AWS / GCP / Azure)

```bash
sudo systemctl enable --now docker
cp .env.example .env && chmod 600 .env   # fill in DOMAIN and secrets
docker compose up -d --build
docker compose exec backend python -m app.cli create-user admin
docker compose --profile monitoring up -d   # optional Prometheus + Grafana (127.0.0.1:3001)
```

- Point your domain's DNS at the server; Caddy obtains TLS certificates automatically.
- Open only ports 80 and 443. Use SSH keys and a firewall.
- Backups are written to the `backups` volume daily. **Copy them off the server.**
- 2 vCPU / 4 GB RAM is enough for Phase 1. Do not use Google Colab for continuous operation.

## Layout

```
backend/app/
  marketdata/   exchanges (CCXT/CCXT Pro), live collector, history/backfill, quality, scanner, state
  sentiment/    fear & greed ingestion
  risk/         engine.py (pure, deterministic) + service.py (persisted state)
  security/     auth (Argon2 + TOTP + JWT), crypto (Fernet), rate limiting
  api/          FastAPI routes
  db/           SQLAlchemy models + session (PostgreSQL/TimescaleDB or SQLite for dev)
backend/config/markets.yaml   assets, exchanges, timeframes, backfill depth, scanner rules
frontend/       Next.js 16 + Tailwind 4 + Lightweight Charts dashboard
deploy/         Caddyfile, Prometheus config, backup script
docs/           ARCHITECTURE.md, ROADMAP.md, SECURITY.md
```
