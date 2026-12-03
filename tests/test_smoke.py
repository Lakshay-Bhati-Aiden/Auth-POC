PASSWORD = "Correct-Horse-42!"


def test_health(client):
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok", "database": "ok"}


def test_register_then_login_sets_refresh_cookie(client):
    res = client.post("/api/auth/register",
                      json={"email": "neha@example.com", "full_name": "Neha", "password": PASSWORD})
    assert res.status_code == 201
    assert "password_hash" not in res.json()          # the response_model allowlist works

    res = client.post("/api/auth/login", data={"username": "neha@example.com", "password": PASSWORD})
    assert res.status_code == 200
    assert res.json()["token_type"] == "bearer"
    assert "refresh_token" in client.cookies          # HttpOnly cookie was set
