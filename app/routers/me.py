from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.principal import Principal
from app.db.session import get_db
from app.dependencies.auth import get_current_user, require_any_permission
from app.models import User
from app.schemas.user import MeOut, MeUpdate
from app.services import user_service

router = APIRouter(prefix="/api", tags=["me"])


@router.get("/me", response_model=MeOut)
def read_me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return user_service.build_me(db, user)


@router.patch("/me", response_model=MeOut)
def update_me(
    data: MeUpdate,
    principal: Principal = Depends(require_any_permission("profile:update")),
    db: Session = Depends(get_db),
):
    return user_service.update_me(db, principal.user, data)
