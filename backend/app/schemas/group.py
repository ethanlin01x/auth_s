from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


class GroupCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Group 名稱不可為空白")
        return cleaned


class GroupMemberAddRequest(BaseModel):
    user_id: UUID


class GroupMemberResponse(BaseModel):
    id: UUID
    username: str


class GroupResponse(BaseModel):
    id: UUID
    name: str
    created_at: datetime
    members: list[GroupMemberResponse] = Field(default_factory=list)
