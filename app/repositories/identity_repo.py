from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import UserIdentity


def get(db: Session, provider: str, subject: str) -> UserIdentity | None:
    stmt = select(UserIdentity).where(
        UserIdentity.provider == provider, UserIdentity.provider_subject == subject
    )
    return db.scalars(stmt).first()


def add(db: Session, user_id: int, provider: str, subject: str, email: str) -> None:
    db.add(UserIdentity(user_id=user_id, provider=provider, provider_subject=subject, email=email))
