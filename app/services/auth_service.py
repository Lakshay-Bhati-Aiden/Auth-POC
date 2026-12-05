from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import (
    create_access_token,
    hash_password,
    hash_refresh_token,
    needs_rehash,
    new_refresh_token,
    verify_password,
)
from app.models import User
from app.repositories import role_repo, token_repo, user_repo
from app.schemas.auth import RegisterRequest

DEFAULT_ROLE = "employee"


def register_user(db: Session, data: RegisterRequest) -> User:
    if user_repo.get_by_email(db, data.email):
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")

    role = role_repo.get_by_name(db, DEFAULT_ROLE)
    if role is None:
        raise RuntimeError("Seed data missing: the 'employee' role was not found")

    user = User(email=data.email, full_name=data.full_name, password_hash=hash_password(data.password))
    try:
        user_repo.add_user(db, user)
        user_repo.add_user_role(db, user.id, role.id)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")
    db.refresh(user)
    return user


def issue_refresh_token(db: Session, user_id: int) -> str:
    raw, token_hash = new_refresh_token()
    expires_at = datetime.now(timezone.utc) + timedelta(days=settings.refresh_token_expire_days)
    token_repo.add(db, user_id, token_hash, expires_at)
    return raw


# Made once when this file loads; used so "unknown email" takes as long as "wrong password".
_DUMMY_HASH = hash_password("dummy-password-used-only-for-timing")


def login(db: Session, email: str, password: str) -> tuple[str, str]:
    user = user_repo.get_by_email(db, email.strip().lower())

    if user is None or user.password_hash is None:
        verify_password(password, _DUMMY_HASH)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password",
                            headers={"WWW-Authenticate": "Bearer"})

    if not verify_password(password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password",
                            headers={"WWW-Authenticate": "Bearer"})

    if not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Account is deactivated")

    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    user.last_login_at = datetime.now(timezone.utc)
    refresh_token = issue_refresh_token(db, user.id)
    # print(f"User {user.email} logged in at {user.last_login_at.isoformat()}")
    db.commit()
    return create_access_token(user.id), refresh_token


def refresh(db: Session, raw: str | None) -> tuple[str, str]:
    if not raw:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "No refresh token")
    now = datetime.now(timezone.utc)
    row = token_repo.get_by_hash_for_update(db, hash_refresh_token(raw))
    if row is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid refresh token")

    if row.revoked_at is not None:  # an already-used token came back: assume it was stolen
        token_repo.revoke_all_for_user(db, row.user_id, now)
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Refresh token reuse detected; please log in again")
    if row.expires_at <= now:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Refresh token expired")

    user = user_repo.get_by_id(db, row.user_id)
    if user is None or not user.is_active:
        row.revoked_at = now
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Credentials no longer valid")

    row.revoked_at = now  # single use: this token is now spent
    new_raw = issue_refresh_token(db, user.id)
    db.commit()
    return create_access_token(user.id), new_raw


def logout(db: Session, raw: str | None) -> None:
    if not raw:
        return
    row = token_repo.get_by_hash_for_update(db, hash_refresh_token(raw))
    if row is not None and row.revoked_at is None:
        row.revoked_at = datetime.now(timezone.utc)
        db.commit()
