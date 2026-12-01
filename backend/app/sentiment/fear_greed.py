"""Crypto Fear & Greed Index (alternative.me) ingestion.

Each observation stores the publisher's timestamp (`published_at`) AND our ingestion time
(`ingested_at`). Historical research must only use an observation at decision time T when
`ingested_at <= T` for live-collected data, or `published_at <= T` for backfilled data
(the index is published once per day; see docs/DATA.md).

The value is a third-party composite indicator; it is stored as unverified context,
never as a trading instruction.
"""
from __future__ import annotations

import asyncio
import logging

import httpx

from app.db.session import sessionmaker
from app.marketdata import store
from app.timeframes import now_ms

log = logging.getLogger(__name__)

URL = "https://api.alternative.me/fng/"
SOURCE = "alternative.me"


def parse(payload: dict, ingested_at: int) -> list[dict]:
    rows = []
    for item in payload.get("data", []):
        try:
            value = float(item["value"])
            published = int(item["timestamp"]) * 1000
        except (KeyError, TypeError, ValueError):
            continue
        if not 0 <= value <= 100:
            continue
        rows.append(
            dict(
                source=SOURCE, metric="fear_greed_index", published_at=published,
                ingested_at=ingested_at, value=value,
                label=str(item.get("value_classification", ""))[:64] or None, verified=False,
            )
        )
    return rows


async def fetch(limit: int = 1) -> list[dict]:
    async with httpx.AsyncClient(timeout=15, trust_env=True) as client:
        r = await client.get(URL, params={"limit": limit, "format": "json"})
        r.raise_for_status()
        return parse(r.json(), now_ms())


async def run(stop: asyncio.Event, interval: float) -> None:
    first = True
    while not stop.is_set():
        try:
            rows = await fetch(limit=3650 if first else 2)
            async with sessionmaker()() as s:
                n = await store.insert_sentiment(s, rows)
            log.info("fear & greed: %d new observation(s)", n)
            first = False
        except Exception as exc:
            log.warning("fear & greed fetch failed: %s", exc)
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
        except asyncio.TimeoutError:
            pass
