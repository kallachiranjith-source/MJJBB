"""Authentication: Argon2id passwords + mandatory TOTP, JWT session cookie, lockout,
step-up re-authentication for sensitive actions, role checks and optional IP allowlist."""
from __future__ import annotations

import ipaddress
import secrets
import time

import jwt
import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, VerifyMismatchError
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db.models import AuditLog, User
from app.db.session import get_session
from app.security import crypto

COOKIE = "ll_session"
_ph = PasswordHasher()  # Argon2id with library-recommended parameters
_DUMMY_HASH = _ph.hash(secrets.token_hex(16))


def hash_password(pw: str) -> str:
    if len(pw) < 12:
        raise ValueError("password must be at least 12 characters")
    return _ph.hash(pw)


def verify_password(pw_hash: str, pw: str) -> bool:
    try:
        return _ph.verify(pw_hash, pw)
    except (VerifyMismatchError, VerificationError):
        return False


def new_totp_secret() -> str:
    return pyotp.random_base32()


def verify_totp(user: User, code: str) -> bool:
    """Verify a TOTP code with ±1 step tolerance and replay protection."""
    if not code or not code.isdigit() or len(code) != 6:
        return False
    totp = pyotp.TOTP(crypto.decrypt(user.totp_secret_enc))
    now = time.time()
    for drift in (-1, 0, 1):
        t = now + drift * totp.interval
        step = int(t // totp.interval)
        if step > (user.last_totp_step or 0) and secrets.compare_digest(totp.at(t), code):
            user.last_totp_step = step
            return True
    return False


def _jwt_secret(settings: Settings) -> str:
    s = settings.jwt_secret.get_secret_value()
    if len(s) < 32:
        raise HTTPException(500, "server misconfigured: LL_JWT_SECRET must be >= 32 chars")
    return s


def issue_session(settings: Settings, user: User) -> str:
    now = int(time.time())
    payload = {"sub": user.username, "role": user.role, "iat": now, "exp": now + settings.session_minutes * 60,
               "jti": secrets.token_hex(8)}
    return jwt.encode(payload, _jwt_secret(settings), algorithm="HS256")


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def check_ip_allowlist(request: Request, settings: Settings = Depends(get_settings)) -> None:
    allow = settings.allowlist
    if not allow:
        return
    ip = ipaddress.ip_address(client_ip(request)) if client_ip(request) != "unknown" else None
    if ip is None or not any(ip in ipaddress.ip_network(n, strict=False) for n in allow):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "IP not allowed")


async def current_user(
    request: Request,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
    _: None = Depends(check_ip_allowlist),
) -> User:
    token = request.cookies.get(COOKIE)
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not authenticated")
    try:
        payload = jwt.decode(token, _jwt_secret(settings), algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "session invalid or expired")
    user = (await session.execute(select(User).where(User.username == payload["sub"]))).scalar_one_or_none()
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "unknown user")
    return user


async def require_admin(user: User = Depends(current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "admin role required")
    return user


async def step_up(session: AsyncSession, user: User, totp_code: str | None) -> None:
    """Sensitive actions require a fresh TOTP code in the request, on top of the session."""
    if not totp_code or not verify_totp(user, totp_code):
        await session.commit()  # persist replay counter even on failure paths
        raise HTTPException(status.HTTP_403_FORBIDDEN, "valid authenticator code required for this action")
    await session.commit()


async def audit(session: AsyncSession, action: str, username: str | None, ip: str | None, **detail) -> None:
    session.add(AuditLog(ts=int(time.time() * 1000), username=username, action=action, ip=ip, detail=detail))
    await session.commit()


async def authenticate(
    session: AsyncSession, settings: Settings, username: str, password: str, totp_code: str
) -> User:
    user = (await session.execute(select(User).where(User.username == username))).scalar_one_or_none()
    now = int(time.time() * 1000)
    if user is None:
        verify_password(_DUMMY_HASH, password)  # equalise timing
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid credentials")
    if user.locked_until and now < user.locked_until:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "account temporarily locked")
    ok = verify_password(user.password_hash, password) and verify_totp(user, totp_code)
    if not ok:
        user.failed_attempts = (user.failed_attempts or 0) + 1
        if user.failed_attempts >= settings.login_max_attempts:
            user.locked_until = now + settings.login_lockout_minutes * 60_000
            user.failed_attempts = 0
        await session.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid credentials")
    user.failed_attempts = 0
    user.locked_until = 0
    if _ph.check_needs_rehash(user.password_hash):
        user.password_hash = _ph.hash(password)
    await session.commit()
    return user
