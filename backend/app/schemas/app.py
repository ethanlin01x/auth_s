import re
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.schemas.auth import GroupSummary

ACTION_NAME_PATTERN = re.compile(r"^[A-Za-z0-9_.:-]+$")


class AppCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    owner_id: UUID | None = None

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("APP name must not be blank")
        return cleaned


class AppUpdateRequest(BaseModel):
    owner_id: UUID


class AppActionCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    is_public: bool = False

    @field_validator("name")
    @classmethod
    def validate_action_name(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not cleaned:
            raise ValueError("Action name must not be blank")
        if not ACTION_NAME_PATTERN.match(cleaned):
            raise ValueError(
                "Action name may only contain letters, digits, underscores, hyphens, "
                "dots, or colons"
            )
        return cleaned


class AppActionUpdateRequest(BaseModel):
    is_public: bool


class AppActionGroupBindRequest(BaseModel):
    group_id: UUID


class AppActionResponse(BaseModel):
    id: UUID
    app_id: UUID
    name: str
    is_public: bool
    created_at: datetime
    groups: list[GroupSummary] = Field(default_factory=list)


class AppOptionResponse(BaseModel):
    id: UUID
    name: str
    owner_id: UUID
    owner_username: str


class AppResponse(BaseModel):
    id: UUID
    name: str
    owner_id: UUID
    owner_username: str
    created_at: datetime
    actions: list[AppActionResponse] = Field(default_factory=list)


class AppApiKeyCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    expires_in_days: int | None = Field(default=None, ge=1, le=3650)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("API Key name must not be blank")
        return cleaned


class AppApiKeyResponse(BaseModel):
    id: UUID
    app_id: UUID
    name: str
    key_prefix: str
    is_active: bool
    expires_at: datetime | None = None
    last_used_at: datetime | None = None
    created_at: datetime


class AppApiKeyCreateResponse(AppApiKeyResponse):
    api_key: str
