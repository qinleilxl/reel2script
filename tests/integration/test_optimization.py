"""Isolated optimization contracts; never call models or storage."""

import json
from conftest import headers, sign_in
from test_editing import seed
from sqlalchemy import select
from app.models import tables as t


def test_delta_is_small_replayable_and_matches_full_current(api):
    client, factory = api
    episode, script = seed(factory)
    csrf = sign_in(client)
    # A large evidence corpus must not be copied into each save response/ledger.
    with factory() as db:
        row = db.get(t.CurrentScript, script.version_id)
        data = dict(row.snapshot)
        data["warnings"] = ["synthetic context " * 5000]
        row.snapshot = data
        db.commit()
    before = client.get(f"/api/v1/episodes/{episode}/current-script").json()
    path = f"/api/v1/episodes/{episode}/segments/{script.segments[0].id}"
    body = {"expected_revision": script.revision, "text": "合成增量保存"}
    response = client.patch(path + "?response_mode=delta", json=body, headers=headers(csrf, "save-delta"))
    assert response.status_code == 200, response.text
    delta = response.json()
    assert delta["kind"] == "script_delta" and delta["base_revision"] == before["revision"]
    assert delta["revision"] == before["revision"] + 1 and "warnings" not in delta["changes"]
    full = client.get(f"/api/v1/episodes/{episode}/current-script").json()
    assert delta["changes"]["segments"][0] == full["segments"][0]
    assert len(response.content) < len(json.dumps(full).encode()) / 5
    replay = client.patch(path + "?response_mode=delta", json=body, headers=headers(csrf, "save-delta"))
    assert replay.json() == delta
    assert client.patch(path, json=body, headers=headers(csrf, "save-delta")).status_code == 409
    with factory() as db:
        record = db.scalar(select(t.Idempotency).where(t.Idempotency.key == "save-delta"))
        assert record.response == delta
        assert db.get(t.CurrentScript, script.version_id).revision == full["revision"]


def test_maintenance_expires_payload_without_repeating_edit_and_keeps_business_keys(api):
    from datetime import timedelta
    from app.workers.maintenance import maintain
    from app.config import Settings

    client, factory = api
    episode, script = seed(factory)
    csrf = sign_in(client)
    path = f"/api/v1/episodes/{episode}/segments/{script.segments[0].id}?response_mode=delta"
    body = {"expected_revision": script.revision, "text": "过期重放不可再写入"}
    result = client.patch(path, json=body, headers=headers(csrf, "edit-expiry"))
    assert result.status_code == 200
    with factory() as db:
        record = db.get(t.Idempotency, ("user-a", "edit-expiry"))
        record.expires_at = t.now() - timedelta(seconds=1)
        db.add(
            t.Idempotency(
                owner_id="user-a",
                key="billable-confirm",
                request_hash="original",
                response={"job_id": "kept"},
                status_code=200,
            )
        )
        db.add(t.LoginAttempt(identity_hash="old", created_at=t.now() - timedelta(days=2)))
        db.commit()
    assert client.patch(path, json=body, headers=headers(csrf, "edit-expiry")).status_code == 410
    with factory() as db:
        counts = maintain(db, Settings(_env_file=None))
        db.commit()
        assert counts["replay_payloads_redacted"] == 1 and counts["login_attempts"] == 1
        assert (
            db.get(t.Idempotency, ("user-a", "edit-expiry")).response["error"]["code"]
            == "IDEMPOTENCY_EXPIRED"
        )
        assert db.get(t.Idempotency, ("user-a", "billable-confirm")).response == {"job_id": "kept"}
        assert db.get(t.CurrentScript, script.version_id).revision == script.revision + 1


def test_budget_admission_settlement_unknown_and_owner_boundary(api):
    import pytest
    from decimal import Decimal
    from app.providers.budget import reserve, settle, mark_unknown
    from app.workers.runtime import Lease
    from app.config import Settings
    from app.errors import AppError

    client, factory = api
    episode, script = seed(factory)
    with factory() as db:
        run = db.get(t.AnalysisRun, script.run_id)
        run.state = "queued"
        run.config_json = {"max_model_cost_cny": 2}
        db.commit()
    lease = Lease(script.run_id, factory)
    assert lease.acquire()
    config = Settings(
        _env_file=None,
        model_budget_mode="enforce",
        omni_call_reservation_cny=1.5,
        owner_model_budget_cny=2,
        price_version="synthetic-prices",
        model_unit_prices={"qwen3.8-omni-flash": {"seconds": 0.01}},
    )
    first = reserve(lease, "first", config)
    with pytest.raises(AppError, match="BUDGET_EXCEEDED"):
        reserve(lease, "second", config)
    with factory() as db:
        settle(db, first, Decimal("0.25"))
        db.commit()
    second = reserve(lease, "second", config)
    mark_unknown(lease, second)
    with pytest.raises(AppError, match="BUDGET_UNKNOWN"):
        reserve(lease, "third", config)
    csrf = sign_in(client)
    view = client.get("/api/v1/operations/status").json()
    assert view["budget"]["estimated_spent_cny"] == "0.250000" and view["budget"]["unknown_calls"] == 1
    sign_in(client, "b")
    assert client.get("/api/v1/operations/status").json()["budget"]["unknown_calls"] == 0
    assert (
        client.post(
            f"/api/v1/budget-reservations/{second}/reconcile",
            json={"amount_cny": "0.5", "note": "供应商账单核对的合成测试"},
            headers=headers(sign_in(client, "b")),
        ).status_code
        == 404
    )
    csrf = sign_in(client)
    assert (
        client.post(
            f"/api/v1/budget-reservations/{second}/reconcile",
            json={"amount_cny": "0.5", "note": "供应商账单核对的合成测试"},
            headers=headers(csrf),
        ).status_code
        == 200
    )
    config.omni_call_reservation_cny = 1.0
    assert reserve(lease, "third", config)


