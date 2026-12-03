"""Create the first admin user. Run from the project folder:  python -m scripts.create_admin"""
from getpass import getpass

from pydantic import ValidationError

from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models import User
from app.repositories import role_repo, user_repo
from app.schemas.auth import RegisterRequest


def main() -> None:
    email = input("Admin email: ")
    full_name = input("Full name: ")
    password = getpass("Password (hidden): ")
    if password != getpass("Repeat password: "):
        raise SystemExit("Passwords do not match.")
    try:
        data = RegisterRequest(email=email, full_name=full_name, password=password)
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'input'}: {e['msg']}" for e in exc.errors())
        raise SystemExit(f"Invalid input: {problems}")

    with SessionLocal() as db:
        if user_repo.get_by_email(db, data.email):
            raise SystemExit("A user with this email already exists.")
        role = role_repo.get_by_name(db, "admin")
        if role is None:
            raise SystemExit("The 'admin' role is missing. Run: alembic upgrade head")
        user = User(email=data.email, full_name=data.full_name, password_hash=hash_password(data.password))
        user_repo.add_user(db, user)
        user_repo.add_user_role(db, user.id, role.id)
        db.commit()
        print(f"Admin created: {data.email} (id {user.id})")


if __name__ == "__main__":
    main()
