"""Persistence and state transitions for the risk engine.

State lives in the database, so a process restart can never lift a halt, release the kill
switch or change the trading mode.
"""
from __future__ import annotations

from dataclasses import asdict

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import RiskState
from app.metrics import KILL_SWITCH, TRADING_HALTED
from app.risk.engine import HaltKind, RiskLimits, validate_limits
from app.timeframes import align, now_ms

DAY_MS = 86_400_000

# Live execution is not implemented in this release; the mode cannot be selected.
ALLOWED_MODES = ("off", "paper")


async def load(session: AsyncSession) -> RiskState:
    st = await session.get(RiskState, 1)
    if st is None:
        st = RiskState(id=1, limits=asdict(RiskLimits()), updated_at=now_ms())
        session.add(st)
        await session.commit()
    await _expire_timed_halt(session, st)
    _export_metrics(st)
    return st


def limits_of(st: RiskState) -> RiskLimits:
    return validate_limits(st.limits or {})


def halt_expiry(kind: HaltKind, at_ms: int, limits: RiskLimits) -> int | None:
    """When a halt may lift automatically. None means a human must reset it."""
    if kind == HaltKind.DAILY_LOSS:
        return align(at_ms, "1d") + DAY_MS
    if kind == HaltKind.WEEKLY_LOSS:
        return align(at_ms, "1w") + 7 * DAY_MS
    if kind == HaltKind.LOSS_STREAK:
        return at_ms + limits.loss_cooldown_minutes * 60_000
    return None  # max drawdown, manual pause


async def _expire_timed_halt(session: AsyncSession, st: RiskState) -> None:
    if st.halted and st.halt_until is not None and now_ms() >= st.halt_until:
        st.halted, st.halt_kind, st.halt_reason, st.halt_until = False, None, None, None
        st.updated_at = now_ms()
        await session.commit()


async def halt(session: AsyncSession, kind: HaltKind, reason: str) -> RiskState:
    st = await load(session)
    if st.halted and st.halt_until is None:
        return st  # never downgrade a manual-reset halt to a timed one
    t = now_ms()
    st.halted, st.halt_kind, st.halt_reason, st.halted_at = True, kind.value, reason[:500], t
    st.halt_until = halt_expiry(kind, t, limits_of(st))
    st.updated_at = t
    await session.commit()
    _export_metrics(st)
    return st


async def clear_halt(session: AsyncSession) -> RiskState:
    st = await load(session)
    st.halted, st.halt_kind, st.halt_reason, st.halt_until = False, None, None, None
    st.updated_at = now_ms()
    await session.commit()
    _export_metrics(st)
    return st


async def set_kill_switch(session: AsyncSession, engaged: bool) -> RiskState:
    st = await load(session)
    st.kill_switch = engaged
    if engaged:
        st.trading_mode = "off"
    st.updated_at = now_ms()
    await session.commit()
    _export_metrics(st)
    return st


async def set_mode(session: AsyncSession, mode: str) -> RiskState:
    if mode not in ALLOWED_MODES:
        raise ValueError(f"mode must be one of {ALLOWED_MODES}; live trading is not available in this release")
    st = await load(session)
    if mode != "off" and st.kill_switch:
        raise ValueError("release the kill switch before enabling trading")
    st.trading_mode = mode
    st.updated_at = now_ms()
    await session.commit()
    return st


async def update_limits(session: AsyncSession, changes: dict) -> RiskState:
    st = await load(session)
    merged = {**(st.limits or {}), **changes}
    validate_limits(merged)  # raises on invalid / over-ceiling values
    st.limits = merged
    st.updated_at = now_ms()
    await session.commit()
    return st


def _export_metrics(st: RiskState) -> None:
    KILL_SWITCH.set(1 if st.kill_switch else 0)
    TRADING_HALTED.set(1 if st.halted else 0)


def to_dict(st: RiskState) -> dict:
    return {
        "kill_switch": st.kill_switch,
        "halted": st.halted,
        "halt_kind": st.halt_kind,
        "halt_reason": st.halt_reason,
        "halted_at": st.halted_at,
        "halt_until": st.halt_until,
        "trading_mode": st.trading_mode,
        "allowed_modes": list(ALLOWED_MODES),
        "limits": st.limits,
        "updated_at": st.updated_at,
    }
