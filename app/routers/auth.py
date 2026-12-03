from fastapi import APIRouter, Cookie, Depends, Response, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.cookies import REFRESH_COOKIE, clear_refresh_cookie, set_refresh_cookie
from app.db.session import get_db
from app.dependencies.origin import check_origin
from app.schemas.auth import RegisterRequest, TokenOut
from app.schemas.user import UserOut
from app.services import auth_service

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(data: RegisterRequest, db: Session = Depends(get_db)):
    return auth_service.register_user(db, data)


@router.post("/login", response_model=TokenOut)
def login(response: Response, form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    access_token, refresh_token = auth_service.login(db, form.username, form.password)
    set_refresh_cookie(response, refresh_token)
    return TokenOut(access_token=access_token, expires_in=settings.access_token_expire_minutes * 60)


@router.post("/refresh", response_model=TokenOut, dependencies=[Depends(check_origin)])
def refresh(
    response: Response,
    raw: str | None = Cookie(default=None, alias=REFRESH_COOKIE),
    db: Session = Depends(get_db),
):
    access_token, new_refresh = auth_service.refresh(db, raw)
    set_refresh_cookie(response, new_refresh)
    return TokenOut(access_token=access_token, expires_in=settings.access_token_expire_minutes * 60)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(check_origin)])
def logout(
    response: Response,
    raw: str | None = Cookie(default=None, alias=REFRESH_COOKIE),
    db: Session = Depends(get_db),
):
    auth_service.logout(db, raw)
    clear_refresh_cookie(response)
