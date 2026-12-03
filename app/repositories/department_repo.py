from sqlalchemy.orm import Session

from app.models import Department


def get_by_id(db: Session, department_id: int) -> Department | None:
    return db.get(Department, department_id)
