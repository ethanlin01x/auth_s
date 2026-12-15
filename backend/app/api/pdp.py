import hashlib
import re
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.data import _resolve_target_lineage
from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.app import App, AppAction
from app.models.data import DataGrant
from app.models.user import User
from app.schemas.auth import GroupSummary
from app.schemas.data import DataTargetType
from app.schemas.pdp import (
    ActionDecision,
    DataActionDecision,
    DataGrantSource,
    DataPermissionCheckRequest,
    DataPermissionCheckResponse,
    DataTargetSummary,
    PdpAppSummary,
    PdpUserSummary,
    PermissionCheckRequest,
    PermissionCheckResponse,
    UserAppPermissionsResponse,
    UserDataPermissionsResponse,
)
from app.spicedb.client import (
    check_bulk_action_permissions,
    check_bulk_resource_permissions,
    data_permission_slot_id,
)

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


async def _evaluate_user_data_permissions(
    user_id: UUID | None,
    user_identifier: str | None,
    target_type: DataTargetType,
    target_id: UUID,
    request: Request,
    db: AsyncSession,
) -> UserDataPermissionsResponse:
    internal_user, display_name, spicedb_subject_id = await _resolve_subject(
        user_id=user_id,
        user_identifier=user_identifier,
        db=db,
    )
    source, resource, doc = await _resolve_target_lineage(target_type, target_id, db)

    user_groups = internal_user.groups if internal_user is not None else []
    user_group_map = {str(group.id): group.name for group in user_groups}
    internal_user_id_str = str(internal_user.id) if internal_user is not None else None

    target_names: dict[tuple[str, UUID], str] = {("source", source.id): source.name}
    lineage_conditions = [(DataGrant.target_type == "source") & (DataGrant.target_id == source.id)]
    path_parts = [source.name]
    if resource is not None:
        target_names[("resource", resource.id)] = resource.name
        lineage_conditions.append(
            (DataGrant.target_type == "resource") & (DataGrant.target_id == resource.id)
        )
        path_parts.append(resource.name)
    if doc is not None:
        target_names[("document", doc.id)] = doc.name
        lineage_conditions.append(
            (DataGrant.target_type == "document") & (DataGrant.target_id == doc.id)
        )
        path_parts.append(doc.name)

    lineage_grants = (
        await db.scalars(
            select(DataGrant)
            .where(or_(*lineage_conditions))
            .order_by(DataGrant.created_at.asc())
        )
    ).all()

    grants_by_action: dict[UUID, list[DataGrant]] = {}
    for grant in lineage_grants:
        grants_by_action.setdefault(grant.action_id, []).append(grant)

    slot_map = {
        action.id: data_permission_slot_id(target_type, str(target_id), str(action.id))
        for action in source.actions
    }
    spicedb = getattr(request.app.state, "spicedb", None)
    spicedb_decisions = await check_bulk_resource_permissions(
        spicedb,
        resource_type="data_permission",
        resource_ids=list(slot_map.values()),
        permission="allowed",
        user_id=spicedb_subject_id,
    )
    engine = "spicedb" if spicedb_decisions is not None else "db_fallback"

    decisions: list[DataActionDecision] = []
    allowed_actions: list[str] = []

    for action in source.actions:
        matching_sources: list[DataGrantSource] = []
        for grant in grants_by_action.get(action.id, []):
            if grant.subject_type == "public":
                matching_sources.append(
                    DataGrantSource(
                        target_type=grant.target_type,  # type: ignore[arg-type]
                        target_id=grant.target_id,
                        target_name=target_names.get((grant.target_type, grant.target_id), ""),
                        subject_type="public",
                        subject_label="所有人可用 (user:*)",
                    )
                )
            elif grant.subject_type == "user" and grant.subject_id == internal_user_id_str:
                matching_sources.append(
                    DataGrantSource(
                        target_type=grant.target_type,  # type: ignore[arg-type]
                        target_id=grant.target_id,
                        target_name=target_names.get((grant.target_type, grant.target_id), ""),
                        subject_type="user",
                        subject_label=display_name,
                    )
                )
            elif grant.subject_type == "group" and grant.subject_id in user_group_map:
                matching_sources.append(
                    DataGrantSource(
                        target_type=grant.target_type,  # type: ignore[arg-type]
                        target_id=grant.target_id,
                        target_name=target_names.get((grant.target_type, grant.target_id), ""),
                        subject_type="group",
                        subject_label=user_group_map[grant.subject_id],
                    )
                )

        if spicedb_decisions is not None:
            allowed = spicedb_decisions.get(slot_map[action.id], False)
        else:
            allowed = len(matching_sources) > 0

        if allowed:
            allowed_actions.append(action.name)

        decisions.append(
            DataActionDecision(
                id=action.id,
                name=action.name,
                allowed=allowed,
                sources=matching_sources if allowed else [],
            )
        )

    return UserDataPermissionsResponse(
        user=PdpUserSummary(
            id=internal_user.id if internal_user is not None else None,
            username=display_name,
            is_external=internal_user is None,
            spicedb_subject=f"user:{spicedb_subject_id}",
            groups=[GroupSummary(id=g.id, name=g.name) for g in user_groups],
        ),
        target=DataTargetSummary(
            target_type=target_type,
            target_id=target_id,
            source_id=source.id,
            source_name=source.name,
            resource_id=resource.id if resource is not None else None,
            resource_name=resource.name if resource is not None else None,
            document_id=doc.id if doc is not None else None,
            document_name=doc.name if doc is not None else None,
            path=" / ".join(path_parts),
        ),
        engine=engine,
        allowed_actions=allowed_actions,
        actions=decisions,
    )


@router.get("/data/permissions", response_model=UserDataPermissionsResponse)
async def get_user_data_permissions(
    target_type: Annotated[DataTargetType, Query()],
    target_id: Annotated[UUID, Query()],
    request: Request,
    _current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    user_id: Annotated[UUID | None, Query()] = None,
    user: Annotated[str | None, Query(max_length=128)] = None,
) -> UserDataPermissionsResponse:
    return await _evaluate_user_data_permissions(
        user_id=user_id,
        user_identifier=user,
        target_type=target_type,
        target_id=target_id,
        request=request,
        db=db,
    )


@router.post("/data/check", response_model=DataPermissionCheckResponse)
async def check_data_permission(
    payload: DataPermissionCheckRequest,
    request: Request,
    _current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> DataPermissionCheckResponse:
    evaluation = await _evaluate_user_data_permissions(
        user_id=payload.user_id,
        user_identifier=payload.user,
        target_type=payload.target_type,
        target_id=payload.target_id,
        request=request,
        db=db,
    )
    matched = next((a for a in evaluation.actions if a.name == payload.action), None)
    if matched is None:
        return DataPermissionCheckResponse(
            user_id=evaluation.user.id,
            user=evaluation.user.username,
            is_external=evaluation.user.is_external,
            target_type=payload.target_type,
            target_id=payload.target_id,
            path=evaluation.target.path,
            action=payload.action,
            action_exists=False,
            allowed=False,
            engine=evaluation.engine,
            sources=[],
        )

    return DataPermissionCheckResponse(
        user_id=evaluation.user.id,
        user=evaluation.user.username,
        is_external=evaluation.user.is_external,
        target_type=payload.target_type,
        target_id=payload.target_id,
        path=evaluation.target.path,
        action=matched.name,
        action_exists=True,
        allowed=matched.allowed,
        engine=evaluation.engine,
        sources=matched.sources,
    )
