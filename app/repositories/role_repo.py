from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Permission, Role, RolePermission


def get_by_name(db: Session, name: str) -> Role | None:
    return db.scalars(select(Role).where(Role.name == name)).first()


def get_by_names(db: Session, names: list[str]) -> list[Role]:
    return list(db.scalars(select(Role).where(Role.name.in_(names))))


def list_role_permissions(db: Session) -> list[tuple[str, str | None, str | None]]:
    """One row per (role, permission). A role with no permissions appears once, with code None."""
    stmt = (
        select(Role.name, Role.description, Permission.code)
        .outerjoin(RolePermission, RolePermission.role_id == Role.id)
        .outerjoin(Permission, Permission.id == RolePermission.permission_id)
        .order_by(Role.name, Permission.code)
    )
    return [tuple(row) for row in db.execute(stmt)]
