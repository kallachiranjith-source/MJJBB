"""Database schema.

Timestamps are UTC epoch milliseconds (BigInteger) to avoid timezone ambiguity and to
make look-ahead checks trivial: every observation carries both the time it refers to
(`ts` / `published_at`) and the time the system learned about it (`ingested_at`).
"""
from __future__ import annotations

from sqlalchemy import JSON, BigInteger, Boolean, Float, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Candle(Base):
    """Closed OHLCV candles only. Forming candles are never persisted."""

    __tablename__ = "candles"
    exchange: Mapped[str] = mapped_column(String(32), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    timeframe: Mapped[str] = mapped_column(String(8), primary_key=True)
    ts: Mapped[int] = mapped_column(BigInteger, primary_key=True)  # candle open time
    open: Mapped[float] = mapped_column(Float)
    high: Mapped[float] = mapped_column(Float)
    low: Mapped[float] = mapped_column(Float)
    close: Mapped[float] = mapped_column(Float)
    volume: Mapped[float] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(16), default="native")  # native | resampled
    ingested_at: Mapped[int] = mapped_column(BigInteger)


class OrderBookSnapshot(Base):
    """Down-sampled microstructure snapshots for later research (order flow, liquidity)."""

    __tablename__ = "orderbook_snapshots"
    exchange: Mapped[str] = mapped_column(String(32), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    ts: Mapped[int] = mapped_column(BigInteger, primary_key=True)  # receive time
    exchange_ts: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    bid: Mapped[float] = mapped_column(Float)
    ask: Mapped[float] = mapped_column(Float)
    spread_bps: Mapped[float] = mapped_column(Float)
    bid_depth_1pct: Mapped[float] = mapped_column(Float)  # quote-currency notional within 1% of mid
    ask_depth_1pct: Mapped[float] = mapped_column(Float)
    imbalance: Mapped[float] = mapped_column(Float)  # (bid-ask)/(bid+ask) depth, in [-1, 1]
    buy_volume_60s: Mapped[float | None] = mapped_column(Float, nullable=True)
    sell_volume_60s: Mapped[float | None] = mapped_column(Float, nullable=True)


class FeedEvent(Base):
    """Data-feed health and data-quality events: reconnects, staleness, gaps, rejected candles."""

    __tablename__ = "feed_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[int] = mapped_column(BigInteger, index=True)
    exchange: Mapped[str] = mapped_column(String(32))
    symbol: Mapped[str | None] = mapped_column(String(32), nullable=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)
    detail: Mapped[str] = mapped_column(Text, default="")


class SentimentObservation(Base):
    __tablename__ = "sentiment_observations"
    source: Mapped[str] = mapped_column(String(64), primary_key=True)
    metric: Mapped[str] = mapped_column(String(64), primary_key=True)
    published_at: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ingested_at: Mapped[int] = mapped_column(BigInteger)
    value: Mapped[float] = mapped_column(Float)
    label: Mapped[str | None] = mapped_column(String(64), nullable=True)
    verified: Mapped[bool] = mapped_column(Boolean, default=False)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    totp_secret_enc: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(String(16), default="viewer")  # admin | viewer
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[int] = mapped_column(BigInteger, default=0)
    last_totp_step: Mapped[int] = mapped_column(BigInteger, default=0)  # replay protection
    created_at: Mapped[int] = mapped_column(BigInteger)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[int] = mapped_column(BigInteger, index=True)
    username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    action: Mapped[str] = mapped_column(String(64), index=True)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)


class ExchangeCredential(Base):
    """Encrypted exchange API credentials. Plaintext never leaves the backend process."""

    __tablename__ = "exchange_credentials"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    exchange: Mapped[str] = mapped_column(String(32))
    label: Mapped[str] = mapped_column(String(64))
    purpose: Mapped[str] = mapped_column(String(16))  # read | trade
    api_key_enc: Mapped[str] = mapped_column(Text)
    secret_enc: Mapped[str] = mapped_column(Text)
    passphrase_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    key_hint: Mapped[str] = mapped_column(String(16))  # last 4 chars of api key, for display
    created_at: Mapped[int] = mapped_column(BigInteger)
    rotated_at: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class RiskState(Base):
    """Persisted so a restart can never silently lift a halt or the kill switch."""

    __tablename__ = "risk_state"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    kill_switch: Mapped[bool] = mapped_column(Boolean, default=False)
    halted: Mapped[bool] = mapped_column(Boolean, default=False)
    halt_kind: Mapped[str | None] = mapped_column(String(32), nullable=True)
    halt_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    halted_at: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    halt_until: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # None = manual reset
    trading_mode: Mapped[str] = mapped_column(String(16), default="off")  # off | paper | live
    limits: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[int] = mapped_column(BigInteger, default=0)
