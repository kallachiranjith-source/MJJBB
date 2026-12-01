from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db.models import AuditLog, User
from app.db.session import get_session
from app.security.auth import COOKIE, audit, authenticate, check_ip_allowlist, client_ip, current_user, issue_session, require_admin
from app.security.ratelimit import limit_login

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginBody(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=256)
    totp: str = Field(min_length=6, max_length=6)


@router.post("/login", dependencies=[Depends(limit_login), Depends(check_ip_allowlist)])
async def login(body: LoginBody, request: Request, response: Response,
                session: AsyncSession = Depends(get_session), settings: Settings = Depends(get_settings)):
    ip = client_ip(request)
    try:
        user = await authenticate(session, settings, body.username, body.password, body.totp)
    except Exception:
        await audit(session, "login_failed", body.username, ip)
        raise
    response.set_cookie(
        COOKIE, issue_session(settings, user), httponly=True, secure=settings.cookie_secure,
        samesite="strict", max_age=settings.session_minutes * 60, path="/",
    )
    await audit(session, "login", user.username, ip)
    return {"username": user.username, "role": user.role}


@router.post("/logout")
async def logout(response: Response):
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.get("/me")
async def me(user: User = Depends(current_user)):
    return {"username": user.username, "role": user.role}


@router.get("/audit")
async def audit_log(limit: int = 100, _: User = Depends(require_admin), session: AsyncSession = Depends(get_session)):
    rows = (await session.execute(select(AuditLog).order_by(desc(AuditLog.ts)).limit(min(limit, 500)))).scalars()
    return [{"ts": a.ts, "username": a.username, "action": a.action, "ip": a.ip, "detail": a.detail} for a in rows]
