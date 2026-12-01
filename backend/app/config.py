"""Application settings.

Secrets come ONLY from environment variables (or a secrets manager that injects
them as env vars). They are never read from files in the repository and never
returned by any API.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="LL_", env_file=".env", extra="ignore")

    environment: str = Field("development", description="development | research | paper | production")
    database_url: str = "sqlite+aiosqlite:///./littlelearning.db"
    markets_config: Path = BACKEND_DIR / "config" / "markets.yaml"

    # --- secrets (env only) ---
    # Fernet key(s), comma-separated, newest first. Used to encrypt exchange credentials
    # and TOTP secrets at rest. Generate with: python -m app.cli gen-master-key
    master_keys: SecretStr = SecretStr("")
    jwt_secret: SecretStr = SecretStr("")

    # --- sessions / auth ---
    session_minutes: int = 60
    step_up_window_seconds: int = 120
    login_max_attempts: int = 5
    login_lockout_minutes: int = 15
    cookie_secure: bool = True
    ip_allowlist: str = ""  # comma-separated; empty = disabled

    # --- runtime ---
    run_collector: bool = True
    # Only for sandboxes that require an outbound proxy. Leave empty on real servers.
    outbound_proxy: str = ""
    stale_after_seconds: float = 15.0
    orderbook_snapshot_seconds: float = 10.0
    sentiment_poll_seconds: float = 3600.0
    clock_skew_warn_ms: int = 2000

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def allowlist(self) -> list[str]:
        return [ip.strip() for ip in self.ip_allowlist.split(",") if ip.strip()]


@dataclass
class ExchangeConfig:
    id: str
    enabled: bool
    quote: str
    role: str
    websocket: bool = False
    poll_seconds: float = 3.0
    public_api_override: str | None = None
    week_anchor: str = "monday"  # weekday on which this exchange opens 1w candles

    def symbols(self, assets: list[str]) -> list[str]:
        return [f"{a}/{self.quote}" for a in assets]


@dataclass
class ScannerConfig:
    quotes: list[str]
    min_quote_volume_24h: float
    max_spread_bps: float
    min_history_days: int
    max_annualised_volatility: float
    min_annualised_volatility: float
    max_candidates: int
    exclude_bases: list[str]
    exclude_patterns: list[str]


@dataclass
class MarketsConfig:
    assets: list[str]
    exchanges: dict[str, ExchangeConfig]
    timeframes: list[str]
    backfill_days: dict[str, int]
    backfill_exchanges: list[str]
    recent_bars_other_exchanges: int
    scanner: ScannerConfig
    extra: dict = field(default_factory=dict)

    @property
    def enabled_exchanges(self) -> list[ExchangeConfig]:
        return [e for e in self.exchanges.values() if e.enabled]


def load_markets_config(path: Path) -> MarketsConfig:
    raw = yaml.safe_load(path.read_text())
    exchanges = {
        ex_id: ExchangeConfig(id=ex_id, **cfg) for ex_id, cfg in (raw.get("exchanges") or {}).items()
    }
    return MarketsConfig(
        assets=[a.upper() for a in raw["assets"]],
        exchanges=exchanges,
        timeframes=raw["timeframes"],
        backfill_days=raw["backfill_days"],
        backfill_exchanges=raw.get("backfill_exchanges", []),
        recent_bars_other_exchanges=int(raw.get("recent_bars_other_exchanges", 500)),
        scanner=ScannerConfig(**raw["scanner"]),
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()


@lru_cache
def get_markets_config() -> MarketsConfig:
    return load_markets_config(get_settings().markets_config)
