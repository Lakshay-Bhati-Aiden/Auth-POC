from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.principal import Principal
from app.db.session import get_db
from app.dependencies.auth import require_any_permission
from app.schemas.role import RoleOut, UserRolesOut, UserRolesUpdate
from app.services import role_service

router = APIRouter(prefix="/api", tags=["roles"])
manage_roles = require_any_permission("roles:manage")


@router.get("/roles", response_model=list[RoleOut], dependencies=[Depends(manage_roles)])
def list_roles(db: Session = Depends(get_db)):
    return role_service.list_roles(db)


@router.put("/users/{user_id}/roles", response_model=UserRolesOut)
def set_user_roles(
    user_id: int,
    data: UserRolesUpdate,
    principal: Principal = Depends(manage_roles),
    db: Session = Depends(get_db),
):
    return role_service.set_user_roles(db, principal, user_id, data)
