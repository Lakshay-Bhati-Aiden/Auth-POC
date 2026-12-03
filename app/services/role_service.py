from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.principal import Principal
from app.models import Role
from app.repositories import role_repo, user_repo
from app.schemas.role import RoleOut, UserRolesOut, UserRolesUpdate


def resolve_roles(db: Session, names: list[str]) -> list[Role]:
    """Turn role names into Role rows, or 400 if any name doesn't exist."""
    roles = role_repo.get_by_names(db, names)
    unknown = sorted(set(names) - {role.name for role in roles})
    if unknown:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Unknown role(s): {', '.join(unknown)}")
    return roles


def list_roles(db: Session) -> list[RoleOut]:
    roles: dict[str, RoleOut] = {}
    for name, description, code in role_repo.list_role_permissions(db):
        role = roles.setdefault(name, RoleOut(name=name, description=description, permissions=[]))
        if code is not None:
            role.permissions.append(code)
    return list(roles.values())


def set_user_roles(db: Session, principal: Principal, user_id: int, data: UserRolesUpdate) -> UserRolesOut:
    target = user_repo.get_by_id(db, user_id)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    if target.id == principal.user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You cannot change your own roles")

    names = sorted(set(data.roles))  # remove duplicates like ["employee", "employee"]
    roles = resolve_roles(db, names)

    user_repo.set_user_roles(db, target.id, [role.id for role in roles])
    db.commit()
    return UserRolesOut(user_id=target.id, roles=names)
