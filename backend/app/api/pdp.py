import hashlib
import re
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.app import App, AppAction
from app.models.user import User
from app.schemas.auth import GroupSummary
from app.schemas.pdp import (
    ActionDecision,
    PdpAppSummary,
    PdpUserSummary,
    PermissionCheckRequest,
    PermissionCheckResponse,
    UserAppPermissionsResponse,
)
from app.spicedb.client import check_bulk_action_permissions

router = APIRouter(prefix="/pdp", tags=["pdp"])

SPICEDB_SAFE_EXTERNAL_ID = re.compile(r"^[A-Za-z0-9_|\-=+]{1,100}$")


def _to_external_spicedb_subject_id(identifier: str) -> str:
    """Convert any external user identifier into a deterministic SpiceDB-safe object_id."""
    if SPICEDB_SAFE_EXTERNAL_ID.fullmatch(identifier):
        return f"ext/{identifier}"
    digest = hashlib.sha256(identifier.encode("utf-8")).hexdigest()[:32]
    return f"ext/sha256/{digest}"


async def _resolve_subject(
    user_id: UUID | None,
    user_identifier: str | None,
    db: AsyncSession,
) -> tuple[User | None, str, str]:
    """Resolve either an internal registered User or an external subject identifier.

    Returns (internal_user_or_none, display_name, spicedb_subject_id).
    """
    if user_id is not None:
        user = await db.scalar(
            select(User).options(selectinload(User.groups)).where(User.id == user_id)
        )
        if user is not None:
            return user, user.username, str(user.id)
        raw = str(user_id)
        return None, raw, _to_external_spicedb_subject_id(raw)

    cleaned = (user_identifier or "").strip()
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="請提供使用者名稱、User ID 或外部 User 識別碼",
        )

    try:
        parsed_uuid = UUID(cleaned)
    except ValueError:
        parsed_uuid = None

    if parsed_uuid is not None:
        user = await db.scalar(
            select(User).options(selectinload(User.groups)).where(User.id == parsed_uuid)
        )
        if user is not None:
            return user, user.username, str(user.id)

    user = await db.scalar(
        select(User).options(selectinload(User.groups)).where(User.username == cleaned)
    )
    if user is not None:
        return user, user.username, str(user.id)

    return None, cleaned, _to_external_spicedb_subject_id(cleaned)


async def _evaluate_user_app_permissions(
    user_id: UUID | None,
    user_identifier: str | None,
    app_id: UUID,
    request: Request,
    db: AsyncSession,
) -> UserAppPermissionsResponse:
    internal_user, display_name, spicedb_subject_id = await _resolve_subject(
        user_id=user_id,
        user_identifier=user_identifier,
        db=db,
    )

    app_obj = await db.scalar(
        select(App)
        .options(
            selectinload(App.owner),
            selectinload(App.actions).selectinload(AppAction.groups),
        )
        .where(App.id == app_id)
    )
    if app_obj is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到該 APP")

    user_groups = internal_user.groups if internal_user is not None else []
    user_group_ids = {group.id for group in user_groups}
    action_ids = [str(action.id) for action in app_obj.actions]

    spicedb = getattr(request.app.state, "spicedb", None)
    spicedb_decisions = await check_bulk_action_permissions(
        spicedb,
        action_ids=action_ids,
        user_id=spicedb_subject_id,
    )
    engine = "spicedb" if spicedb_decisions is not None else "db_fallback"

    decisions: list[ActionDecision] = []
    allowed_actions: list[str] = []

    for action in app_obj.actions:
        matching_groups = [
            GroupSummary(id=group.id, name=group.name)
            for group in action.groups
            if group.id in user_group_ids
        ]
        if spicedb_decisions is not None:
            allowed = spicedb_decisions.get(str(action.id), False)
        else:
            allowed = action.is_public or len(matching_groups) > 0

        if allowed:
            allowed_actions.append(action.name)

        decisions.append(
            ActionDecision(
                id=action.id,
                name=action.name,
                allowed=allowed,
                via_public=action.is_public and allowed,
                granted_by_groups=matching_groups,
            )
        )

    return UserAppPermissionsResponse(
        user=PdpUserSummary(
            id=internal_user.id if internal_user is not None else None,
            username=display_name,
            is_external=internal_user is None,
            spicedb_subject=f"user:{spicedb_subject_id}",
            groups=[GroupSummary(id=g.id, name=g.name) for g in user_groups],
        ),
        app=PdpAppSummary(
            id=app_obj.id,
            name=app_obj.name,
            owner_id=app_obj.owner_id,
            owner_username=app_obj.owner.username,
        ),
        is_owner=internal_user is not None and app_obj.owner_id == internal_user.id,
        engine=engine,
        allowed_actions=allowed_actions,
        actions=decisions,
    )


@router.get("/permissions", response_model=UserAppPermissionsResponse)
async def get_user_app_permissions(
    app_id: Annotated[UUID, Query()],
    request: Request,
    _current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    user_id: Annotated[UUID | None, Query()] = None,
    user: Annotated[str | None, Query(max_length=128)] = None,
) -> UserAppPermissionsResponse:
    return await _evaluate_user_app_permissions(
        user_id=user_id,
        user_identifier=user,
        app_id=app_id,
        request=request,
        db=db,
    )


@router.post("/check", response_model=PermissionCheckResponse)
async def check_permission(
    payload: PermissionCheckRequest,
    request: Request,
    _current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> PermissionCheckResponse:
    evaluation = await _evaluate_user_app_permissions(
        user_id=payload.user_id,
        user_identifier=payload.user,
        app_id=payload.app_id,
        request=request,
        db=db,
    )
    matched = next((a for a in evaluation.actions if a.name == payload.action), None)
    if matched is None:
        return PermissionCheckResponse(
            user_id=evaluation.user.id,
            user=evaluation.user.username,
            is_external=evaluation.user.is_external,
            app_id=payload.app_id,
            action=payload.action,
            action_exists=False,
            allowed=False,
            engine=evaluation.engine,
            granted_by_groups=[],
        )

    return PermissionCheckResponse(
        user_id=evaluation.user.id,
        user=evaluation.user.username,
        is_external=evaluation.user.is_external,
        app_id=payload.app_id,
        action=matched.name,
        action_exists=True,
        allowed=matched.allowed,
        via_public=matched.via_public,
        engine=evaluation.engine,
        granted_by_groups=matched.granted_by_groups,
    )
