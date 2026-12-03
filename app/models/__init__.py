"""All table models are imported here, so Alembic can see every table through Base.metadata.

Each new model gets one import line below.
"""

from app.models.department import Department
from app.models.permission import Permission
from app.models.refresh_token import RefreshToken
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.user import User
from app.models.user_identity import UserIdentity
from app.models.user_role import UserRole

__all__ = [
    "Department",
    "Permission",
    "RefreshToken",
    "Role",
    "RolePermission",
    "User",
    "UserIdentity",
    "UserRole",
]
