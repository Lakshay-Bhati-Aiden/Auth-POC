import pytest
from sqlalchemy import delete, select

from app.models import Permission, Role, RolePermission, UserRole


@pytest.fixture
def org(make_user):
    """A small company. Returns each person's user id."""
    return {
        "admin": make_user("admin@example.com", role="admin"),
        "ravi": make_user("ravi@example.com", role="manager", dept="Engineering"),
        "neha": make_user("neha@example.com", dept="Engineering"),
        "sara": make_user("sara@example.com", dept="Sales"),
    }


# ---------------------------------------------------------------- permission check + scope
def test_employee_cannot_list_users_or_roles(client, org, login):
    headers = login("neha@example.com")
    assert client.get("/api/users", headers=headers).status_code == 403
    assert client.get("/api/roles", headers=headers).status_code == 403


def test_manager_sees_only_own_department(client, org, login):
    res = client.get("/api/users", headers=login("ravi@example.com"))
    assert {u["email"] for u in res.json()} == {"ravi@example.com", "neha@example.com"}


def test_out_of_scope_user_looks_exactly_like_a_missing_user(client, org, login):
    headers = login("ravi@example.com")
    other_dept = client.get(f"/api/users/{org['sara']}", headers=headers)
    missing = client.get("/api/users/999999", headers=headers)
    assert other_dept.status_code == missing.status_code == 404
    assert other_dept.json() == missing.json()


def test_admin_sees_everyone(client, org, login):
    assert len(client.get("/api/users", headers=login("admin@example.com")).json()) == 4


# ---------------------------------------------------------------- field rules + mass assignment
def test_manager_field_rules(client, org, login):
    headers = login("ravi@example.com")
    url = f"/api/users/{org['neha']}"
    assert client.patch(url, json={"job_title": "Senior Engineer"}, headers=headers).status_code == 200
    res = client.patch(url, json={"is_active": False}, headers=headers)
    assert res.status_code == 403 and "is_active" in res.json()["detail"]


def test_nobody_edits_themselves_through_the_users_endpoint(client, org, login):
    res = client.patch(f"/api/users/{org['admin']}", json={"is_active": False},
                       headers=login("admin@example.com"))
    assert res.status_code == 403  # an admin can't lock themselves out


def test_profile_update_blocks_mass_assignment(client, org, login):
    headers = login("neha@example.com")
    assert client.patch("/api/me", json={"is_active": False}, headers=headers).status_code == 422
    assert client.patch("/api/me", json={"department_id": 2}, headers=headers).status_code == 422
    res = client.patch("/api/me", json={"phone": "+91 98765 43210"}, headers=headers)
    assert res.status_code == 200 and res.json()["phone"] == "+91 98765 43210"


# ---------------------------------------------------------------- roles
def test_role_change_applies_to_an_existing_token(client, org, login):
    neha = login("neha@example.com")                       # token issued while she's an employee
    admin = login("admin@example.com")
    res = client.put(f"/api/users/{org['neha']}/roles", json={"roles": ["manager"]}, headers=admin)
    assert res.status_code == 200
    me = client.get("/api/me", headers=neha).json()        # the SAME old token…
    assert "users:read:dept" in me["permissions"]          # …already has the new permissions


def test_admin_cannot_change_own_roles_or_assign_unknown_ones(client, org, login):
    admin = login("admin@example.com")
    own = client.put(f"/api/users/{org['admin']}/roles", json={"roles": ["employee"]}, headers=admin)
    unknown = client.put(f"/api/users/{org['sara']}/roles", json={"roles": ["superuser"]}, headers=admin)
    assert own.status_code == 403
    assert unknown.status_code == 400


# ---------------------------------------------------------------- privilege escalation
@pytest.fixture
def hr_role(db):
    """A temporary role that may create users but NOT manage roles."""
    role = Role(name="hr_test", description="test only")
    db.add(role)
    db.flush()
    perm_id = db.scalar(select(Permission.id).where(Permission.code == "users:create"))
    db.add(RolePermission(role_id=role.id, permission_id=perm_id))
    db.commit()
    yield role.name
    db.execute(delete(UserRole).where(UserRole.role_id == role.id))  # user_roles → roles is RESTRICT
    db.execute(delete(Role).where(Role.id == role.id))               # role_permissions go via CASCADE
    db.commit()


def test_users_create_cannot_be_used_to_make_an_admin(client, make_user, login, hr_role):
    make_user("hr@example.com", role=hr_role)
    headers = login("hr@example.com")
    new = {"email": "x@example.com", "full_name": "X", "password": "Correct-Horse-42!"}
    assert client.post("/api/users", json={**new, "roles": ["admin"]}, headers=headers).status_code == 403
    assert client.post("/api/users", json=new, headers=headers).status_code == 201  # a plain employee is fine
