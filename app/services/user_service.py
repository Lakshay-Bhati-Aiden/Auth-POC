from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.principal import Principal
from app.core.security import hash_password
from app.models import User
from app.repositories import department_repo, user_repo
from app.schemas.user import MeOut, MeUpdate, UserCreate, UserOut, UserUpdate
from app.services import role_service
from app.services.auth_service import DEFAULT_ROLE


def build_me(db: Session, user: User) -> MeOut:
    return MeOut(
        **UserOut.model_validate(user).model_dump(),
        roles=user_repo.get_role_names(db, user.id),
        permissions=user_repo.get_permission_codes(db, user.id),
    )


def list_visible_users(db: Session, principal: Principal) -> list[User]:
    """Only the users this caller may see. Anything unexpected → nobody (fail closed)."""
    if principal.has_any("users:read:all"):
        return user_repo.list_users(db)

    dept_id = principal.user.department_id
    if principal.has_any("users:read:dept") and dept_id is not None:
        return user_repo.list_users_in_department(db, dept_id)

    return []


def can_see(principal: Principal, target: User) -> bool:
    """The single rule for 'may this caller see this user?'"""
    if principal.has_any("users:read:all"):
        return True
    dept_id = principal.user.department_id
    return (
        principal.has_any("users:read:dept")
        and dept_id is not None
        and target.department_id == dept_id
    )


def get_visible_user(db: Session, principal: Principal, user_id: int) -> User:
    target = user_repo.get_by_id(db, user_id)
    if target is None or not can_see(principal, target):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    return target


def update_me(db: Session, user: User, data: MeUpdate) -> MeOut:
    changes = data.model_dump(exclude_unset=True)  # only the fields the client actually sent
    if "full_name" in changes:
        user.full_name = changes["full_name"]
    if "phone" in changes:
        user.phone = changes["phone"]
    db.commit()
    return build_me(db, user)


# Field check: which fields each kind of editor may change on someone else.
ADMIN_FIELDS = frozenset({"full_name", "phone", "job_title", "department_id", "is_active"})
MANAGER_FIELDS = frozenset({"phone", "job_title"})


def editable_fields(principal: Principal, target: User) -> frozenset[str]:
    if principal.has_any("users:update:all"):
        return ADMIN_FIELDS
    dept_id = principal.user.department_id
    if principal.has_any("users:update:dept") and dept_id is not None and target.department_id == dept_id:
        return MANAGER_FIELDS
    return frozenset()


def update_user(db: Session, principal: Principal, user_id: int, data: UserUpdate) -> User:
    target = get_visible_user(db, principal, user_id)  # 404 if they can't see this user
    if target.id == principal.user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Use PATCH /api/me to edit your own profile")

    changes = data.model_dump(exclude_unset=True)
    allowed = editable_fields(principal, target)
    if not allowed:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You cannot edit this user")
    forbidden = sorted(changes.keys() - allowed)
    if forbidden:
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"You may not change: {', '.join(forbidden)}")

    new_dept = changes.get("department_id")
    if new_dept is not None and department_repo.get_by_id(db, new_dept) is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Department does not exist")

    for field, value in changes.items():  # safe: every key passed both allowlists above
        setattr(target, field, value)
    db.commit()
    return target


def create_user(db: Session, principal: Principal, data: UserCreate) -> User:
    names = sorted(set(data.roles))
    if names != [DEFAULT_ROLE] and not principal.has_any("roles:manage"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Assigning roles requires roles:manage")
    if user_repo.get_by_email(db, data.email):
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")
    roles = role_service.resolve_roles(db, names)
    if data.department_id is not None and department_repo.get_by_id(db, data.department_id) is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Department does not exist")

    user = User(email=data.email, full_name=data.full_name,
                password_hash=hash_password(data.password), department_id=data.department_id)
    try:
        user_repo.add_user(db, user)
        user_repo.set_user_roles(db, user.id, [role.id for role in roles])
        db.commit()
    except IntegrityError:  # two requests with the same email at the same moment
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")
    db.refresh(user)
    return user
