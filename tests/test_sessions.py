from fastapi.testclient import TestClient

from app.main import app
from app.models import User


def refresh_with(raw):
    """Send /refresh with exactly this token, the way curl or an attacker would (no browser cookies)."""
    with TestClient(app, base_url="http://127.0.0.1:8000") as other:
        return other.post("/api/auth/refresh", headers={"Cookie": f"refresh_token={raw}"})


def test_wrong_password_and_unknown_email_look_the_same(client, make_user):
    make_user("neha@example.com")
    wrong = client.post("/api/auth/login", data={"username": "neha@example.com", "password": "nope-nope-nope"})
    unknown = client.post("/api/auth/login", data={"username": "ghost@example.com", "password": "nope-nope-nope"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()  # no user enumeration


def test_me_requires_a_valid_token(client, make_user, login):
    make_user("neha@example.com")
    assert client.get("/api/me").status_code == 401
    assert client.get("/api/me", headers={"Authorization": "Bearer not-a-jwt"}).status_code == 401
    res = client.get("/api/me", headers=login("neha@example.com"))
    assert res.status_code == 200
    assert res.json()["roles"] == ["employee"]


def test_refresh_rotates_and_reuse_revokes_everything(client, make_user, login):
    make_user("neha@example.com")
    login("neha@example.com")
    stolen = client.cookies["refresh_token"]                 # an attacker copies the token

    assert client.post("/api/auth/refresh").status_code == 200
    assert client.cookies["refresh_token"] != stolen         # rotated: a new token every time

    res = refresh_with(stolen)                               # the attacker replays the old one
    assert res.status_code == 401 and "reuse" in res.json()["detail"]
    assert client.post("/api/auth/refresh").status_code == 401  # every session was revoked


def test_logout_revokes_token_and_clears_cookie(client, make_user, login):
    make_user("neha@example.com")
    login("neha@example.com")
    token = client.cookies["refresh_token"]
    assert client.post("/api/auth/logout").status_code == 204
    assert "refresh_token" not in client.cookies
    assert refresh_with(token).status_code == 401


def test_refresh_rejects_foreign_origin(client, make_user, login):
    make_user("neha@example.com")
    login("neha@example.com")
    assert client.post("/api/auth/refresh", headers={"Origin": "https://evil.example"}).status_code == 403


def test_deactivated_user_cannot_refresh(client, db, make_user, login):
    user_id = make_user("neha@example.com")
    login("neha@example.com")
    db.get(User, user_id).is_active = False
    db.commit()
    assert client.post("/api/auth/refresh").status_code == 401
