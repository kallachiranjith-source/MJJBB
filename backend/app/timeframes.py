"""Timeframe arithmetic. All timestamps in the system are UTC epoch milliseconds."""
from __future__ import annotations

import time

_UNIT_MS = {"s": 1_000, "m": 60_000, "h": 3_600_000, "d": 86_400_000, "w": 604_800_000}

# Weekly candle anchors differ by exchange: Binance/Coinbase open weeks on Monday 00:00 UTC,
# Kraken on Thursday 00:00 UTC. Epoch (1970-01-01) was a Thursday.
_WEEK_ANCHOR_OFFSET_MS = {"thursday": 0, "monday": 4 * 86_400_000}


def tf_ms(tf: str) -> int:
    try:
        return int(tf[:-1]) * _UNIT_MS[tf[-1]]
    except (KeyError, ValueError) as exc:
        raise ValueError(f"Unsupported timeframe: {tf}") from exc


def align(ts: int, tf: str, week_anchor: str = "monday") -> int:
    """Floor a timestamp to the open time of the candle containing it."""
    step = tf_ms(tf)
    if tf.endswith("w"):
        off = _WEEK_ANCHOR_OFFSET_MS[week_anchor]
        return ((ts - off) // step) * step + off
    return (ts // step) * step


def is_aligned(ts: int, tf: str, week_anchor: str = "monday") -> bool:
    return align(ts, tf, week_anchor) == ts


def is_closed(open_ts: int, tf: str, now_ms: int) -> bool:
    """A candle is closed only once its full interval has elapsed."""
    return open_ts + tf_ms(tf) <= now_ms


def now_ms() -> int:
    return int(time.time() * 1000)
