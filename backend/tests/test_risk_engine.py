from dataclasses import replace

import pytest

from app.risk.engine import (
    HaltKind, MarketConditions, Portfolio, Position, RiskContext, RiskLimits, Side, TradeProposal,
    assess, evaluate_breakers, validate_limits,
)

NOW = 1_800_000_000_000


def ctx(**kw) -> RiskContext:
    return RiskContext(limits=kw.pop("limits", RiskLimits()), now_ms=NOW, trading_enabled=True, **kw)


def portfolio(**kw) -> Portfolio:
    base = dict(equity=1000.0, cash=1000.0, peak_equity=1000.0, day_start_equity=1000.0, week_start_equity=1000.0)
    base.update(kw)
    return Portfolio(**base)


def market(**kw) -> MarketConditions:
    base = dict(bid=99.99, ask=100.0, data_age_ms=500, depth_1pct_quote=1_000_000.0)
    base.update(kw)
    return MarketConditions(**base)


def buy(**kw) -> TradeProposal:
    base = dict(symbol="BTC/USD", side=Side.BUY, entry_price=100.0, stop_loss=98.0, take_profit=104.0,
                expected_net_return_bps=50.0, signal_expires_at_ms=NOW + 60_000, model_approved=True,
                client_order_id="o-1")
    base.update(kw)
    return TradeProposal(**base)


def test_approves_and_sizes_by_risk_then_caps_by_allocation():
    d = assess(buy(), portfolio(), market(), ctx())
    assert d.approved, d.rejections
    # risk budget 0.5% of 1000 = 5; per-unit risk = 100 - 98 = 2 -> 2.5 units = $250,
    # capped by 10% max asset allocation = $100
    assert d.notional == pytest.approx(100.0)
    assert "max_asset_allocation" in d.sizing_constraints
    assert d.risk_amount == pytest.approx(2.0)  # 1 unit * $2 risk, below the 0.5% budget


def test_risk_amount_never_exceeds_budget():
    lim = RiskLimits(max_asset_allocation_pct=25.0, max_total_exposure_pct=100, max_correlated_exposure_pct=100)
    d = assess(buy(stop_loss=99.0, take_profit=102.0), portfolio(equity=10_000, cash=10_000,
               peak_equity=10_000, day_start_equity=10_000, week_start_equity=10_000), market(), ctx(limits=lim))
    assert d.approved
    assert d.risk_amount <= 10_000 * 0.005 + 1e-9


@pytest.mark.parametrize(
    "proposal,market_kw,ctx_kw,reason",
    [
        (buy(), {}, {"kill_switch": True}, "kill_switch_engaged"),
        (buy(), {}, {"halted": True, "halt_reason": "x"}, "trading_halted"),
        (buy(), {"data_age_ms": 60_000}, {}, "stale_market_data"),
        (buy(), {"exchange_healthy": False}, {}, "exchange_unhealthy"),
        (buy(), {"bid": 99.0, "ask": 100.0}, {}, "spread_too_wide"),
        (buy(model_approved=False), {}, {}, "model_not_approved"),
        (buy(stop_loss=None), {}, {}, "missing_stop_loss"),
        (buy(stop_loss=101.0), {}, {}, "invalid_stop_loss"),
        (buy(take_profit=101.0), {}, {}, "reward_to_risk"),
        (buy(expected_net_return_bps=2.0), {}, {}, "expected_net_return"),
        (buy(signal_expires_at_ms=NOW - 1), {}, {}, "signal_expired"),
        (buy(), {}, {"submitted_order_ids": frozenset({"o-1"})}, "duplicate_client_order_id"),
        (buy(), {}, {"trading_enabled": False}, "trading_not_enabled"),
    ],
)
def test_rejections(proposal, market_kw, ctx_kw, reason):
    c = ctx()
    c = replace(c, **ctx_kw) if ctx_kw else c
    d = assess(proposal, portfolio(), market(**market_kw), c)
    assert not d.approved
    assert any(reason in r for r in d.rejections), d.rejections


