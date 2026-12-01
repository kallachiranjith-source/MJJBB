"""Candle validation, de-duplication, gap detection and resampling.

Rules:
* Only closed candles are accepted.
* Invalid candles are rejected and reported, never "repaired" with invented values.
* Gaps are reported. They are NOT forward-filled: a missing bar is missing evidence.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.timeframes import align, is_aligned, is_closed, tf_ms

Row = list  # [ts, open, high, low, close, volume]


@dataclass
class ValidationResult:
    valid: list[Row]
    rejected: list[tuple[Row, str]]
    duplicates: int
    forming_dropped: int


def validate_candles(rows: list[Row], tf: str, exchange_now_ms: int, week_anchor: str = "monday") -> ValidationResult:
    valid: dict[int, Row] = {}
    rejected: list[tuple[Row, str]] = []
    duplicates = 0
    forming = 0
    for r in rows:
        if r is None or len(r) < 6 or any(v is None for v in r[:6]):
            rejected.append((r, "missing_fields"))
            continue
        ts, o, h, l, c, v = int(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5])
        reason = None
        if not is_aligned(ts, tf, week_anchor):
            reason = "misaligned_timestamp"
        elif min(o, h, l, c) <= 0:
            reason = "non_positive_price"
        elif v < 0:
            reason = "negative_volume"
        elif h < max(o, c, l) or l > min(o, c, h):
            reason = "inconsistent_ohlc"
        if reason:
            rejected.append((r, reason))
            continue
        if not is_closed(ts, tf, exchange_now_ms):
            forming += 1
            continue
        if ts in valid:
            duplicates += 1
            if valid[ts] != [ts, o, h, l, c, v]:
                # Conflicting duplicates in one response: keep neither, flag it.
                rejected.append((r, "conflicting_duplicate"))
                valid.pop(ts)
            continue
        valid[ts] = [ts, o, h, l, c, v]
    return ValidationResult(
        valid=[valid[k] for k in sorted(valid)],
        rejected=rejected,
        duplicates=duplicates,
        forming_dropped=forming,
    )


def find_gaps(timestamps: list[int], tf: str) -> list[tuple[int, int]]:
    """Return (first_missing_ts, last_missing_ts) ranges in a sorted timestamp list."""
    step = tf_ms(tf)
    gaps = []
    for prev, cur in zip(timestamps, timestamps[1:]):
        if cur - prev > step:
            gaps.append((prev + step, cur - step))
    return gaps


def resample(rows: list[Row], src_tf: str, dst_tf: str, now_ms: int, week_anchor: str = "monday") -> list[Row]:
    """Aggregate closed candles from src_tf into closed dst_tf candles.

    A destination bar is emitted only when it is closed AND every source bar inside it
    is present, so incomplete aggregates never masquerade as complete data.
    """
    src_step, dst_step = tf_ms(src_tf), tf_ms(dst_tf)
    if dst_step <= src_step or dst_step % src_step:
        raise ValueError(f"cannot resample {src_tf} -> {dst_tf}")
    expected = dst_step // src_step
    buckets: dict[int, list[Row]] = {}
    for r in rows:
        buckets.setdefault(align(int(r[0]), dst_tf, week_anchor), []).append(r)
    out = []
    for bts in sorted(buckets):
        group = sorted(buckets[bts], key=lambda r: r[0])
        if len(group) != expected or not is_closed(bts, dst_tf, now_ms):
            continue
        out.append(
            [
                bts,
                group[0][1],
                max(r[2] for r in group),
                min(r[3] for r in group),
                group[-1][4],
                sum(r[5] for r in group),
            ]
        )
    return out


def best_resample_source(dst_tf: str, native: list[str]) -> str | None:
    """Largest native timeframe that evenly divides dst_tf."""
    dst = tf_ms(dst_tf)
    candidates = [t for t in native if tf_ms(t) < dst and dst % tf_ms(t) == 0]
    if dst_tf.endswith("w"):
        candidates = [t for t in candidates if t.endswith(("d", "h", "m"))]
    return max(candidates, key=tf_ms) if candidates else None
