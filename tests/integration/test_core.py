from conftest import sign_in, headers


def test_project_episode_and_user_isolation(api):
    client, _ = api
    assert client.get("/health/live").status_code == 200
    assert client.get("/api/v1/projects").status_code == 401
    csrf = sign_in(client)
    body = {"name": "合成隔离测试"}
    created = client.post("/api/v1/projects", json=body, headers=headers(csrf, "project"))
    assert created.status_code == 201, created.text
    project = created.json()["id"]
    assert (
        client.post("/api/v1/projects", json=body, headers=headers(csrf, "project")).json()["id"] == project
    )
    assert len(client.get("/api/v1/projects").json()) == 1
    assert (
        client.post(
            "/api/v1/projects", json={**body, "name": "other"}, headers=headers(csrf, "project")
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/v1/projects/{project}/episodes", json={"episode_no": 1}, headers=headers(csrf)
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/projects/{project}/episodes", json={"episode_no": 1}, headers=headers(csrf)
        ).status_code
        == 409
    )
    sign_in(client, "b")
    assert client.get(f"/api/v1/projects/{project}").status_code == 404
    assert client.get(f"/api/v1/projects/{project}/episodes").status_code == 404
    assert client.get("/api/v1/projects").json() == []


def test_csrf_and_no_public_registration(api):
    client, _ = api
    csrf = sign_in(client)
    assert (
        client.post("/api/v1/projects", json={}, headers={"Origin": "http://localhost:5173"}).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/projects", json={}, headers={**headers(csrf), "Origin": "https://evil.invalid"}
        ).status_code
        == 403
    )
    assert client.post("/api/v1/auth/register", json={}, headers=headers(csrf)).status_code == 404