def test_max_positions():
    pos = tuple(Position(s, 1.0, 50.0) for s in ("ETH/USD", "SOL/USD", "XRP/USD"))
    d = assess(buy(), portfolio(positions=pos, cash=850), market(), ctx())
    assert not d.approved and any("max_positions" in r for r in d.rejections)


def test_total_exposure_cap():
    pos = (Position("ETH/USD", 1.0, 290.0),)
    lim = RiskLimits(max_correlated_exposure_pct=100)
    d = assess(buy(), portfolio(positions=pos, cash=710), market(), ctx(limits=lim))
    assert d.approved
    assert d.notional == pytest.approx(10.0)  # 30% of 1000 - 290
    assert "max_total_exposure" in d.sizing_constraints


def test_unknown_correlation_is_treated_as_high():
    pos = (Position("ETH/USD", 1.0, 150.0),)
    d = assess(buy(), portfolio(positions=pos, cash=850), market(), ctx())
    assert d.notional == pytest.approx(50.0)  # 20% correlated cap - 150
    assert "correlated_exposure" in d.sizing_constraints


def test_low_correlation_frees_capacity():
    pos = (Position("ETH/USD", 1.0, 150.0),)
    d = assess(buy(), portfolio(positions=pos, cash=850), market(),
               ctx(correlations={("BTC/USD", "ETH/USD"): 0.2}))
    assert d.notional == pytest.approx(100.0)


def test_liquidity_cap():
    d = assess(buy(), portfolio(), market(depth_1pct_quote=200.0), ctx())
    assert d.approved and d.notional == pytest.approx(20.0)
    assert "liquidity" in d.sizing_constraints


def test_sell_without_position_is_rejected_no_shorting():
    d = assess(buy(side=Side.SELL, quantity=1.0), portfolio(), market(), ctx())
    assert not d.approved and any("short_selling_disabled" in r for r in d.rejections)


def test_sell_allowed_during_kill_switch_and_capped_at_holding():
    pos = (Position("BTC/USD", 0.5, 50.0),)
    d = assess(buy(side=Side.SELL, quantity=3.0), portfolio(positions=pos), market(),
               ctx(kill_switch=True, halted=True))
    assert d.approved and d.quantity == 0.5


def test_sell_still_blocked_by_stale_data():
    pos = (Position("BTC/USD", 0.5, 50.0),)
    d = assess(buy(side=Side.SELL), portfolio(positions=pos), market(data_age_ms=99_999), ctx())
    assert not d.approved


@pytest.mark.parametrize(
    "kw,kind",
    [
        ({"equity": 979.0}, HaltKind.DAILY_LOSS),
        ({"equity": 949.0, "day_start_equity": 949.0}, HaltKind.WEEKLY_LOSS),
        ({"equity": 899.0, "day_start_equity": 899.0, "week_start_equity": 899.0, "peak_equity": 1000.0}, HaltKind.MAX_DRAWDOWN),
        ({"consecutive_losses": 3, "last_loss_at_ms": NOW - 60_000}, HaltKind.LOSS_STREAK),
    ],
)
def test_circuit_breakers(kw, kind):
    p = portfolio(**kw)
    br = evaluate_breakers(p, ctx())
    assert br is not None and br[0] == kind
    d = assess(buy(), replace(p, cash=p.equity), market(), ctx())
    assert not d.approved and d.new_halt == kind


def test_loss_streak_cooldown_expires():
    p = portfolio(consecutive_losses=3, last_loss_at_ms=NOW - 5 * 3600_000)
    assert evaluate_breakers(p, ctx()) is None


def test_limits_cannot_exceed_hard_ceilings_or_enable_leverage():
    with pytest.raises(ValueError):
        validate_limits({"risk_per_trade_pct": 2.0, "max_risk_per_trade_pct": 2.0})
    with pytest.raises(ValueError):
        validate_limits({"leverage_enabled": True})
    with pytest.raises(ValueError):
        validate_limits({"daily_loss_limit_pct": -1})
    with pytest.raises(ValueError):
        validate_limits({"not_a_setting": 1})
    assert validate_limits({"risk_per_trade_pct": 0.25}).risk_per_trade_pct == 0.25


def test_deterministic():
    args = (buy(), portfolio(), market(), ctx())
    assert assess(*args) == assess(*args)
