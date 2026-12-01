"""Risk Control Centre API.

* Engaging the kill switch / pausing needs only an admin session (protective actions must be fast).
* Releasing the kill switch, clearing a halt, changing mode or limits, and managing exchange
  credentials require step-up authentication (a fresh TOTP code).
"""
from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ExchangeCredential, User
from app.db.session import get_session
from app.risk import service
from app.risk.engine import HARD_CEILINGS, HaltKind, RiskLimits
from app.security import crypto
from app.security.auth import audit, client_ip, current_user, require_admin, step_up
from app.timeframes import now_ms

router = APIRouter(prefix="/api/risk", tags=["risk"])


class StepUp(BaseModel):
    totp: str = Field(min_length=6, max_length=6)


class ModeBody(StepUp):
    mode: str


class LimitsBody(StepUp):
    changes: dict


class CredentialBody(StepUp):
    exchange: str = Field(max_length=32)
    label: str = Field(max_length=64)
    purpose: str = Field(pattern="^(read|trade)$")
    api_key: str = Field(min_length=8, max_length=512)
    secret: str = Field(min_length=8, max_length=1024)
    passphrase: str | None = Field(default=None, max_length=256)


@router.get("/status")
async def status(session: AsyncSession = Depends(get_session), _: User = Depends(current_user)):
    st = await service.load(session)
    return {**service.to_dict(st), "defaults": asdict(RiskLimits()), "hard_ceilings": HARD_CEILINGS}


@router.post("/kill-switch/engage")
async def engage(request: Request, session: AsyncSession = Depends(get_session), user: User = Depends(require_admin)):
    st = await service.set_kill_switch(session, True)
    await audit(session, "kill_switch_engaged", user.username, client_ip(request))
    return service.to_dict(st)


@router.post("/kill-switch/release")
async def release(body: StepUp, request: Request, session: AsyncSession = Depends(get_session),
                  user: User = Depends(require_admin)):
    await step_up(session, user, body.totp)
    st = await service.set_kill_switch(session, False)
    await audit(session, "kill_switch_released", user.username, client_ip(request))
    return service.to_dict(st)


@router.post("/pause")
async def pause(request: Request, session: AsyncSession = Depends(get_session), user: User = Depends(require_admin)):
    st = await service.halt(session, HaltKind.MANUAL, f"paused by {user.username}")
    await audit(session, "trading_paused", user.username, client_ip(request))
    return service.to_dict(st)


@router.post("/halt/clear")
async def clear(body: StepUp, request: Request, session: AsyncSession = Depends(get_session),
                user: User = Depends(require_admin)):
    await step_up(session, user, body.totp)
    before = service.to_dict(await service.load(session))
    st = await service.clear_halt(session)
    await audit(session, "halt_cleared", user.username, client_ip(request), previous=before.get("halt_reason"))
    return service.to_dict(st)


@router.post("/mode")
async def mode(body: ModeBody, request: Request, session: AsyncSession = Depends(get_session),
               user: User = Depends(require_admin)):
    await step_up(session, user, body.totp)
    try:
        st = await service.set_mode(session, body.mode)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    await audit(session, "trading_mode_changed", user.username, client_ip(request), mode=body.mode)
    return service.to_dict(st)


@router.post("/limits")
async def limits(body: LimitsBody, request: Request, session: AsyncSession = Depends(get_session),
                 user: User = Depends(require_admin)):
    await step_up(session, user, body.totp)
    before = (await service.load(session)).limits
    try:
        st = await service.update_limits(session, body.changes)
    except (ValueError, TypeError) as exc:
        raise HTTPException(400, str(exc))
    await audit(session, "risk_limits_changed", user.username, client_ip(request),
                changes=body.changes, previous={k: (before or {}).get(k) for k in body.changes})
    return service.to_dict(st)


# ---------------- exchange credentials ----------------

@router.get("/credentials")
async def list_credentials(session: AsyncSession = Depends(get_session), _: User = Depends(require_admin)):
    rows = (await session.execute(select(ExchangeCredential))).scalars()
    # Secrets are never returned, only a 4-character hint.
    return [{"id": c.id, "exchange": c.exchange, "label": c.label, "purpose": c.purpose, "key_hint": c.key_hint,
             "created_at": c.created_at, "rotated_at": c.rotated_at} for c in rows]


@router.post("/credentials")
async def add_credential(body: CredentialBody, request: Request, session: AsyncSession = Depends(get_session),
                         user: User = Depends(require_admin)):
    await step_up(session, user, body.totp)
    try:
        cred = ExchangeCredential(
            exchange=body.exchange, label=body.label, purpose=body.purpose,
            api_key_enc=crypto.encrypt(body.api_key), secret_enc=crypto.encrypt(body.secret),
            passphrase_enc=crypto.encrypt(body.passphrase) if body.passphrase else None,
            key_hint=body.api_key[-4:], created_at=now_ms(),
        )
    except crypto.MasterKeyMissing as exc:
        raise HTTPException(500, str(exc))
    session.add(cred)
    await session.commit()
    await audit(session, "credential_added", user.username, client_ip(request),
                exchange=body.exchange, purpose=body.purpose, key_hint=cred.key_hint)
    return {"id": cred.id, "key_hint": cred.key_hint,
            "reminder": "Ensure this key has withdrawals DISABLED on the exchange and is IP-restricted to this server."}


@router.delete("/credentials/{cred_id}")
async def delete_credential(cred_id: int, body: StepUp, request: Request,
                            session: AsyncSession = Depends(get_session), user: User = Depends(require_admin)):
    await step_up(session, user, body.totp)
    cred = await session.get(ExchangeCredential, cred_id)
    if cred is None:
        raise HTTPException(404, "not found")
    await session.delete(cred)
    await session.commit()
    await audit(session, "credential_deleted", user.username, client_ip(request), id=cred_id)
    return {"ok": True}
