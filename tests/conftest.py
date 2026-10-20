import os
import pytest

os.environ["DATABASE_URL"] = "sqlite://"
os.environ["SESSION_SECRET"] = "synthetic-tests-only-not-a-real-secret-1234"
os.environ["APP_ENV"] = "development"
os.environ["PUBLIC_WEB_ORIGIN"] = "http://localhost:5173"
os.environ["DASHSCOPE_API_KEY"] = ""
os.environ["DASHSCOPE_BASE_URL"] = ""

# Never load a developer's real env file into offline tests.
from app.config import Settings  # noqa: E402

Settings.model_config = {**Settings.model_config, "env_file": None}


@pytest.fixture(autouse=True)
def no_external_connections(monkeypatch):
    import socket

    def reject_connection(*args, **kwargs):
        raise AssertionError("Offline tests must not establish network connections")

    monkeypatch.setattr(socket.socket, "connect", reject_connection)
    monkeypatch.setattr(socket.socket, "connect_ex", reject_connection)


@pytest.fixture
def api(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from fastapi.testclient import TestClient
    from app.models.tables import Base, User
    from app.auth.service import hasher
    from app.config import settings
    import app.main as main

    # Queue contract tests validate configured admission, but never execute providers.
    monkeypatch.setenv("DASHSCOPE_API_KEY", "synthetic-contract-only")
    monkeypatch.setenv("DASHSCOPE_BASE_URL", "https://model.test.invalid/compatible-mode/v1")
    settings.cache_clear()
    engine = create_engine(f"sqlite:///{tmp_path}/test.db", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)  # isolated test DB only; production uses Alembic
    factory = sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(main, "session_factory", lambda: factory)
    with factory() as db:
        db.add_all(
            [
                User(id="user-a", email="a@test.invalid", password_hash=hasher.hash("test-password-123")),
                User(id="user-b", email="b@test.invalid", password_hash=hasher.hash("test-password-123")),
            ]
        )
        db.commit()
    with TestClient(main.create_app()) as client:
        yield client, factory
    engine.dispose()


def sign_in(client, who="a"):
    response = client.post(
        "/api/v1/auth/login",
        json={"email": f"{who}@test.invalid", "password": "test-password-123"},
        headers={"Origin": "http://localhost:5173", "Idempotency-Key": "login"},
    )
    assert response.status_code == 200, response.text
    return response.json()["csrf_token"]


def headers(csrf, key=None):
    from uuid import uuid4

    return {"Origin": "http://localhost:5173", "X-CSRF-Token": csrf, "Idempotency-Key": key or str(uuid4())}
