"""Shared test setup. Points the app at the TEST database BEFORE the app is imported."""
import os

from dotenv import dotenv_values

test_url = os.environ.get("TEST_DATABASE_URL") or dotenv_values(".env").get("TEST_DATABASE_URL")
if not test_url or "db_auth_test" not in test_url:
    raise RuntimeError("Set TEST_DATABASE_URL in .env to a separate database named db_auth_test")
os.environ["DATABASE_URL"] = test_url          # environment variables beat .env in pydantic-settings
os.environ["REFRESH_COOKIE_SECURE"] = "false"  # the test client talks plain http

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select, text  # noqa: E402

from app.core.security import hash_password  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Department, User  # noqa: E402
from app.repositories import role_repo, user_repo  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def migrated_db():
    """Build all tables + seed data in the test database, once per test run."""
    command.upgrade(Config("alembic.ini"), "head")


@pytest.fixture(autouse=True)
def clean_users():
    """Each test starts with no users. Departments, roles and permissions (seed data) stay."""
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE users RESTART IDENTITY CASCADE"))


@pytest.fixture
def client():
    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        yield c


@pytest.fixture
def db():
    with SessionLocal() as session:
        yield session


PASSWORD = "Correct-Horse-42!"


@pytest.fixture
def make_user(db):
    """make_user("ravi@example.com", role="manager", dept="Engineering") → the new user's id."""
    def _make(email, role="employee", dept=None, active=True):
        dept_id = db.scalar(select(Department.id).where(Department.name == dept)) if dept else None
        user = User(email=email, full_name=email.split("@")[0].title(),
                    password_hash=hash_password(PASSWORD), department_id=dept_id, is_active=active)
        user_repo.add_user(db, user)
        user_repo.add_user_role(db, user.id, role_repo.get_by_name(db, role).id)
        db.commit()
        return user.id
    return _make


@pytest.fixture
def login(client):
    """Log in through the real endpoint. Returns Bearer headers; the refresh cookie lands in client.cookies."""
    def _login(email):
        res = client.post("/api/auth/login", data={"username": email, "password": PASSWORD})
        assert res.status_code == 200, res.text
        return {"Authorization": f"Bearer {res.json()['access_token']}"}
    return _login
