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
