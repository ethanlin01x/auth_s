from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.auth import GroupSummary
from app.schemas.data import DataSubjectType, DataTargetType


class PdpUserSummary(BaseModel):
    id: UUID | None = None
    username: str
    is_external: bool = False
    spicedb_subject: str
    groups: list[GroupSummary] = Field(default_factory=list)


class PdpAppSummary(BaseModel):
    id: UUID
    name: str
    owner_id: UUID
    owner_username: str


class ActionDecision(BaseModel):
    id: UUID
    name: str
    allowed: bool
    via_public: bool = False
    granted_by_groups: list[GroupSummary] = Field(default_factory=list)


class UserAppPermissionsResponse(BaseModel):
    user: PdpUserSummary
    app: PdpAppSummary
    is_owner: bool
    engine: str
    allowed_actions: list[str]
    actions: list[ActionDecision]


class PermissionCheckRequest(BaseModel):
    user_id: UUID | None = None
    user: str | None = Field(default=None, max_length=128)
    app_id: UUID | None = None
    action: str = Field(min_length=1, max_length=64)

    @field_validator("user")
    @classmethod
    def strip_user(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("action")
    @classmethod
    def normalize_action(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not cleaned:
            raise ValueError("Action name must not be blank")
        return cleaned

    @model_validator(mode="after")
    def require_user_identifier(self) -> "PermissionCheckRequest":
        if self.user_id is None and self.user is None:
            raise ValueError("user_id or user must be provided")
        return self


class PermissionCheckResponse(BaseModel):
    user_id: UUID | None = None
    user: str
    is_external: bool = False
    app_id: UUID
    action: str
    action_exists: bool
    allowed: bool
    via_public: bool = False
    engine: str
    granted_by_groups: list[GroupSummary] = Field(default_factory=list)


class DataGrantSource(BaseModel):
    target_type: DataTargetType
    target_id: UUID
    target_name: str
    subject_type: DataSubjectType
    subject_label: str


class DataActionDecision(BaseModel):
    id: UUID
    name: str
    allowed: bool
    user_allowed: bool | None = None
    app_allowed: bool | None = None
    sources: list[DataGrantSource] = Field(default_factory=list)
    app_sources: list[DataGrantSource] = Field(default_factory=list)


class DataTargetSummary(BaseModel):
    target_type: DataTargetType
    target_id: UUID
    source_id: UUID
    source_name: str
    resource_id: UUID | None = None
    resource_name: str | None = None
    document_id: UUID | None = None
    document_name: str | None = None
    path: str


EvaluationMode = Literal["user_only", "app_only", "intersection"]


class UserDataPermissionsResponse(BaseModel):
    mode: EvaluationMode = "user_only"
    user: PdpUserSummary | None = None
    app: PdpAppSummary | None = None
    intersection_mode: bool = False
    target: DataTargetSummary
    engine: str
    allowed_actions: list[str]
    actions: list[DataActionDecision]


class DataPermissionCheckRequest(BaseModel):
    user_id: UUID | None = None
    user: str | None = Field(default=None, max_length=128)
    app_id: UUID | None = None
    app: str | None = Field(default=None, max_length=128)
    target_type: Literal["source", "resource", "document"]
    target_id: UUID
    action: str = Field(min_length=1, max_length=64)

    @field_validator("user", "app")
    @classmethod
    def strip_optional_str(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("action")
    @classmethod
    def normalize_action(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not cleaned:
            raise ValueError("Action name must not be blank")
        return cleaned


class DataPermissionCheckResponse(BaseModel):
    mode: EvaluationMode = "user_only"
    user_id: UUID | None = None
    user: str | None = None
    is_external: bool = False
    app_id: UUID | None = None
    app_name: str | None = None
    intersection_mode: bool = False
    target_type: DataTargetType
    target_id: UUID
    path: str
    action: str
    action_exists: bool
    allowed: bool
    user_allowed: bool | None = None
    app_allowed: bool | None = None
    engine: str
    sources: list[DataGrantSource] = Field(default_factory=list)
    app_sources: list[DataGrantSource] = Field(default_factory=list)


class UserDataDocumentPermissions(BaseModel):
    id: UUID
    name: str
    path: str
    allowed_actions: list[str] = Field(default_factory=list)
    actions: list[DataActionDecision] = Field(default_factory=list)


class UserDataResourcePermissions(BaseModel):
    id: UUID
    name: str
    path: str
    allowed_actions: list[str] = Field(default_factory=list)
    actions: list[DataActionDecision] = Field(default_factory=list)
    documents: list[UserDataDocumentPermissions] = Field(default_factory=list)


class UserDataSourcePermissions(BaseModel):
    id: UUID
    name: str
    path: str
    allowed_actions: list[str] = Field(default_factory=list)
    actions: list[DataActionDecision] = Field(default_factory=list)
    resources: list[UserDataResourcePermissions] = Field(default_factory=list)


class UserDataInventorySummary(BaseModel):
    total_sources: int
    total_resources: int
    total_documents: int
    accessible_sources: int
    accessible_resources: int
    accessible_documents: int


class UserDataInventoryResponse(BaseModel):
    mode: EvaluationMode = "user_only"
    user: PdpUserSummary | None = None
    app: PdpAppSummary | None = None
    intersection_mode: bool = False
    engine: str
    summary: UserDataInventorySummary
    sources: list[UserDataSourcePermissions] = Field(default_factory=list)


class AppDataInventoryResponse(BaseModel):
    app: PdpAppSummary
    spicedb_subject: str
    engine: str
    summary: UserDataInventorySummary
    sources: list[UserDataSourcePermissions] = Field(default_factory=list)


class AppDataPermissionCheckRequest(BaseModel):
    app_id: UUID | None = None
    app: str | None = Field(default=None, max_length=128)
    target_type: Literal["source", "resource", "document"]
    target_id: UUID
    action: str = Field(min_length=1, max_length=64)

    @field_validator("app")
    @classmethod
    def strip_app(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("action")
    @classmethod
    def normalize_action(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not cleaned:
            raise ValueError("Action name must not be blank")
        return cleaned


class AppDataPermissionCheckResponse(BaseModel):
    app_id: UUID
    app_name: str
    target_type: DataTargetType
    target_id: UUID
    path: str
    action: str
    action_exists: bool
    allowed: bool
    engine: str
    sources: list[DataGrantSource] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Minimal responses for APP API Key callers. They carry only the decision so integrated
# applications cannot learn users' groups, grant provenance, or nodes outside their scope.
# extra="forbid" keeps them distinguishable from the full console responses in unions.
# ---------------------------------------------------------------------------


class PdpDecisionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allowed: bool


class PdpAllowedActionsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allowed_actions: list[str] = Field(default_factory=list)


class ScopedDataDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    name: str
    path: str
    allowed_actions: list[str] = Field(default_factory=list)


class ScopedDataResource(ScopedDataDocument):
    documents: list[ScopedDataDocument] = Field(default_factory=list)


class ScopedDataSource(ScopedDataDocument):
    resources: list[ScopedDataResource] = Field(default_factory=list)


class ScopedDataInventoryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sources: list[ScopedDataSource] = Field(default_factory=list)
