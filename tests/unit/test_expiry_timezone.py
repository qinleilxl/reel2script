from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.auth import service
from app.errors import AppError


@pytest.mark.parametrize("database_offset", [None, 0, 8, -7])
@pytest.mark.parametrize("remaining_seconds", [-1, 1])
def test_session_expiry_uses_the_instant_not_database_wall_time(
    monkeypatch, database_offset, remaining_seconds
):
    clock = datetime(2026, 10, 20, 6, tzinfo=timezone.utc)
    expiration = clock + timedelta(seconds=remaining_seconds)
    expiration = (
        expiration.replace(tzinfo=None)
        if database_offset is None
        else expiration.astimezone(timezone(timedelta(hours=database_offset)))
    )
    session = SimpleNamespace(user_id="test-owner", expires_at=expiration)
    user = SimpleNamespace(id="test-owner", active=True)
    db = SimpleNamespace(scalar=lambda _: session, get=lambda *_: user)
    monkeypatch.setattr(service, "now", lambda: clock)
    if remaining_seconds < 0:
        with pytest.raises(AppError) as rejected:
            service.authenticate(db, "synthetic-session-token")
        assert rejected.value.code == "UNAUTHENTICATED"
    else:
        assert service.authenticate(db, "synthetic-session-token") == (user, session)
