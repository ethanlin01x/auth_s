from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator


class GroupCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Group name must not be blank")
        return cleaned


class GroupMemberAddRequest(BaseModel):
    user_id: UUID | None = None
    user: str | None = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def validate_target(self) -> "GroupMemberAddRequest":
        if self.user is not None:
            cleaned = self.user.strip()
            self.user = cleaned or None
        if self.user_id is None and self.user is None:
            raise ValueError("user_id or a user identifier must be provided")
        return self


class GroupMemberResponse(BaseModel):
    id: str
    username: str
    is_external: bool = False


class GroupResponse(BaseModel):
    id: UUID
    name: str
    created_at: datetime
    members: list[GroupMemberResponse] = Field(default_factory=list)
