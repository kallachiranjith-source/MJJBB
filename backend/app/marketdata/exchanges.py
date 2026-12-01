"""Exchange integration layer built on CCXT (REST) and CCXT Pro (WebSocket).

Phase 1 uses public market-data endpoints only. No API keys are loaded here, and the
platform never requests or uses withdrawal permissions.
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field

import ccxt.pro as ccxtpro

from app.config import ExchangeConfig, get_settings

log = logging.getLogger(__name__)


@dataclass
class ClockSync:
    offset_ms: int = 0  # exchange_time - local_time
    rtt_ms: int = 0
    measured_at: int = 0


@dataclass
class ExchangeAdapter:
    cfg: ExchangeConfig
    client: ccxtpro.Exchange
    clock: ClockSync = field(default_factory=ClockSync)
    markets_loaded: bool = False

    @property
    def id(self) -> str:
        return self.cfg.id

    async def load_markets(self) -> dict:
        markets = await self.client.load_markets()
        self.markets_loaded = True
        return markets

    def supports_timeframe(self, tf: str) -> bool:
        return tf in (self.client.timeframes or {})

    def has_symbol(self, symbol: str) -> bool:
        return symbol in (self.client.markets or {})

    async def sync_clock(self) -> ClockSync | None:
        if not self.client.has.get("fetchTime"):
            return None
        t0 = time.time() * 1000
        server = await self.client.fetch_time()
        t1 = time.time() * 1000
        if server is None:
            return None
        self.clock = ClockSync(
            offset_ms=int(server - (t0 + t1) / 2), rtt_ms=int(t1 - t0), measured_at=int(t1)
        )
        return self.clock

    def exchange_now_ms(self) -> int:
        return int(time.time() * 1000) + self.clock.offset_ms

    async def close(self) -> None:
        try:
            await self.client.close()
        except Exception:  # pragma: no cover - best effort
            log.exception("error closing %s", self.id)


def build_client(cfg: ExchangeConfig) -> ccxtpro.Exchange:
    settings = get_settings()
    klass = getattr(ccxtpro, cfg.id)
    options: dict = {"enableRateLimit": True, "timeout": 20_000}
    if cfg.id in ("binance", "bybit"):
        # Spot only. Avoid touching derivatives endpoints during market loading.
        options["options"] = {"defaultType": "spot", "fetchMarkets": {"types": ["spot"]}}
    if settings.outbound_proxy:
        options["aiohttp_trust_env"] = True
        options["wss_proxy"] = settings.outbound_proxy
    client = klass(options)
    if cfg.public_api_override:
        client.urls["api"]["public"] = cfg.public_api_override
    return client


class ExchangeRegistry:
    def __init__(self, configs: list[ExchangeConfig]):
        self.adapters: dict[str, ExchangeAdapter] = {
            c.id: ExchangeAdapter(cfg=c, client=build_client(c)) for c in configs
        }
        self.errors: dict[str, str] = {}

    def get(self, exchange_id: str) -> ExchangeAdapter:
        return self.adapters[exchange_id]

    def __iter__(self):
        return iter(self.adapters.values())

    async def initialise(self) -> None:
        """Load markets; an exchange that fails stays registered but marked unavailable."""

        async def _init(a: ExchangeAdapter) -> None:
            try:
                await a.load_markets()
                await a.sync_clock()
                self.errors.pop(a.id, None)
            except Exception as exc:
                self.errors[a.id] = f"{type(exc).__name__}: {str(exc)[:200]}"
                log.warning("exchange %s unavailable: %s", a.id, self.errors[a.id])

        await asyncio.gather(*(_init(a) for a in self.adapters.values()))

    async def close(self) -> None:
        await asyncio.gather(*(a.close() for a in self.adapters.values()))
