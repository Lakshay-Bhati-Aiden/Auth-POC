from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    full_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=12, max_length=128)

    @field_validator("email")
    @classmethod
    def lowercase_email(cls, value: str) -> str:
        return value.lower()

    @field_validator("full_name")
    @classmethod
    def trim_name(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="after")
    def password_not_email_name(self) -> "RegisterRequest":
        local_part = self.email.split("@")[0]
        if len(local_part) >= 3 and local_part in self.password.lower():
            raise ValueError("Password must not contain the name part of your email")
        return self


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
