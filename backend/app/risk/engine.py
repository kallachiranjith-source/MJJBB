"""Independent, deterministic risk engine.

This module is pure: no I/O, no randomness, no model calls. Given the same inputs it always
returns the same answer. Prediction models produce *proposals*; only this engine can turn a
proposal into an approved, sized order, and it can reject any proposal for any listed reason.

It deliberately has no override parameter. Limits can only be changed through the
authenticated, step-up-protected settings API, and hard ceilings (`HARD_CEILINGS`) cannot be
exceeded even by configuration.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from enum import Enum


class Side(str, Enum):
    BUY = "BUY"
    SELL = "SELL"  # spot only: reduces / closes an existing long. Never opens a short.


class HaltKind(str, Enum):
    KILL_SWITCH = "kill_switch"
    DAILY_LOSS = "daily_loss"
    WEEKLY_LOSS = "weekly_loss"
    MAX_DRAWDOWN = "max_drawdown"
    LOSS_STREAK = "loss_streak_cooldown"
    MANUAL = "manual_pause"


@dataclass(frozen=True)
class RiskLimits:
    risk_per_trade_pct: float = 0.5
    max_risk_per_trade_pct: float = 1.0
    max_asset_allocation_pct: float = 10.0
    max_total_exposure_pct: float = 30.0
    max_positions: int = 3
    daily_loss_limit_pct: float = 2.0
    weekly_loss_limit_pct: float = 5.0
    max_drawdown_pct: float = 10.0
    max_correlated_exposure_pct: float = 20.0
    correlation_threshold: float = 0.7
    max_order_notional: float = 1_000.0
    max_spread_bps: float = 20.0
    min_depth_multiple: float = 10.0  # order notional must be <= depth_1pct / this
    min_reward_to_risk: float = 1.5
    min_expected_net_return_bps: float = 10.0  # after fees + spread + slippage
    max_data_age_ms: int = 5_000
    consecutive_loss_limit: int = 3
    loss_cooldown_minutes: int = 240
    leverage_enabled: bool = False
    short_selling_enabled: bool = False
    futures_enabled: bool = False


# Configuration can tighten these but never loosen them past these ceilings.
HARD_CEILINGS = {
    "risk_per_trade_pct": 1.0,
    "max_risk_per_trade_pct": 1.0,
    "max_asset_allocation_pct": 25.0,
    "max_total_exposure_pct": 100.0,
    "max_positions": 10,
    "daily_loss_limit_pct": 5.0,
    "weekly_loss_limit_pct": 10.0,
    "max_drawdown_pct": 25.0,
}
FORBIDDEN_TRUE = ("leverage_enabled", "short_selling_enabled", "futures_enabled")


def validate_limits(raw: dict) -> RiskLimits:
    """Build limits from a dict, rejecting unknown keys and anything past the hard ceilings."""
    known = set(RiskLimits.__dataclass_fields__)
    unknown = set(raw) - known
    if unknown:
        raise ValueError(f"unknown risk settings: {sorted(unknown)}")
    limits = RiskLimits(**raw)
    for key, ceiling in HARD_CEILINGS.items():
        if getattr(limits, key) > ceiling:
            raise ValueError(f"{key}={getattr(limits, key)} exceeds hard ceiling {ceiling}")
    for key in FORBIDDEN_TRUE:
        if getattr(limits, key):
            raise ValueError(f"{key} cannot be enabled in this release")
    for key, val in asdict(limits).items():
        if isinstance(val, (int, float)) and not isinstance(val, bool) and (val < 0 or not math.isfinite(val)):
            raise ValueError(f"{key} must be a finite non-negative number")
    if limits.risk_per_trade_pct > limits.max_risk_per_trade_pct:
        raise ValueError("risk_per_trade_pct cannot exceed max_risk_per_trade_pct")
    return limits


@dataclass(frozen=True)
class Position:
    symbol: str
    quantity: float
    market_value: float  # current value in quote currency


@dataclass(frozen=True)
class Portfolio:
    equity: float
    cash: float
    positions: tuple[Position, ...] = ()
    peak_equity: float = 0.0
    day_start_equity: float = 0.0
    week_start_equity: float = 0.0
    consecutive_losses: int = 0
    last_loss_at_ms: int | None = None

    def position(self, symbol: str) -> Position | None:
        return next((p for p in self.positions if p.symbol == symbol and p.quantity > 0), None)

    @property
    def exposure(self) -> float:
        return sum(p.market_value for p in self.positions if p.quantity > 0)


@dataclass(frozen=True)
class MarketConditions:
    bid: float
    ask: float
    data_age_ms: int
    depth_1pct_quote: float  # liquidity on the side we would consume
    exchange_healthy: bool = True


@dataclass(frozen=True)
class TradeProposal:
    symbol: str
    side: Side
    entry_price: float
    stop_loss: float | None
    take_profit: float | None
    expected_net_return_bps: float  # model estimate AFTER costs
    signal_expires_at_ms: int
    model_approved: bool
    client_order_id: str
    quantity: float | None = None  # for SELL; BUY is sized by the engine


@dataclass(frozen=True)
class RiskContext:
    limits: RiskLimits
    now_ms: int
    kill_switch: bool = False
    halted: bool = False
    halt_reason: str | None = None
    trading_enabled: bool = False
    correlations: dict[tuple[str, str], float] = field(default_factory=dict)
    submitted_order_ids: frozenset[str] = frozenset()


@dataclass
class RiskDecision:
    approved: bool
    quantity: float = 0.0
    notional: float = 0.0
    risk_amount: float = 0.0
    rejections: list[str] = field(default_factory=list)
    sizing_constraints: list[str] = field(default_factory=list)
    new_halt: HaltKind | None = None


def correlation(ctx: RiskContext, a: str, b: str) -> float:
    if a == b:
        return 1.0
    # Unknown correlation between crypto assets is treated as HIGH (conservative default).
    return ctx.correlations.get((a, b), ctx.correlations.get((b, a), 1.0))


def evaluate_breakers(p: Portfolio, ctx: RiskContext) -> tuple[HaltKind, str] | None:
    """Portfolio-level circuit breakers, evaluated before any trade."""
    lim = ctx.limits
    if p.day_start_equity > 0:
        day_loss = (p.day_start_equity - p.equity) / p.day_start_equity * 100
        if day_loss >= lim.daily_loss_limit_pct:
            return HaltKind.DAILY_LOSS, f"daily loss {day_loss:.2f}% >= {lim.daily_loss_limit_pct}%"
    if p.week_start_equity > 0:
        wk_loss = (p.week_start_equity - p.equity) / p.week_start_equity * 100
        if wk_loss >= lim.weekly_loss_limit_pct:
            return HaltKind.WEEKLY_LOSS, f"weekly loss {wk_loss:.2f}% >= {lim.weekly_loss_limit_pct}%"
    if p.peak_equity > 0:
        dd = (p.peak_equity - p.equity) / p.peak_equity * 100
        if dd >= lim.max_drawdown_pct:
            return HaltKind.MAX_DRAWDOWN, f"drawdown {dd:.2f}% >= {lim.max_drawdown_pct}%"
    if p.consecutive_losses >= lim.consecutive_loss_limit and p.last_loss_at_ms is not None:
        until = p.last_loss_at_ms + lim.loss_cooldown_minutes * 60_000
        if ctx.now_ms < until:
            return HaltKind.LOSS_STREAK, f"{p.consecutive_losses} consecutive losses; cooldown until {until}"
    return None


def assess(proposal: TradeProposal, p: Portfolio, m: MarketConditions, ctx: RiskContext) -> RiskDecision:
    lim = ctx.limits
    d = RiskDecision(approved=False)
    rej = d.rejections

    # ---- system-level gates (apply to every order, including exits) ----
    if not ctx.trading_enabled:
        rej.append("trading_not_enabled")
    if proposal.client_order_id in ctx.submitted_order_ids:
        rej.append("duplicate_client_order_id")
    if m.data_age_ms > lim.max_data_age_ms or m.data_age_ms < 0:
        rej.append(f"stale_market_data:{m.data_age_ms}ms")
    if not m.exchange_healthy:
        rej.append("exchange_unhealthy")
    if not (m.bid > 0 and m.ask > 0 and m.ask >= m.bid):
        rej.append("invalid_quote")
    if ctx.now_ms >= proposal.signal_expires_at_ms:
        rej.append("signal_expired")

    if proposal.side == Side.SELL:
        # Exits are allowed during halts and with the kill switch (to reduce risk),
        # but never beyond the held quantity (no shorting).
        pos = p.position(proposal.symbol)
        if pos is None:
            rej.append("short_selling_disabled:no_position")
        else:
            qty = min(proposal.quantity or pos.quantity, pos.quantity)
            if qty <= 0:
                rej.append("invalid_quantity")
            d.quantity = qty
            d.notional = qty * m.bid if m.bid > 0 else 0.0
        d.approved = not rej
        return d

    # ---- entry gates ----
    if ctx.kill_switch:
        rej.append("kill_switch_engaged")
    if ctx.halted:
        rej.append(f"trading_halted:{ctx.halt_reason or 'unspecified'}")
    breaker = evaluate_breakers(p, ctx)
    if breaker:
        d.new_halt = breaker[0]
        rej.append(f"circuit_breaker:{breaker[1]}")
    if not proposal.model_approved:
        rej.append("model_not_approved")
    if p.equity <= 0:
        rej.append("no_equity")

    mid = (m.bid + m.ask) / 2 if m.bid > 0 and m.ask > 0 else 0.0
    spread_bps = (m.ask - m.bid) / mid * 10_000 if mid else math.inf
    if spread_bps > lim.max_spread_bps:
        rej.append(f"spread_too_wide:{spread_bps:.1f}bps")

    entry = proposal.entry_price
    stop = proposal.stop_loss
    if stop is None:
        rej.append("missing_stop_loss")
    elif entry <= 0 or stop >= entry or stop <= 0:
        rej.append("invalid_stop_loss")
    if proposal.take_profit is None or proposal.take_profit <= entry:
        rej.append("invalid_take_profit")
    elif stop is not None and 0 < stop < entry:
        rr = (proposal.take_profit - entry) / (entry - stop)
        if rr < lim.min_reward_to_risk:
            rej.append(f"reward_to_risk_{rr:.2f}_below_{lim.min_reward_to_risk}")
    if proposal.expected_net_return_bps < lim.min_expected_net_return_bps:
        rej.append(
            f"expected_net_return_{proposal.expected_net_return_bps:.1f}bps_below_{lim.min_expected_net_return_bps}"
        )

    open_positions = [x for x in p.positions if x.quantity > 0]
    if p.position(proposal.symbol) is None and len(open_positions) >= lim.max_positions:
        rej.append(f"max_positions_{lim.max_positions}_reached")

    if rej:
        return d

    # ---- sizing: risk-based (volatility-adjusted through the stop distance), then capped ----
    assert stop is not None
    fill_price = max(entry, m.ask)  # assume we pay at least the ask
    per_unit_risk = fill_price - stop
    risk_budget = p.equity * min(lim.risk_per_trade_pct, lim.max_risk_per_trade_pct) / 100
    qty = risk_budget / per_unit_risk
    notional = qty * fill_price

    caps = {
        "max_order_notional": lim.max_order_notional,
        "max_asset_allocation": p.equity * lim.max_asset_allocation_pct / 100
        - (p.position(proposal.symbol).market_value if p.position(proposal.symbol) else 0.0),
        "max_total_exposure": p.equity * lim.max_total_exposure_pct / 100 - p.exposure,
        "available_cash": p.cash,
        "liquidity": m.depth_1pct_quote / lim.min_depth_multiple if lim.min_depth_multiple else math.inf,
    }
    correlated = sum(
        x.market_value for x in open_positions if correlation(ctx, x.symbol, proposal.symbol) >= lim.correlation_threshold
    )
    caps["correlated_exposure"] = p.equity * lim.max_correlated_exposure_pct / 100 - correlated

    for name, cap in caps.items():
        if notional > cap:
            notional = max(cap, 0.0)
            d.sizing_constraints.append(name)
    qty = notional / fill_price if fill_price else 0.0
    if qty <= 0 or notional <= 0:
        rej.append("no_capacity:" + ",".join(d.sizing_constraints or ["unknown"]))
        return d

    d.quantity = qty
    d.notional = notional
    d.risk_amount = qty * per_unit_risk
    d.approved = True
    return d
