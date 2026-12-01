import pytest

from app.config import ScannerConfig
from app.marketdata.quality import best_resample_source, find_gaps, resample, validate_candles
from app.marketdata.scanner import _excluded_by_name, assess_daily_history
from app.marketdata.state import MarketState, TradeFlow, compute_book_metrics
from app.sentiment.fear_greed import parse
from app.timeframes import align, is_aligned, is_closed

M = 60_000
NOW = 1_800_000_000_000 - (1_800_000_000_000 % (60 * M))  # hour-aligned


def c(ts, o=100, h=101, l=99, cl=100.5, v=1.0):
    return [ts, o, h, l, cl, v]


def test_alignment_and_week_anchors():
    monday = 1_795_392_000_000  # 2026-11-23 Mon 00:00 UTC (Binance 1w open)
    thursday = 1_795_651_200_000  # 2026-11-26 Thu 00:00 UTC (Kraken 1w open)
    assert is_aligned(monday, "1w", "monday") and not is_aligned(monday, "1w", "thursday")
    assert is_aligned(thursday, "1w", "thursday") and not is_aligned(thursday, "1w", "monday")
    assert align(monday + 3 * 86_400_000, "1w") == monday
    assert is_closed(NOW - 60 * M, "1h", NOW) and not is_closed(NOW - 30 * M, "1h", NOW)


def test_validation_rejects_bad_and_drops_forming():
    rows = [
        c(NOW - 3 * M), c(NOW - 2 * M), c(NOW - 2 * M),  # duplicate (identical)
        c(NOW - 4 * M, h=98),  # high below open
        c(NOW - 5 * M, o=0),
        c(NOW - 6 * M + 7),  # misaligned
        c(NOW - 7 * M, v=-1),
        c(NOW),  # forming
        [NOW - 8 * M, None, 1, 1, 1, 1],
    ]
    r = validate_candles(rows, "1m", NOW + 30_000)
    assert [x[0] for x in r.valid] == [NOW - 3 * M, NOW - 2 * M]
    reasons = {why for _, why in r.rejected}
    assert reasons == {"inconsistent_ohlc", "non_positive_price", "misaligned_timestamp", "negative_volume", "missing_fields"}
    assert r.duplicates == 1 and r.forming_dropped == 1


def test_conflicting_duplicates_are_dropped():
    r = validate_candles([c(NOW - 2 * M), c(NOW - 2 * M, cl=100.9)], "1m", NOW)
    assert r.valid == [] and r.rejected[0][1] == "conflicting_duplicate"


def test_find_gaps():
    ts = [0, M, 4 * M, 5 * M, 7 * M]
    assert find_gaps(ts, "1m") == [(2 * M, 3 * M), (6 * M, 6 * M)]


def test_resample_requires_complete_buckets():
    base = NOW - 2 * 3600_000
    rows = [c(base + i * 15 * M, o=100 + i, h=110 + i, l=90 - i, cl=101 + i, v=1) for i in range(8)]
    rows.pop(5)  # second hour incomplete
    out = resample(rows, "15m", "1h", NOW)
    assert len(out) == 1
    ts, o, h, l, cl, v = out[0]
    assert (ts, o, h, l, cl, v) == (base, 100, 113, 87, 104, 4)


def test_best_resample_source():
    assert best_resample_source("4h", ["1m", "5m", "15m", "1h", "1d"]) == "1h"
    assert best_resample_source("30m", ["1m", "5m", "15m", "1h"]) == "15m"
    assert best_resample_source("1w", ["1m", "1h", "1d"]) == "1d"


def test_book_metrics_and_invalid_books():
    m = compute_book_metrics([[100, 2], [99.5, 2], [98, 100]], [[100.1, 1], [101.5, 50]])
    assert m.spread_bps == pytest.approx(10.0 / 100.05 * 100, rel=1e-6)
    assert m.bid_depth_1pct == pytest.approx(100 * 2 + 99.5 * 2)  # 98 is outside 1%
    assert m.ask_depth_1pct == pytest.approx(100.1)
    assert -1 <= m.imbalance <= 1
    assert compute_book_metrics([[101, 1]], [[100, 1]]) is None  # crossed
    assert compute_book_metrics([], [[100, 1]]) is None


def test_trade_flow_dedupes():
    f = TradeFlow(window_ms=60_000)
    assert f.add("a", 1000, "buy", 1.0)
    assert not f.add("a", 1000, "buy", 1.0)
    assert f.add("b", 2000, "sell", 2.0)
    assert not f.add(None, 1500, "buy", 1.0)  # id-less and not newer
    assert f.volumes(3000) == (1.0, 2.0)
    assert f.volumes(70_000) == (0.0, 0.0)


def test_market_state_freshness():
    s = MarketState(stale_after_seconds=5)
    s.update_ticker("x", "BTC/USD", {"last": 100, "bid": 99, "ask": 101}, "rest")
    assert s.is_fresh("x", "BTC/USD")
    s.quotes[("x", "BTC/USD")].received_at -= 10_000
    assert not s.is_fresh("x", "BTC/USD")
    s.update_ticker("x", "ETH/USD", {"last": None}, "rest")
    assert not s.is_fresh("x", "ETH/USD")  # empty tickers never count as data


def test_fear_greed_parse_keeps_both_timestamps():
    rows = parse({"data": [{"value": "25", "value_classification": "Extreme Fear", "timestamp": "1700000000"},
                           {"value": "150", "timestamp": "1700000000"}, {"bad": 1}]}, ingested_at=42)
    assert len(rows) == 1
    assert rows[0]["published_at"] == 1_700_000_000_000 and rows[0]["ingested_at"] == 42
    assert rows[0]["verified"] is False


SCFG = ScannerConfig(quotes=["USDT"], min_quote_volume_24h=1, max_spread_bps=10, min_history_days=100,
                     max_annualised_volatility=2.0, min_annualised_volatility=0.05, max_candidates=5,
                     exclude_bases=["USDC"], exclude_patterns=["UP", "DOWN", "3L"])


def test_scanner_name_filters():
    assert _excluded_by_name("USDC", SCFG) == "stablecoin_or_fiat"
    assert _excluded_by_name("BTCUP", SCFG).startswith("leveraged")
    assert _excluded_by_name("ETH3L", SCFG).startswith("leveraged")
    assert _excluded_by_name("JUP", SCFG) is None
    assert _excluded_by_name("BTC", SCFG) is None


def test_scanner_history_assessment():
    day = 86_400_000
    rows = [[i * day, 100, 101, 99, 100 * (1.001 ** i), 10] for i in range(50)]
    a = assess_daily_history(rows, SCFG)
    assert any("history_50d" in r for r in a["reasons"])
    rows = [[i * day, 100, 101, 99, 100 * (1.001 ** i), 10] for i in range(200)]
    rows[150][5] = 10_000
    rows = rows[:120] + rows[125:]  # gap -> unreliable
    a = assess_daily_history(rows, SCFG)
    assert "unreliable_data_gaps" in a["reasons"]
    assert "abnormal_volume_spike_90d" in a["flags"]
    flat = [[i * day, 1, 1.0001, 0.9999, 1 + (i % 2) * 0.0001, 10] for i in range(200)]
    assert "pegged_or_stable_asset" in assess_daily_history(flat, SCFG)["reasons"]
