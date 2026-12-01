import os

import pytest
from cryptography.fernet import Fernet

os.environ.setdefault("LL_MASTER_KEYS", Fernet.generate_key().decode())
os.environ.setdefault("LL_JWT_SECRET", "test-secret-" + "x" * 40)
os.environ.setdefault("LL_RUN_COLLECTOR", "false")
os.environ.setdefault("LL_COOKIE_SECURE", "false")


@pytest.fixture
async def db(tmp_path, monkeypatch):
    """Fresh SQLite database per test."""
    from app.config import get_settings
    from app.db import session as dbs

    monkeypatch.setenv("LL_DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path}/test.db")
    get_settings.cache_clear()
    await dbs.dispose()
    await dbs.init_db()
    yield dbs.sessionmaker()
    await dbs.dispose()
    get_settings.cache_clear()
