from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.auth import GroupSummary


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
    app_id: UUID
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
            raise ValueError("Action 名稱不可為空白")
        return cleaned

    @model_validator(mode="after")
    def require_user_identifier(self) -> "PermissionCheckRequest":
        if self.user_id is None and self.user is None:
            raise ValueError("必須提供 user_id 或 user")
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
