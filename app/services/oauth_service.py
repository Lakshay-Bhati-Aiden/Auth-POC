from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models import User
from app.repositories import identity_repo, role_repo, user_repo
from app.services.auth_service import DEFAULT_ROLE, issue_refresh_token

PROVIDER = "google"


class GoogleSignInError(Exception):
    """A sign-in we refuse. `code` becomes ?error=<code> on the login page."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def sign_in_with_google(db: Session, claims: dict) -> str:
    """Turn verified Google claims into OUR session. Returns a new refresh token."""
    user = _find_link_or_create(db, claims)
    if not user.is_active:
        raise GoogleSignInError("deactivated")
    user.last_login_at = datetime.now(timezone.utc)
    refresh_token = issue_refresh_token(db, user.id)
    db.commit()
    return refresh_token


def _find_link_or_create(db: Session, claims: dict) -> User:
    subject = claims["sub"]
    identity = identity_repo.get(db, PROVIDER, subject)
    if identity is not None:                          # 1. seen this Google account before
        return user_repo.get_by_id(db, identity.user_id)

    if claims.get("email_verified") is not True:      # never link or create on an unverified email
        raise GoogleSignInError("unverified_email")
    email = claims["email"].lower()

    user = user_repo.get_by_email(db, email)          # 2. existing account → link it
    if user is None:                                  # 3. brand-new person → create an employee
        name = (claims.get("name") or email.split("@")[0])[:120]
        user = user_repo.add_user(db, User(email=email, full_name=name, password_hash=None))
        role = role_repo.get_by_name(db, DEFAULT_ROLE)
        user_repo.add_user_role(db, user.id, role.id)
    identity_repo.add(db, user.id, PROVIDER, subject, email)
    return user
