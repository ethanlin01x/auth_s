from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


class GroupSummary(BaseModel):
    id: UUID
    name: str


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("username")
    @classmethod
    def strip_username(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Username cannot be blank")
        return cleaned


class UserCreateRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    # Omit for an SSO-only account: it is linked by username on the user's first SSO sign-in
    password: str | None = Field(default=None, min_length=4, max_length=128)
    is_admin: bool = False

    @field_validator("username")
    @classmethod
    def strip_username(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Username cannot be blank")
        if any(ch.isspace() for ch in cleaned):
            raise ValueError("Username cannot contain whitespace")
        return cleaned


class UserUpdateRequest(BaseModel):
    is_admin: bool


class UserResponse(BaseModel):
    id: UUID
    username: str
    is_admin: bool = False
    created_at: datetime
    groups: list[GroupSummary] = Field(default_factory=list)
    sso_linked: bool = False
    has_password: bool = True


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse


class AuthProvidersResponse(BaseModel):
    password: bool = True
    sso: bool = False
    sso_provider_name: str = "SSO"
