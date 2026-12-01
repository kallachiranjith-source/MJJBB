"""Process-wide runtime: exchange registry, live state, history manager and background tasks."""
from __future__ import annotations

import asyncio
import logging

from app.config import MarketsConfig, Settings
from app.marketdata.collector import LiveCollector
from app.marketdata.exchanges import ExchangeRegistry
from app.marketdata.history import HistoryManager
from app.marketdata.state import MarketState
from app.sentiment import fear_greed

log = logging.getLogger(__name__)


class Runtime:
    def __init__(self, settings: Settings, cfg: MarketsConfig):
        self.settings = settings
        self.cfg = cfg
        self.state = MarketState(settings.stale_after_seconds)
        self.registry = ExchangeRegistry(cfg.enabled_exchanges)
        self.history = HistoryManager(cfg, self.registry)
        self.collector = LiveCollector(cfg, settings, self.registry, self.state)
        self.scan_results: dict[str, dict] = {}
        self.started = False
        self._tasks: list[asyncio.Task] = []

    async def start(self) -> None:
        await self.registry.initialise()
        self.collector.start()
        stop = self.collector.stop
        for a in self.registry:
            self._tasks.append(asyncio.create_task(self.history.run_exchange(a, stop), name=f"history:{a.id}"))
        self._tasks.append(
            asyncio.create_task(fear_greed.run(stop, self.settings.sentiment_poll_seconds), name="fear_greed")
        )
        self.started = True
        log.info("runtime started: exchanges=%s errors=%s", list(self.registry.adapters), self.registry.errors)

    async def stop(self) -> None:
        await self.collector.shutdown()
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        await self.registry.close()


_runtime: Runtime | None = None


def get_runtime() -> Runtime:
    if _runtime is None:
        raise RuntimeError("runtime not initialised")
    return _runtime


def set_runtime(rt: Runtime | None) -> None:
    global _runtime
    _runtime = rt
