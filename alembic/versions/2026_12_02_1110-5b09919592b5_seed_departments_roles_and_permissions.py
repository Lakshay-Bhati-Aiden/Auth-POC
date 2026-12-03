"""seed departments roles and permissions

Revision ID: 5b09919592b5
Revises: 877318c56a87
Create Date: 2026-12-02 11:10:38.606750

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '5b09919592b5'
down_revision: Union[str, Sequence[str], None] = '877318c56a87'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# The seed data is written out here on purpose, not imported from app/.
# A migration is a snapshot in time: even if app code changes later,
# this file must still produce exactly the same rows.
DEPARTMENTS = ["Engineering", "Sales", "Human Resources"]

ROLES = [
    ("admin", "Full access: manage users, roles and permissions"),
    ("manager", "View people in own department and edit their job titles"),
    ("employee", "View and edit own profile"),
]

PERMISSIONS = [
    ("profile:update", "Edit own phone number"),
    ("users:read:dept", "List users in own department"),
    ("users:update:dept", "Edit job title of users in own department"),
    ("users:read:all", "List every user"),
    ("users:update:all", "Edit any field of any user, including is_active"),
    ("users:create", "Create user accounts"),
    ("roles:manage", "View roles, change role permissions, assign roles"),
]

ROLE_PERMISSIONS = {
    "employee": ["profile:update"],
    "manager": ["profile:update", "users:read:dept", "users:update:dept"],
    "admin": ["profile:update", "users:read:all", "users:update:all", "users:create", "roles:manage"],
}

# Lightweight descriptions of only the columns this migration touches.
departments = sa.table("departments", sa.column("name", sa.String))
roles = sa.table("roles", sa.column("name", sa.String), sa.column("description", sa.String))
permissions = sa.table("permissions", sa.column("code", sa.String), sa.column("description", sa.String))


def upgrade() -> None:
    """Insert the starting data."""
    op.bulk_insert(departments, [{"name": name} for name in DEPARTMENTS])
    op.bulk_insert(roles, [{"name": name, "description": desc} for name, desc in ROLES])
    op.bulk_insert(permissions, [{"code": code, "description": desc} for code, desc in PERMISSIONS])

    # Link roles to permissions by NAME, never by guessed id numbers.
    link = sa.text(
        "INSERT INTO role_permissions (role_id, permission_id) "
        "SELECT r.id, p.id FROM roles r, permissions p "
        "WHERE r.name = :role AND p.code = :code"
    )
    conn = op.get_bind()
    for role, codes in ROLE_PERMISSIONS.items():
        for code in codes:
            conn.execute(link, {"role": role, "code": code})


def downgrade() -> None:
    """Remove exactly the rows that upgrade() added."""
    role_names = [name for name, _ in ROLES]
    codes = [code for code, _ in PERMISSIONS]
    conn = op.get_bind()
    conn.execute(
        sa.text("DELETE FROM role_permissions WHERE role_id IN (SELECT id FROM roles WHERE name = ANY(:names))"),
        {"names": role_names},
    )
    conn.execute(sa.text("DELETE FROM permissions WHERE code = ANY(:codes)"), {"codes": codes})
    conn.execute(sa.text("DELETE FROM roles WHERE name = ANY(:names)"), {"names": role_names})
    conn.execute(sa.text("DELETE FROM departments WHERE name = ANY(:names)"), {"names": DEPARTMENTS})
