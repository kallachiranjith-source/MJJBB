"""Encryption at rest for secrets (exchange API keys, TOTP seeds).

Uses MultiFernet so keys can be rotated: put the new key first in LL_MASTER_KEYS, run
`python -m app.cli rotate-secrets`, then remove the old key.
"""
from __future__ import annotations

from functools import lru_cache

from cryptography.fernet import Fernet, MultiFernet

from app.config import get_settings


class MasterKeyMissing(RuntimeError):
    pass


@lru_cache
def _fernet() -> MultiFernet:
    raw = get_settings().master_keys.get_secret_value()
    keys = [k.strip() for k in raw.split(",") if k.strip()]
    if not keys:
        raise MasterKeyMissing("LL_MASTER_KEYS is not set; generate one with `python -m app.cli gen-master-key`")
    return MultiFernet([Fernet(k.encode()) for k in keys])


def encrypt(plaintext: str) -> str:
    return _fernet().encrypt(plaintext.encode()).decode()


def decrypt(token: str) -> str:
    return _fernet().decrypt(token.encode()).decode()


def rotate(token: str) -> str:
    return _fernet().rotate(token.encode()).decode()


def generate_key() -> str:
    return Fernet.generate_key().decode()


def reset_cache() -> None:
    _fernet.cache_clear()
