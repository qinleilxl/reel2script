"""Run ONLY against an explicitly named disposable PostgreSQL database."""

import os
import sys
from pathlib import Path
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker
from fastapi.testclient import TestClient
from app.models import tables as t
from app.auth.service import hasher
from app.config import settings

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "integration"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from support import headers as headers, sign_in as sign_in  # noqa: E402


@pytest.fixture
def pgapi(monkeypatch):
    dsn = os.environ.get("R2S_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Set R2S_TEST_POSTGRES_DSN to an isolated r2s_test_* database")
    url = make_url(dsn)
    assert url.drivername.startswith("postgresql") and url.database.startswith("r2s_test_"), (
        "Refusing a non-test database"
    )
    engine = create_engine(url, pool_size=10, max_overflow=5)
    with engine.begin() as db:
        names = ",".join('"' + table.name + '"' for table in t.Base.metadata.sorted_tables)
        db.execute(text("TRUNCATE " + names + " CASCADE"))
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory() as db:
        db.add_all(
            [
                t.User(id="user-a", email="a@test.invalid", password_hash=hasher.hash("test-password-123")),
                t.User(id="user-b", email="b@test.invalid", password_hash=hasher.hash("test-password-123")),
            ]
        )
        db.commit()
    import app.main as main

    monkeypatch.setattr(main, "session_factory", lambda: factory)
    monkeypatch.setenv("DASHSCOPE_API_KEY", "synthetic-pg-contract-only")
    monkeypatch.setenv("DASHSCOPE_BASE_URL", "https://model.test.invalid/compatible-mode/v1")
    settings.cache_clear()
    with TestClient(main.create_app()) as client:
        yield client, factory
    engine.dispose()
