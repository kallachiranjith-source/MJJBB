"""End-to-end API tests: auth, step-up, persisted risk state. Exchange collection is disabled."""
import pyotp
import pytest
from httpx import ASGITransport, AsyncClient

from app.db.models import User
from app.risk import service
from app.risk.engine import HaltKind
from app.security import crypto
from app.security.auth import hash_password
from app.timeframes import now_ms

PW = "correct horse battery staple"


@pytest.fixture
async def client(db, monkeypatch):
    from app.security import ratelimit

    ratelimit.login_limiter.hits.clear()
    secret = pyotp.random_base32()
    async with db() as s:
        s.add(User(username="admin", password_hash=hash_password(PW), totp_secret_enc=crypto.encrypt(secret),
                   role="admin", created_at=now_ms()))
        s.add(User(username="viewer", password_hash=hash_password(PW), totp_secret_enc=crypto.encrypt(secret),
                   role="viewer", created_at=now_ms()))
        await s.commit()
    from app.main import create_app

    app = create_app()
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            c.totp = pyotp.TOTP(secret)
            yield c


async def login(c, user="admin", code=None):
    return await c.post("/api/auth/login", json={"username": user, "password": PW, "totp": code or c.totp.now()})


async def test_requires_auth(client):
    assert (await client.get("/api/market/tickers")).status_code == 401
    assert (await client.get("/api/risk/status")).status_code == 401
    assert (await client.get("/health")).status_code == 200


async def test_login_needs_password_and_totp(client):
    r = await client.post("/api/auth/login", json={"username": "admin", "password": PW, "totp": "000000"})
    assert r.status_code == 401
    r = await client.post("/api/auth/login", json={"username": "admin", "password": "wrong" * 3, "totp": client.totp.now()})
    assert r.status_code == 401
    r = await login(client)
    assert r.status_code == 200
    assert "httponly" in r.headers["set-cookie"].lower()
    assert (await client.get("/api/market/tickers")).status_code == 200


async def test_totp_code_cannot_be_replayed(client):
    code = client.totp.now()
    assert (await login(client, code=code)).status_code == 200
    client.cookies.clear()
    assert (await login(client, code=code)).status_code == 401


async def test_lockout_after_failed_attempts(client):
    for _ in range(5):
        await client.post("/api/auth/login", json={"username": "admin", "password": "x" * 12, "totp": "123456"})
    r = await login(client)
    assert r.status_code == 429


async def test_kill_switch_engage_free_release_needs_step_up(client, db):
    await login(client)
    r = await client.post("/api/risk/kill-switch/engage")
    assert r.status_code == 200 and r.json()["kill_switch"] is True
    # release without a fresh code is refused
    r = await client.post("/api/risk/kill-switch/release", json={"totp": "000000"})
    assert r.status_code == 403
    async with db() as s:
        assert (await service.load(s)).kill_switch is True


async def test_viewer_cannot_change_risk(client):
    await login(client, user="viewer")
    assert (await client.post("/api/risk/kill-switch/engage")).status_code == 403
    assert (await client.get("/api/risk/status")).status_code == 200


async def test_live_mode_cannot_be_enabled(db):
    async with db() as s:
        with pytest.raises(ValueError):
            await service.set_mode(s, "live")


async def test_limits_over_ceiling_rejected(db):
    async with db() as s:
        with pytest.raises(ValueError):
            await service.update_limits(s, {"risk_per_trade_pct": 5})
        st = await service.update_limits(s, {"risk_per_trade_pct": 0.25})
        assert st.limits["risk_per_trade_pct"] == 0.25


async def test_halts_persist_and_manual_halts_are_not_downgraded(db):
    async with db() as s:
        await service.halt(s, HaltKind.MAX_DRAWDOWN, "dd 10%")
    async with db() as s:  # "restart"
        st = await service.load(s)
        assert st.halted and st.halt_until is None
        st = await service.halt(s, HaltKind.DAILY_LOSS, "daily")
        assert st.halt_kind == "max_drawdown" and st.halt_until is None


async def test_timed_halt_expires(db):
    async with db() as s:
        st = await service.halt(s, HaltKind.DAILY_LOSS, "daily")
        assert st.halt_until is not None
        st.halt_until = now_ms() - 1
        await s.commit()
    async with db() as s:
        assert (await service.load(s)).halted is False


async def test_kill_switch_forces_mode_off(db):
    async with db() as s:
        await service.set_mode(s, "paper")
        st = await service.set_kill_switch(s, True)
        assert st.trading_mode == "off"
        with pytest.raises(ValueError):
            await service.set_mode(s, "paper")


def test_credentials_encrypted_roundtrip():
    tok = crypto.encrypt("api-secret-value")
    assert "api-secret-value" not in tok
    assert crypto.decrypt(tok) == "api-secret-value"
