import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.core.principal import Principal
from app.core.security import decode_access_token
from app.db.session import get_db
from app.models import User
from app.repositories import user_repo

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail, headers={"WWW-Authenticate": "Bearer"})


def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
    try:
        payload = decode_access_token(token)
    except jwt.ExpiredSignatureError:
        raise _unauthorized("Token expired")
    except jwt.InvalidTokenError:
        raise _unauthorized("Invalid token")

    user = db.get(User, int(payload["sub"]))
    if user is None or not user.is_active:
        raise _unauthorized("Credentials no longer valid")
    return user


def get_principal(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> Principal:
    codes = user_repo.get_permission_codes(db, user.id)
    return Principal(user=user, permissions=frozenset(codes))


def require_any_permission(*codes: str):
    """Permission check: let the request in only if the caller has at least one of these codes."""

    def checker(principal: Principal = Depends(get_principal)) -> Principal:
        if not principal.has_any(*codes):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission to do this")
        return principal

    return checker
