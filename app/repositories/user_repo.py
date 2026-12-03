from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import Permission, Role, RolePermission, User, UserRole


def get_by_email(db: Session, email: str) -> User | None:
    return db.scalars(select(User).where(User.email == email)).first()


def get_by_id(db: Session, user_id: int) -> User | None:
    return db.get(User, user_id)


def add_user(db: Session, user: User) -> User:
    db.add(user)
    db.flush()
    return user


def add_user_role(db: Session, user_id: int, role_id: int) -> None:
    db.add(UserRole(user_id=user_id, role_id=role_id))


def get_role_names(db: Session, user_id: int) -> list[str]:
    stmt = (
        select(Role.name)
        .join(UserRole, UserRole.role_id == Role.id)
        .where(UserRole.user_id == user_id)
        .order_by(Role.name)
    )
    return list(db.scalars(stmt))


def get_permission_codes(db: Session, user_id: int) -> list[str]:
    stmt = (
        select(Permission.code)
        .join(RolePermission, RolePermission.permission_id == Permission.id)
        .join(UserRole, UserRole.role_id == RolePermission.role_id)
        .where(UserRole.user_id == user_id)
        .distinct()
        .order_by(Permission.code)
    )
    return list(db.scalars(stmt))


def list_users(db: Session) -> list[User]:
    return list(db.scalars(select(User).order_by(User.id)))


def list_users_in_department(db: Session, department_id: int) -> list[User]:
    stmt = select(User).where(User.department_id == department_id).order_by(User.id)
    return list(db.scalars(stmt))


def set_user_roles(db: Session, user_id: int, role_ids: list[int]) -> None:
    """Replace ALL of a user's roles. The caller commits."""
    db.execute(delete(UserRole).where(UserRole.user_id == user_id))
    db.add_all([UserRole(user_id=user_id, role_id=role_id) for role_id in role_ids])