def test_project_pagination_filters_in_sql_and_remains_owner_scoped(api):
    from sqlalchemy import event

    client, factory = api
    sign_in(client)
    with factory() as db:
        db.add_all([t.Project(owner_id="user-a", name=f"合成项目{i:03}", genre="测试") for i in range(75)])
        db.add(t.Project(owner_id="user-a", name="字面百分号%项目", genre="其他"))
        db.add(t.Project(owner_id="user-b", name="另一账户项目", genre="私有类型"))
        db.commit()
    statements = []
    engine = factory.kw["bind"]

    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        result = client.get("/api/v1/project-summaries?page=2&page_size=7").json()
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert len(result["items"]) == 7 and result["total"] == 76 and result["stats"]["total"] == 76
    assert "私有类型" not in result["genres"]
    assert any("LIMIT" in statement.upper() and "OFFSET" in statement.upper() for statement in statements)
    assert client.get("/api/v1/project-summaries?search=%25").json()["total"] == 1
    assert client.get("/api/v1/project-summaries?status=completed").json()["items"] == []


def test_budget_blocks_before_provider_and_retains_unknown_failure(api):
    import pytest
    from app.config import Settings
    from app.workers.runtime import Lease
    from app.pipelines.analysis import provider_call
    from app.errors import AppError

    _, factory = api
    episode, script = seed(factory)
    with factory() as db:
        run = db.get(t.AnalysisRun, script.run_id)
        run.state = "queued"
        db.commit()
    lease = Lease(script.run_id, factory)
    assert lease.acquire()
    calls = []

    def fail():
        calls.append(True)
        raise AppError("SYNTHETIC_TIMEOUT", "合成测试超时", 503)

    with pytest.raises(AppError, match="BUDGET_UNCONFIGURED"):
        provider_call(lease, "model", fail, None, Settings(_env_file=None, model_budget_mode="enforce"))
    assert not calls
    with pytest.raises(AppError, match="SYNTHETIC_TIMEOUT"):
        provider_call(lease, "model", fail, None, Settings(_env_file=None))
    assert len(calls) == 1
    with factory() as db:
        ticket = db.scalar(select(t.ModelBudgetReservation))
        assert ticket.state == "unknown"
        assert db.scalar(select(t.ModelUsage)).budget_reservation_id == ticket.id


def test_abandoned_call_remains_unknown_until_explicit_reconciliation(api):
    from app.config import Settings
    from app.providers.budget import reserve
    from app.workers.runtime import Lease
    from app.workers.maintenance import maintain

    client, factory = api
    episode, script = seed(factory)
    with factory() as db:
        run = db.get(t.AnalysisRun, script.run_id)
        run.state = "queued"
        db.commit()
    lease = Lease(script.run_id, factory)
    assert lease.acquire()
    ticket = reserve(lease, "synthetic-call", Settings(_env_file=None, omni_call_reservation_cny=1))
    with factory() as db:
        run = db.get(t.AnalysisRun, script.run_id)
        run.lease_owner = "replacement"
        db.commit()
        assert maintain(db, Settings(_env_file=None))["uncertain_model_calls"] == 1
        db.commit()
        assert db.get(t.ModelBudgetReservation, ticket).reserved_cny == 1
        assert db.get(t.ModelBudgetReservation, ticket).state == "unknown"
    csrf = sign_in(client)
    assert client.get("/api/v1/budget-reservations").json()["items"][0]["id"] == ticket
    assert (
        client.post(
            f"/api/v1/budget-reservations/{ticket}/reconcile",
            json={"amount_cny": "0", "note": "合成账单已核对确认未计费"},
            headers=headers(csrf),
        ).status_code
        == 200
    )


def test_legacy_unknown_usage_can_be_reconciled_once_without_double_count(api):
    client, factory = api
    episode, script = seed(factory)
    with factory() as db:
        usage = t.ModelUsage(
            run_id=script.run_id, stage_key="legacy", provider="synthetic", model="synthetic", elapsed_ms=1
        )
        db.add(usage)
        db.commit()
        usage_id = usage.id
    csrf = sign_in(client)
    rows = client.get("/api/v1/budget-reservations").json()
    assert rows["items"][0]["source"] == "legacy_usage"
    body = {"amount_cny": "1.125", "note": "合成历史账单核对记录不代表真实计费"}
    assert (
        client.post(
            f"/api/v1/model-usages/{usage_id}/reconcile", json=body, headers=headers(csrf, "legacy-bill")
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/model-usages/{usage_id}/reconcile", json=body, headers=headers(csrf, "legacy-bill")
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/model-usages/{usage_id}/reconcile", json=body, headers=headers(csrf, "new-bill")
        ).status_code
        == 409
    )
    budget = client.get("/api/v1/operations/status").json()["budget"]
    assert budget["unknown_calls"] == 0 and budget["estimated_spent_cny"] == "1.125000"


def test_request_telemetry_uses_route_template_and_never_query_content(api, caplog):
    import app.main as main

    client, _ = api
    main.log.addHandler(caplog.handler)
    try:
        response = client.get("/health/live?private_test_text=never-log-this-value")
    finally:
        main.log.removeHandler(caplog.handler)
    assert response.status_code == 200
    lines = "\n".join(record.getMessage() for record in caplog.records if record.name == "reel2script")
    assert "route=/health/live" in lines
    assert "elapsed_ms=" in lines and response.headers["X-Request-ID"] in lines
    assert "never-log-this-value" not in lines and "private_test_text" not in lines
