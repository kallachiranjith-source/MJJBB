"""Market scanner: discovers liquid, established spot pairs and explains every exclusion.

Market capitalisation is reported as unavailable unless a permitted data source is
configured. It is never estimated or invented.
"""
from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass, field

import numpy as np

from app.config import ScannerConfig
from app.marketdata.exchanges import ExchangeAdapter
from app.marketdata.quality import find_gaps
from app.timeframes import now_ms


@dataclass
class ScanResult:
    exchange: str
    symbol: str
    eligible: bool
    quote_volume_24h: float | None
    spread_bps: float | None
    history_days: int | None = None
    annualised_volatility: float | None = None
    data_completeness: float | None = None
    market_cap: str = "unavailable: no permitted market-cap source configured"
    reasons: list[str] = field(default_factory=list)
    risk_flags: list[str] = field(default_factory=list)


def _excluded_by_name(base: str, cfg: ScannerConfig) -> str | None:
    if base in cfg.exclude_bases:
        return "stablecoin_or_fiat"
    for pat in cfg.exclude_patterns:
        # e.g. BTCUP, ETHBEAR, SOL3L. Requires a >=3-char prefix so JUP/OP are not caught.
        if re.fullmatch(rf"[A-Z]{{3,}}\d?{re.escape(pat)}", base):
            return f"leveraged_token_pattern:{pat}"
    return None


def assess_daily_history(rows: list[list], cfg: ScannerConfig) -> dict:
    """Compute history depth, volatility, completeness and manipulation-risk heuristics."""
    out: dict = {"reasons": [], "flags": []}
    if len(rows) < 2:
        out["reasons"].append("insufficient_history")
        out["history_days"] = len(rows)
        return out
    ts = [int(r[0]) for r in rows]
    closes = np.array([float(r[4]) for r in rows])
    vols = np.array([float(r[5]) for r in rows])
    span_days = (ts[-1] - ts[0]) // 86_400_000 + 1
    missing = sum((b - a) // 86_400_000 + 1 for a, b in find_gaps(ts, "1d"))
    out["history_days"] = int(span_days)
    out["completeness"] = round(1 - missing / span_days, 4) if span_days else 0.0
    rets = np.diff(np.log(closes))
    ann_vol = float(np.std(rets[-90:], ddof=1) * math.sqrt(365)) if len(rets) > 10 else None
    out["ann_vol"] = ann_vol
    if span_days < cfg.min_history_days:
        out["reasons"].append(f"history_{span_days}d_below_{cfg.min_history_days}d")
    if ann_vol is not None and ann_vol > cfg.max_annualised_volatility:
        out["reasons"].append(f"volatility_{ann_vol:.0%}_above_limit")
    if ann_vol is not None and ann_vol < cfg.min_annualised_volatility:
        out["reasons"].append("pegged_or_stable_asset")
    if out["completeness"] < 0.98:
        out["reasons"].append("unreliable_data_gaps")
    # Manipulation-risk heuristics: evidence, not proof.
    if len(rets) and np.max(np.abs(rets[-90:])) > 0.35:
        out["flags"].append("extreme_daily_move_90d")
    recent = vols[-90:]
    if len(recent) > 10 and np.median(recent) > 0 and np.max(recent) / np.median(recent) > 15:
        out["flags"].append("abnormal_volume_spike_90d")
    return out


async def scan(adapter: ExchangeAdapter, cfg: ScannerConfig) -> dict:
    client = adapter.client
    if not client.has.get("fetchTickers"):
        return {"exchange": adapter.id, "error": "exchange does not support fetchTickers", "results": []}
    tickers = await client.fetch_tickers()
    prelim: list[ScanResult] = []
    for sym, t in tickers.items():
        m = client.markets.get(sym)
        if not m or not m.get("spot") or m.get("active") is False or m.get("quote") not in cfg.quotes:
            continue
        bid, ask = t.get("bid"), t.get("ask")
        spread = (ask - bid) / ((ask + bid) / 2) * 10_000 if bid and ask and ask > bid > 0 else None
        qv = t.get("quoteVolume")
        if qv is None and t.get("baseVolume") and t.get("last"):
            qv = t["baseVolume"] * t["last"]
        r = ScanResult(adapter.id, sym, False, qv, spread)
        if (why := _excluded_by_name(m["base"], cfg)):
            r.reasons.append(why)
        if qv is None or qv < cfg.min_quote_volume_24h:
            r.reasons.append("volume_below_minimum")
        if spread is None:
            r.reasons.append("no_two_sided_quote")
        elif spread > cfg.max_spread_bps:
            r.reasons.append(f"spread_{spread:.1f}bps_above_limit")
        prelim.append(r)

    passing = sorted((r for r in prelim if not r.reasons), key=lambda r: -(r.quote_volume_24h or 0))
    for r in passing[: cfg.max_candidates]:
        try:
            rows = await client.fetch_ohlcv(r.symbol, "1d", limit=400)
            a = assess_daily_history(rows, cfg)
            r.history_days = a.get("history_days")
            r.annualised_volatility = a.get("ann_vol")
            r.data_completeness = a.get("completeness")
            r.reasons += a["reasons"]
            r.risk_flags += a["flags"]
        except Exception as exc:
            r.reasons.append(f"history_fetch_failed:{type(exc).__name__}")
        r.eligible = not r.reasons
    for r in passing[cfg.max_candidates :]:
        r.reasons.append("outside_top_candidates_by_volume")

    results = sorted(prelim, key=lambda r: (not r.eligible, -(r.quote_volume_24h or 0)))
    return {
        "exchange": adapter.id,
        "scanned_at": now_ms(),
        "markets_considered": len(prelim),
        "eligible": sum(r.eligible for r in results),
        "results": [asdict(r) for r in results[:200]],
    }
