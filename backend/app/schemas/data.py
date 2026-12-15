import re
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

ACTION_NAME_PATTERN = re.compile(r"^[A-Za-z0-9_.:-]+$")

DEFAULT_SOURCE_ACTIONS: tuple[str, ...] = ("select", "insert", "update", "delete", "manage")

DataTargetType = Literal["source", "resource", "document"]
DataSubjectType = Literal["user", "group", "app", "public"]


def _normalize_action_name(value: str) -> str:
    cleaned = value.strip().lower()
    if not cleaned:
        raise ValueError("Action name must not be blank")
    if not ACTION_NAME_PATTERN.match(cleaned):
        raise ValueError(
            "Action name may only contain letters, digits, underscores, hyphens, dots, or colons"
        )
    return cleaned


class DataSourceCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    owner_id: UUID | None = None
    actions: list[str] | None = None

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Source name must not be blank")
        return cleaned

    @field_validator("actions")
    @classmethod
    def normalize_actions(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        deduped: list[str] = []
        seen: set[str] = set()
        for raw in value:
            cleaned = _normalize_action_name(raw)
            if cleaned not in seen:
                seen.add(cleaned)
                deduped.append(cleaned)
        return deduped


class DataSourceUpdateRequest(BaseModel):
    owner_id: UUID


class DataSourceActionCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=64)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return _normalize_action_name(value)


class DataResourceCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Resource name must not be blank")
        return cleaned


class DataDocumentCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Document name must not be blank")
        return cleaned


class DataGrantCreateRequest(BaseModel):
    target_type: DataTargetType
    target_id: UUID
    action_id: UUID
    subject_type: DataSubjectType
    subject_id: str | None = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def validate_subject(self) -> "DataGrantCreateRequest":
        if self.subject_type == "public":
            self.subject_id = "*"
            return self
        if not self.subject_id or not self.subject_id.strip():
            raise ValueError("A User ID, Group ID, or APP ID must be specified")
        self.subject_id = self.subject_id.strip()
        return self


class GlobalDataActionCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=64)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return _normalize_action_name(value)


class GlobalDataActionResponse(BaseModel):
    id: UUID
    name: str
    created_at: datetime
    applied_sources_count: int = 0


class DataSourceActionResponse(BaseModel):
    id: UUID
    source_id: UUID
    name: str
    is_global: bool = False
    created_at: datetime


class DataDocumentResponse(BaseModel):
    id: UUID
    resource_id: UUID
    name: str
    created_at: datetime


class DataResourceResponse(BaseModel):
    id: UUID
    source_id: UUID
    name: str
    created_at: datetime
    documents: list[DataDocumentResponse] = Field(default_factory=list)


class DataSourceResponse(BaseModel):
    id: UUID
    name: str
    # Omitted (null) for APP API Key callers
    owner_id: UUID | None = None
    owner_username: str | None = None
    created_at: datetime
    actions: list[DataSourceActionResponse] = Field(default_factory=list)
    resources: list[DataResourceResponse] = Field(default_factory=list)


class DataGrantResponse(BaseModel):
    id: UUID
    source_id: UUID
    target_type: DataTargetType
    target_id: UUID
    target_name: str
    action_id: UUID
    action_name: str
    subject_type: DataSubjectType
    subject_id: str
    subject_label: str
    subject_is_external: bool = False
    created_at: datetime


class DataNodeGrantsResponse(BaseModel):
    source_id: UUID
    target_type: DataTargetType
    target_id: UUID
    direct_grants: list[DataGrantResponse] = Field(default_factory=list)
    inherited_grants: list[DataGrantResponse] = Field(default_factory=list)
