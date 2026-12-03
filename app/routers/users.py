from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.principal import Principal
from app.db.session import get_db
from app.dependencies.auth import require_any_permission
from app.schemas.user import UserCreate, UserOut, UserUpdate
from app.services import user_service

router = APIRouter(prefix="/api/users", tags=["users"])


@router.get("", response_model=list[UserOut])
def list_users(
    principal: Principal = Depends(require_any_permission("users:read:all", "users:read:dept")),
    db: Session = Depends(get_db),
):
    return user_service.list_visible_users(db, principal)


@router.get("/{user_id}", response_model=UserOut)
def get_user(
    user_id: int,
    principal: Principal = Depends(require_any_permission("users:read:all", "users:read:dept")),
    db: Session = Depends(get_db),
):
    return user_service.get_visible_user(db, principal, user_id)


@router.patch("/{user_id}", response_model=UserOut)
def update_user(
    user_id: int,
    data: UserUpdate,
    principal: Principal = Depends(require_any_permission("users:update:all", "users:update:dept")),
    db: Session = Depends(get_db),
):
    return user_service.update_user(db, principal, user_id, data)


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(
    data: UserCreate,
    principal: Principal = Depends(require_any_permission("users:create")),
    db: Session = Depends(get_db),
):
    return user_service.create_user(db, principal, data)
