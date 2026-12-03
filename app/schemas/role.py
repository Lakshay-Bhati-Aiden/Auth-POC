from pydantic import BaseModel, ConfigDict, Field


class RoleOut(BaseModel):
    name: str
    description: str | None
    permissions: list[str]


class UserRolesUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    roles: list[str] = Field(min_length=1, max_length=10)


class UserRolesOut(BaseModel):
    user_id: int
    roles: list[str]
