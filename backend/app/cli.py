"""Operator CLI.

  python -m app.cli gen-master-key          # print a new Fernet key for LL_MASTER_KEYS
  python -m app.cli gen-jwt-secret          # print a random LL_JWT_SECRET
  python -m app.cli create-user NAME [--role admin|viewer]
  python -m app.cli rotate-secrets          # re-encrypt all secrets with the newest master key
  python -m app.cli check-exchanges         # verify which exchanges are reachable from THIS server
  python -m app.cli backfill                # run one historical backfill pass and exit
"""
from __future__ import annotations

import argparse
import asyncio
import getpass
import secrets
import sys

import pyotp
from sqlalchemy import select

from app.config import get_markets_config
from app.db.models import ExchangeCredential, User
from app.db.session import dispose, init_db, sessionmaker
from app.security import crypto
from app.security.auth import hash_password, new_totp_secret
from app.timeframes import now_ms


async def create_user(name: str, role: str) -> None:
    await init_db()
    pw = getpass.getpass("Password (min 12 chars): ")
    if pw != getpass.getpass("Repeat password: "):
        sys.exit("passwords do not match")
    secret = new_totp_secret()
    async with sessionmaker()() as s:
        if (await s.execute(select(User).where(User.username == name))).scalar_one_or_none():
            sys.exit("user exists")
        s.add(User(username=name, password_hash=hash_password(pw), totp_secret_enc=crypto.encrypt(secret),
                   role=role, created_at=now_ms()))
        await s.commit()
    uri = pyotp.TOTP(secret).provisioning_uri(name=name, issuer_name="Little Learning 2.0")
    print("\nAdd this to Google Authenticator (or any TOTP app). It is shown ONCE:\n")
    print(f"  secret: {secret}\n  uri:    {uri}\n")
    try:
        import qrcode  # optional

        qr = qrcode.QRCode()
        qr.add_data(uri)
        qr.print_ascii()
    except ImportError:
        pass
    await dispose()


async def rotate_secrets() -> None:
    await init_db()
    n = 0
    async with sessionmaker()() as s:
        for u in (await s.execute(select(User))).scalars():
            u.totp_secret_enc = crypto.rotate(u.totp_secret_enc)
            n += 1
        for c in (await s.execute(select(ExchangeCredential))).scalars():
            c.api_key_enc = crypto.rotate(c.api_key_enc)
            c.secret_enc = crypto.rotate(c.secret_enc)
            if c.passphrase_enc:
                c.passphrase_enc = crypto.rotate(c.passphrase_enc)
            c.rotated_at = now_ms()
            n += 1
        await s.commit()
    print(f"re-encrypted {n} record(s) with the newest master key; you may now remove old keys")
    await dispose()


async def check_exchanges() -> None:
    from app.marketdata.exchanges import ExchangeRegistry

    cfg = get_markets_config()
    reg = ExchangeRegistry(list(cfg.exchanges.values()))  # includes disabled ones
    await reg.initialise()
    for a in reg:
        if a.id in reg.errors:
            print(f"  {a.id:18s} UNAVAILABLE  {reg.errors[a.id]}")
            continue
        syms = a.cfg.symbols(cfg.assets)
        listed = [s for s in syms if a.has_symbol(s)]
        tfs = [t for t in cfg.timeframes if a.supports_timeframe(t)]
        print(f"  {a.id:18s} OK  clock_offset={a.clock.offset_ms}ms  symbols={listed}  native_tfs={tfs}")
    await reg.close()


async def backfill_once() -> None:
    from app.marketdata.exchanges import ExchangeRegistry
    from app.marketdata.history import HistoryManager

    await init_db()
    cfg = get_markets_config()
    reg = ExchangeRegistry(cfg.enabled_exchanges)
    await reg.initialise()
    hm = HistoryManager(cfg, reg)
    for a in reg:
        if not a.markets_loaded:
            continue
        for sym, tf, src in hm.plan(a):
            await hm.update_series(a, sym, tf, src)
            st = hm.status[(a.id, sym, tf)]
            print(f"  {a.id:18s} {sym:10s} {tf:4s} {src:14s} last_ts={st.last_ts} gaps={st.gaps_reported} err={st.last_error}")
    await reg.close()
    await dispose()


def main() -> None:
    p = argparse.ArgumentParser(prog="app.cli")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("gen-master-key")
    sub.add_parser("gen-jwt-secret")
    cu = sub.add_parser("create-user")
    cu.add_argument("name")
    cu.add_argument("--role", choices=["admin", "viewer"], default="admin")
    sub.add_parser("rotate-secrets")
    sub.add_parser("check-exchanges")
    sub.add_parser("backfill")
    args = p.parse_args()
    if args.cmd == "gen-master-key":
        print(crypto.generate_key())
    elif args.cmd == "gen-jwt-secret":
        print(secrets.token_urlsafe(48))
    elif args.cmd == "create-user":
        asyncio.run(create_user(args.name, args.role))
    elif args.cmd == "rotate-secrets":
        asyncio.run(rotate_secrets())
    elif args.cmd == "check-exchanges":
        asyncio.run(check_exchanges())
    elif args.cmd == "backfill":
        asyncio.run(backfill_once())


if __name__ == "__main__":
    main()
