from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.auth import RegisterRequest


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    full_name: str
    phone: str | None
    job_title: str | None
    department_id: int | None
    is_active: bool
    last_login_at: datetime | None
    created_at: datetime


class MeOut(UserOut):
    roles: list[str]
    permissions: list[str]


class MeUpdate(BaseModel):
    """The ONLY fields a user may change on their own profile."""

    model_config = ConfigDict(extra="forbid")

    full_name: str | None = Field(default=None, min_length=1, max_length=120)
    phone: str | None = Field(default=None, max_length=20, pattern=r"^\+?[0-9 ()-]{7,20}$")

    @field_validator("full_name")
    @classmethod
    def name_not_blank(cls, value: str | None) -> str | None:
        if value is None:
            raise ValueError("full_name cannot be null")
        value = value.strip()
        if not value:
            raise ValueError("full_name cannot be blank")
        return value


class UserUpdate(MeUpdate):
    """MeUpdate plus fields only managers/admins may change. The service decides which apply."""

    job_title: str | None = Field(default=None, max_length=100)
    department_id: int | None = Field(default=None, ge=1)
    is_active: bool | None = None

    @field_validator("is_active")
    @classmethod
    def active_not_null(cls, value: bool | None) -> bool | None:
        if value is None:
            raise ValueError("is_active cannot be null")
        return value


class UserCreate(RegisterRequest):
    """Admin creates a user: everything from register, plus department and roles."""

    department_id: int | None = Field(default=None, ge=1)
    roles: list[str] = Field(default=["employee"], min_length=1, max_length=10)
