from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.schemas.auth import GroupSummary


class PdpUserSummary(BaseModel):
    id: UUID
    username: str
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
    user_id: UUID
    app_id: UUID
    action: str = Field(min_length=1, max_length=64)

    @field_validator("action")
    @classmethod
    def normalize_action(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not cleaned:
            raise ValueError("Action 名稱不可為空白")
        return cleaned


class PermissionCheckResponse(BaseModel):
    user_id: UUID
    app_id: UUID
    action: str
    action_exists: bool
    allowed: bool
    via_public: bool = False
    engine: str
    granted_by_groups: list[GroupSummary] = Field(default_factory=list)
