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


async def _evaluate_user_app_permissions(
    user_id: UUID,
    app_id: UUID,
    request: Request,
    db: AsyncSession,
) -> UserAppPermissionsResponse:
    user = await db.scalar(
        select(User).options(selectinload(User.groups)).where(User.id == user_id)
    )
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到該使用者")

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

    user_group_ids = {group.id for group in user.groups}
    action_ids = [str(action.id) for action in app_obj.actions]

    spicedb = getattr(request.app.state, "spicedb", None)
    spicedb_decisions = await check_bulk_action_permissions(
        spicedb,
        action_ids=action_ids,
        user_id=str(user.id),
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
            id=user.id,
            username=user.username,
            groups=[GroupSummary(id=g.id, name=g.name) for g in user.groups],
        ),
        app=PdpAppSummary(
            id=app_obj.id,
            name=app_obj.name,
            owner_id=app_obj.owner_id,
            owner_username=app_obj.owner.username,
        ),
        is_owner=app_obj.owner_id == user.id,
        engine=engine,
        allowed_actions=allowed_actions,
        actions=decisions,
    )


@router.get("/permissions", response_model=UserAppPermissionsResponse)
async def get_user_app_permissions(
    user_id: Annotated[UUID, Query()],
    app_id: Annotated[UUID, Query()],
    request: Request,
    _current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> UserAppPermissionsResponse:
    return await _evaluate_user_app_permissions(
        user_id=user_id,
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
        app_id=payload.app_id,
        request=request,
        db=db,
    )
    matched = next((a for a in evaluation.actions if a.name == payload.action), None)
    if matched is None:
        return PermissionCheckResponse(
            user_id=payload.user_id,
            app_id=payload.app_id,
            action=payload.action,
            action_exists=False,
            allowed=False,
            engine=evaluation.engine,
            granted_by_groups=[],
        )

    return PermissionCheckResponse(
        user_id=payload.user_id,
        app_id=payload.app_id,
        action=matched.name,
        action_exists=True,
        allowed=matched.allowed,
        via_public=matched.via_public,
        engine=evaluation.engine,
        granted_by_groups=matched.granted_by_groups,
    )
