import logging
from collections.abc import Awaitable
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.data import _resolve_target_lineage
from app.api.deps import AuthPrincipal, ensure_owner_or_admin, get_auth_principal
from app.db.session import get_db
from app.models.app import App, AppAction
from app.models.data import DataGrant, DataResource, DataSource
from app.models.group import Group, GroupExternalMember
from app.models.user import User
from app.schemas.auth import GroupSummary
from app.schemas.data import DataTargetType
from app.schemas.pdp import (
    ActionDecision,
    AppDataInventoryResponse,
    AppDataPermissionCheckRequest,
    AppDataPermissionCheckResponse,
    DataActionDecision,
    DataGrantSource,
    DataPermissionCheckRequest,
    DataPermissionCheckResponse,
    DataTargetSummary,
    EvaluationMode,
    PdpAllowedActionsResponse,
    PdpAppSummary,
    PdpDecisionResponse,
    PdpUserSummary,
    PermissionCheckRequest,
    PermissionCheckResponse,
    ScopedDataDocument,
    ScopedDataInventoryResponse,
    ScopedDataResource,
    ScopedDataSource,
    UserAppPermissionsResponse,
    UserDataDocumentPermissions,
    UserDataInventoryResponse,
    UserDataInventorySummary,
    UserDataPermissionsResponse,
    UserDataResourcePermissions,
    UserDataSourcePermissions,
)
from app.spicedb.client import (
    check_bulk_action_permissions,
    check_bulk_resource_permissions,
    data_permission_slot_id,
    lookup_allowed_data_permissions,
    to_external_spicedb_subject_id,
)

router = APIRouter(prefix="/pdp", tags=["pdp"])

audit_logger = logging.getLogger("app.audit")


async def _load_external_user_groups(identifier: str, db: AsyncSession) -> list[Group]:
    return list(
        (
            await db.scalars(
                select(Group)
                .join(GroupExternalMember, GroupExternalMember.group_id == Group.id)
                .where(GroupExternalMember.user_identifier == identifier)
                .order_by(Group.name.asc())
            )
        ).all()
    )


async def _resolve_subject(
    user_id: UUID | None,
    user_identifier: str | None,
    db: AsyncSession,
) -> tuple[User | None, str, str, list[Group]]:
    """Resolve either an internal registered User or an external subject identifier.

    Returns (internal_user_or_none, display_name, spicedb_subject_id, groups).
    """
    if user_id is not None:
        user = await db.scalar(
            select(User).options(selectinload(User.groups)).where(User.id == user_id)
        )
        if user is not None:
            return user, user.username, str(user.id), list(user.groups)
        raw = str(user_id)
        ext_groups = await _load_external_user_groups(raw, db)
        return None, raw, to_external_spicedb_subject_id(raw), ext_groups

    cleaned = (user_identifier or "").strip()
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Please provide a username, User ID, or external User identifier",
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
            return user, user.username, str(user.id), list(user.groups)

    user = await db.scalar(
        select(User).options(selectinload(User.groups)).where(User.username == cleaned)
    )
    if user is not None:
        return user, user.username, str(user.id), list(user.groups)

    ext_groups = await _load_external_user_groups(cleaned, db)
    return None, cleaned, to_external_spicedb_subject_id(cleaned), ext_groups


async def _resolve_principal_app(
    principal: AuthPrincipal,
    app_id: UUID | None,
    app_identifier: str | None,
    db: AsyncSession,
    required: bool = False,
) -> App | None:
    has_app_param = app_id is not None or bool((app_identifier or "").strip())
    if principal.app is not None:
        # Compare without a lookup so API Keys cannot probe which other APPs exist
        identifier = (app_identifier or "").strip()
        own_identifiers = {str(principal.app.id), principal.app.name}
        if (app_id is not None and app_id != principal.app.id) or (
            identifier and identifier not in own_identifiers
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="An API Key can only query permissions of its own APP",
            )
        return principal.app

    if not has_app_param:
        if required:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Please provide app_id or app",
            )
        return None

    app_obj = await _resolve_app(app_id=app_id, app_identifier=app_identifier, db=db)
    assert principal.user is not None
    ensure_owner_or_admin(principal.user, app_obj.owner_id, " APP")
    return app_obj


async def _evaluate_user_app_permissions(
    user_id: UUID | None,
    user_identifier: str | None,
    app_id: UUID | None,
    principal: AuthPrincipal,
    request: Request,
    db: AsyncSession,
) -> UserAppPermissionsResponse:
    internal_user, display_name, spicedb_subject_id, user_groups = await _resolve_subject(
        user_id=user_id,
        user_identifier=user_identifier,
        db=db,
    )

    resolved_app = await _resolve_principal_app(
        principal=principal,
        app_id=app_id,
        app_identifier=None,
        db=db,
        required=True,
    )
    assert resolved_app is not None

    app_obj = await db.scalar(
        select(App)
        .options(
            selectinload(App.owner),
            selectinload(App.actions).selectinload(AppAction.groups),
        )
        .where(App.id == resolved_app.id)
    )
    if app_obj is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="APP not found")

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


async def _get_user_app_permissions(
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_auth_principal)],
    db: Annotated[AsyncSession, Depends(get_db)],
    app_id: Annotated[UUID | None, Query()] = None,
    user_id: Annotated[UUID | None, Query()] = None,
    user: Annotated[str | None, Query(max_length=128)] = None,
) -> UserAppPermissionsResponse:
    return await _evaluate_user_app_permissions(
        user_id=user_id,
        user_identifier=user,
        app_id=app_id,
        principal=principal,
        request=request,
        db=db,
    )


async def _check_permission(
    payload: PermissionCheckRequest,
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_auth_principal)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> PermissionCheckResponse:
    evaluation = await _evaluate_user_app_permissions(
        user_id=payload.user_id,
        user_identifier=payload.user,
        app_id=payload.app_id,
        principal=principal,
        request=request,
        db=db,
    )
    matched = next((a for a in evaluation.actions if a.name == payload.action), None)
    if matched is None:
        return PermissionCheckResponse(
            user_id=evaluation.user.id,
            user=evaluation.user.username,
            is_external=evaluation.user.is_external,
            app_id=evaluation.app.id,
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
        app_id=evaluation.app.id,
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
    principal: AuthPrincipal,
    request: Request,
    db: AsyncSession,
    app_id: UUID | None = None,
    app_identifier: str | None = None,
) -> UserDataPermissionsResponse:
    has_user = user_id is not None or bool((user_identifier or "").strip())
    app_obj = await _resolve_principal_app(
        principal=principal,
        app_id=app_id,
        app_identifier=app_identifier,
        db=db,
        required=False,
    )
    has_app = app_obj is not None
    if not has_user and not has_app:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="At least one of user / user_id or app / app_id must be provided",
        )

    internal_user: User | None = None
    display_name = ""
    spicedb_subject_id: str | None = None
    user_groups: list[Group] = []
    if has_user:
        internal_user, display_name, spicedb_subject_id, user_groups = await _resolve_subject(
            user_id=user_id,
            user_identifier=user_identifier,
            db=db,
        )

    mode: EvaluationMode = (
        "intersection" if (has_user and has_app) else ("app_only" if has_app else "user_only")
    )
    source, resource, doc = await _resolve_target_lineage(target_type, target_id, db)
    if principal.user is not None:
        ensure_owner_or_admin(principal.user, source.owner_id, "data Source")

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

    lineage_grants = list(
        (
            await db.scalars(
                select(DataGrant)
                .where(or_(*lineage_conditions))
                .order_by(DataGrant.created_at.asc())
            )
        ).all()
    )

    grants_by_action: dict[UUID, list[DataGrant]] = {}
    for grant in lineage_grants:
        grants_by_action.setdefault(grant.action_id, []).append(grant)

    slot_map = {
        action.id: data_permission_slot_id(target_type, str(target_id), str(action.id))
        for action in source.actions
    }
    spicedb = getattr(request.app.state, "spicedb", None)
    user_spicedb_decisions: dict[str, bool] | None = None
    if spicedb_subject_id is not None:
        user_spicedb_decisions = await check_bulk_resource_permissions(
            spicedb,
            resource_type="data_permission",
            resource_ids=list(slot_map.values()),
            permission="allowed",
            user_id=spicedb_subject_id,
            subject_type="user",
        )
    app_spicedb_decisions: dict[str, bool] | None = None
    if app_obj is not None:
        app_spicedb_decisions = await check_bulk_resource_permissions(
            spicedb,
            resource_type="data_permission",
            resource_ids=list(slot_map.values()),
            permission="allowed",
            user_id=str(app_obj.id),
            subject_type="app",
        )
    engine = "spicedb" if spicedb is not None else "db_fallback"

    decisions: list[DataActionDecision] = []
    allowed_actions: list[str] = []

    for action in source.actions:
        action_grants = grants_by_action.get(action.id, [])

        user_allowed: bool | None = None
        matching_user_sources: list[DataGrantSource] = []
        if has_user:
            matching_user_sources = _matching_grant_sources(
                action_grants,
                target_names,
                internal_user_id_str,
                display_name,
                user_group_map,
            )
            if user_spicedb_decisions is not None:
                user_allowed = user_spicedb_decisions.get(slot_map[action.id], False)
            else:
                user_allowed = len(matching_user_sources) > 0

        app_allowed: bool | None = None
        matching_app_sources: list[DataGrantSource] = []
        if app_obj is not None:
            matching_app_sources = _matching_app_grant_sources(
                action_grants,
                target_names,
                str(app_obj.id),
                app_obj.name,
            )
            if app_spicedb_decisions is not None:
                app_allowed = app_spicedb_decisions.get(slot_map[action.id], False)
            else:
                app_allowed = len(matching_app_sources) > 0

        if mode == "intersection":
            effective_allowed = bool(user_allowed) and bool(app_allowed)
        elif mode == "app_only":
            effective_allowed = bool(app_allowed)
        else:
            effective_allowed = bool(user_allowed)

        if effective_allowed:
            allowed_actions.append(action.name)

        decisions.append(
            DataActionDecision(
                id=action.id,
                name=action.name,
                allowed=effective_allowed,
                user_allowed=user_allowed,
                app_allowed=app_allowed,
                sources=matching_user_sources if user_allowed else [],
                app_sources=matching_app_sources if app_allowed else [],
            )
        )

    user_summary = (
        PdpUserSummary(
            id=internal_user.id if internal_user is not None else None,
            username=display_name,
            is_external=internal_user is None,
            spicedb_subject=f"user:{spicedb_subject_id}",
            groups=[GroupSummary(id=g.id, name=g.name) for g in user_groups],
        )
        if has_user and spicedb_subject_id is not None
        else None
    )
    app_summary = (
        PdpAppSummary(
            id=app_obj.id,
            name=app_obj.name,
            owner_id=app_obj.owner_id,
            owner_username=app_obj.owner.username,
        )
        if app_obj is not None
        else None
    )

    return UserDataPermissionsResponse(
        mode=mode,
        user=user_summary,
        app=app_summary,
        intersection_mode=mode == "intersection",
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


async def _get_user_data_permissions(
    target_type: Annotated[DataTargetType, Query()],
    target_id: Annotated[UUID, Query()],
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_auth_principal)],
    db: Annotated[AsyncSession, Depends(get_db)],
    user_id: Annotated[UUID | None, Query()] = None,
    user: Annotated[str | None, Query(max_length=128)] = None,
    app_id: Annotated[UUID | None, Query()] = None,
    app: Annotated[str | None, Query(max_length=128)] = None,
) -> UserDataPermissionsResponse:
    return await _evaluate_user_data_permissions(
        user_id=user_id,
        user_identifier=user,
        target_type=target_type,
        target_id=target_id,
        principal=principal,
        request=request,
        db=db,
        app_id=app_id,
        app_identifier=app,
    )


async def _check_data_permission(
    payload: DataPermissionCheckRequest,
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_auth_principal)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> DataPermissionCheckResponse:
    evaluation = await _evaluate_user_data_permissions(
        user_id=payload.user_id,
        user_identifier=payload.user,
        target_type=payload.target_type,
        target_id=payload.target_id,
        principal=principal,
        request=request,
        db=db,
        app_id=payload.app_id,
        app_identifier=payload.app,
    )
    matched = next((a for a in evaluation.actions if a.name == payload.action), None)
    if matched is None:
        return DataPermissionCheckResponse(
            mode=evaluation.mode,
            user_id=evaluation.user.id if evaluation.user is not None else None,
            user=evaluation.user.username if evaluation.user is not None else None,
            is_external=evaluation.user.is_external if evaluation.user is not None else False,
            app_id=evaluation.app.id if evaluation.app is not None else None,
            app_name=evaluation.app.name if evaluation.app is not None else None,
            intersection_mode=evaluation.intersection_mode,
            target_type=payload.target_type,
            target_id=payload.target_id,
            path=evaluation.target.path,
            action=payload.action,
            action_exists=False,
            allowed=False,
            user_allowed=False if evaluation.user is not None else None,
            app_allowed=False if evaluation.app is not None else None,
            engine=evaluation.engine,
            sources=[],
            app_sources=[],
        )

    return DataPermissionCheckResponse(
        mode=evaluation.mode,
        user_id=evaluation.user.id if evaluation.user is not None else None,
        user=evaluation.user.username if evaluation.user is not None else None,
        is_external=evaluation.user.is_external if evaluation.user is not None else False,
        app_id=evaluation.app.id if evaluation.app is not None else None,
        app_name=evaluation.app.name if evaluation.app is not None else None,
        intersection_mode=evaluation.intersection_mode,
        target_type=payload.target_type,
        target_id=payload.target_id,
        path=evaluation.target.path,
        action=matched.name,
        action_exists=True,
        allowed=matched.allowed,
        user_allowed=matched.user_allowed,
        app_allowed=matched.app_allowed,
        engine=evaluation.engine,
        sources=matched.sources,
        app_sources=matched.app_sources,
    )


def _matching_grant_sources(
    grants: list[DataGrant],
    target_names: dict[tuple[str, UUID], str],
    internal_user_id_str: str | None,
    display_name: str,
    user_group_map: dict[str, str],
) -> list[DataGrantSource]:
    matched: list[DataGrantSource] = []
    for grant in grants:
        if grant.subject_type == "public":
            matched.append(
                DataGrantSource(
                    target_type=grant.target_type,  # type: ignore[arg-type]
                    target_id=grant.target_id,
                    target_name=target_names.get((grant.target_type, grant.target_id), ""),
                    subject_type="public",
                    subject_label="Everyone (user:*)",
                )
            )
        elif grant.subject_type == "user" and (
            (internal_user_id_str is not None and grant.subject_id == internal_user_id_str)
            or (internal_user_id_str is None and grant.subject_id == display_name)
        ):
            matched.append(
                DataGrantSource(
                    target_type=grant.target_type,  # type: ignore[arg-type]
                    target_id=grant.target_id,
                    target_name=target_names.get((grant.target_type, grant.target_id), ""),
                    subject_type="user",
                    subject_label=display_name,
                )
            )
        elif grant.subject_type == "group" and grant.subject_id in user_group_map:
            matched.append(
                DataGrantSource(
                    target_type=grant.target_type,  # type: ignore[arg-type]
                    target_id=grant.target_id,
                    target_name=target_names.get((grant.target_type, grant.target_id), ""),
                    subject_type="group",
                    subject_label=user_group_map[grant.subject_id],
                )
            )
    return matched


async def _get_user_data_inventory(
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_auth_principal)],
    db: Annotated[AsyncSession, Depends(get_db)],
    user_id: Annotated[UUID | None, Query()] = None,
    user: Annotated[str | None, Query(max_length=128)] = None,
    app_id: Annotated[UUID | None, Query()] = None,
    app: Annotated[str | None, Query(max_length=128)] = None,
    source_id: Annotated[UUID | None, Query()] = None,
    action: Annotated[str | None, Query(max_length=64)] = None,
) -> UserDataInventoryResponse:
    """List data permissions for User, APP only (when user omitted), or User ∩ APP."""
    has_user = user_id is not None or (user is not None and bool(user.strip()))
    app_obj = await _resolve_principal_app(
        principal=principal,
        app_id=app_id,
        app_identifier=app,
        db=db,
        required=False,
    )
    has_app = app_obj is not None
    if not has_user and not has_app:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="At least one of user / user_id or app / app_id must be provided",
        )

    internal_user: User | None = None
    display_name = ""
    spicedb_subject_id: str | None = None
    user_groups: list[Group] = []
    if has_user:
        internal_user, display_name, spicedb_subject_id, user_groups = await _resolve_subject(
            user_id=user_id,
            user_identifier=user,
            db=db,
        )

    app_id_str = str(app_obj.id) if app_obj is not None else None
    mode: EvaluationMode = (
        "intersection" if (has_user and has_app) else ("app_only" if has_app else "user_only")
    )

    user_group_map = {str(group.id): group.name for group in user_groups}
    internal_user_id_str = str(internal_user.id) if internal_user is not None else None

    if source_id is not None and principal.user is not None and not principal.user.is_admin:
        explicit_source = await db.scalar(select(DataSource).where(DataSource.id == source_id))
        if explicit_source is not None:
            ensure_owner_or_admin(principal.user, explicit_source.owner_id, "data Source")

    source_stmt = (
        select(DataSource)
        .options(
            selectinload(DataSource.actions),
            selectinload(DataSource.resources).selectinload(DataResource.documents),
        )
        .order_by(DataSource.name.asc())
    )
    if principal.user is not None and not principal.user.is_admin:
        source_stmt = source_stmt.where(DataSource.owner_id == principal.user.id)
    if source_id is not None:
        source_stmt = source_stmt.where(DataSource.id == source_id)
    sources = list((await db.scalars(source_stmt)).all())

    allowed_source_ids = [s.id for s in sources]
    if allowed_source_ids:
        grant_stmt = (
            select(DataGrant)
            .where(DataGrant.source_id.in_(allowed_source_ids))
            .order_by(DataGrant.created_at.asc())
        )
        all_grants = list((await db.scalars(grant_stmt)).all())
    else:
        all_grants = []

    grants_by_node_action: dict[tuple[str, UUID, UUID], list[DataGrant]] = {}
    for grant in all_grants:
        key = (grant.target_type, grant.target_id, grant.action_id)
        grants_by_node_action.setdefault(key, []).append(grant)

    spicedb = getattr(request.app.state, "spicedb", None)
    user_allowed_slots: set[str] | None = None
    if spicedb_subject_id is not None:
        user_allowed_slots = await lookup_allowed_data_permissions(
            spicedb,
            subject_id=spicedb_subject_id,
            subject_type="user",
        )
    app_allowed_slots: set[str] | None = None
    if app_id_str is not None:
        app_allowed_slots = await lookup_allowed_data_permissions(
            spicedb,
            subject_id=app_id_str,
            subject_type="app",
        )
    engine = "spicedb" if spicedb is not None else "db_fallback"

    action_filter = action.strip().lower() if action and action.strip() else None

    def build_decision(
        target_type: str,
        target_id: UUID,
        act_id: UUID,
        act_name: str,
        lineage_grants: list[DataGrant],
        target_names: dict[tuple[str, UUID], str],
    ) -> DataActionDecision:
        slot = data_permission_slot_id(target_type, str(target_id), str(act_id))

        u_allowed: bool | None = None
        user_sources: list[DataGrantSource] = []
        if has_user:
            user_sources = _matching_grant_sources(
                lineage_grants,
                target_names,
                internal_user_id_str,
                display_name,
                user_group_map,
            )
            u_allowed = (
                (slot in user_allowed_slots)
                if user_allowed_slots is not None
                else len(user_sources) > 0
            )

        a_allowed: bool | None = None
        a_sources: list[DataGrantSource] = []
        if app_obj is not None and app_id_str is not None:
            a_sources = _matching_app_grant_sources(
                lineage_grants,
                target_names,
                app_id_str,
                app_obj.name,
            )
            a_allowed = (
                (slot in app_allowed_slots) if app_allowed_slots is not None else len(a_sources) > 0
            )

        if mode == "intersection":
            effective = bool(u_allowed) and bool(a_allowed)
        elif mode == "app_only":
            effective = bool(a_allowed)
        else:
            effective = bool(u_allowed)

        return DataActionDecision(
            id=act_id,
            name=act_name,
            allowed=effective,
            user_allowed=u_allowed,
            app_allowed=a_allowed,
            sources=user_sources if u_allowed else [],
            app_sources=a_sources if a_allowed else [],
        )

    total_resources = 0
    total_documents = 0
    accessible_sources = 0
    accessible_resources = 0
    accessible_documents = 0
    source_results: list[UserDataSourcePermissions] = []

    for src in sources:
        target_names: dict[tuple[str, UUID], str] = {("source", src.id): src.name}
        for res in src.resources:
            target_names[("resource", res.id)] = res.name
            for doc in res.documents:
                target_names[("document", doc.id)] = doc.name

        filtered_actions = [
            act for act in src.actions if action_filter is None or act.name == action_filter
        ]

        src_decisions: list[DataActionDecision] = []
        src_allowed: list[str] = []
        for act in filtered_actions:
            direct_grants = grants_by_node_action.get(("source", src.id, act.id), [])
            decision = build_decision(
                "source",
                src.id,
                act.id,
                act.name,
                direct_grants,
                target_names,
            )
            if decision.allowed:
                src_allowed.append(act.name)
            src_decisions.append(decision)
        if src_allowed:
            accessible_sources += 1

        res_results: list[UserDataResourcePermissions] = []
        for res in src.resources:
            total_resources += 1
            res_decisions: list[DataActionDecision] = []
            res_allowed: list[str] = []
            for act in filtered_actions:
                lineage_grants = grants_by_node_action.get(
                    ("source", src.id, act.id), []
                ) + grants_by_node_action.get(("resource", res.id, act.id), [])
                decision = build_decision(
                    "resource",
                    res.id,
                    act.id,
                    act.name,
                    lineage_grants,
                    target_names,
                )
                if decision.allowed:
                    res_allowed.append(act.name)
                res_decisions.append(decision)
            if res_allowed:
                accessible_resources += 1

            doc_results: list[UserDataDocumentPermissions] = []
            for doc in res.documents:
                total_documents += 1
                doc_decisions: list[DataActionDecision] = []
                doc_allowed: list[str] = []
                for act in filtered_actions:
                    lineage_grants = (
                        grants_by_node_action.get(("source", src.id, act.id), [])
                        + grants_by_node_action.get(("resource", res.id, act.id), [])
                        + grants_by_node_action.get(("document", doc.id, act.id), [])
                    )
                    decision = build_decision(
                        "document",
                        doc.id,
                        act.id,
                        act.name,
                        lineage_grants,
                        target_names,
                    )
                    if decision.allowed:
                        doc_allowed.append(act.name)
                    doc_decisions.append(decision)
                if doc_allowed:
                    accessible_documents += 1
                doc_results.append(
                    UserDataDocumentPermissions(
                        id=doc.id,
                        name=doc.name,
                        path=f"{src.name} / {res.name} / {doc.name}",
                        allowed_actions=doc_allowed,
                        actions=doc_decisions,
                    )
                )

            res_results.append(
                UserDataResourcePermissions(
                    id=res.id,
                    name=res.name,
                    path=f"{src.name} / {res.name}",
                    allowed_actions=res_allowed,
                    actions=res_decisions,
                    documents=doc_results,
                )
            )

        source_results.append(
            UserDataSourcePermissions(
                id=src.id,
                name=src.name,
                path=src.name,
                allowed_actions=src_allowed,
                actions=src_decisions,
                resources=res_results,
            )
        )

    user_summary = (
        PdpUserSummary(
            id=internal_user.id if internal_user is not None else None,
            username=display_name,
            is_external=internal_user is None,
            spicedb_subject=f"user:{spicedb_subject_id}",
            groups=[GroupSummary(id=g.id, name=g.name) for g in user_groups],
        )
        if has_user and spicedb_subject_id is not None
        else None
    )
    app_summary = (
        PdpAppSummary(
            id=app_obj.id,
            name=app_obj.name,
            owner_id=app_obj.owner_id,
            owner_username=app_obj.owner.username,
        )
        if app_obj is not None
        else None
    )

    return UserDataInventoryResponse(
        mode=mode,
        user=user_summary,
        app=app_summary,
        intersection_mode=mode == "intersection",
        engine=engine,
        summary=UserDataInventorySummary(
            total_sources=len(sources),
            total_resources=total_resources,
            total_documents=total_documents,
            accessible_sources=accessible_sources,
            accessible_resources=accessible_resources,
            accessible_documents=accessible_documents,
        ),
        sources=source_results,
    )


async def _resolve_app(
    app_id: UUID | None,
    app_identifier: str | None,
    db: AsyncSession,
) -> App:
    if app_id is not None:
        app_obj = await db.scalar(
            select(App).options(selectinload(App.owner)).where(App.id == app_id)
        )
        if app_obj is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="APP not found")
        return app_obj

    cleaned = (app_identifier or "").strip()
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Please provide an APP ID or APP name",
        )

    try:
        parsed_uuid = UUID(cleaned)
    except ValueError:
        parsed_uuid = None

    if parsed_uuid is not None:
        app_obj = await db.scalar(
            select(App).options(selectinload(App.owner)).where(App.id == parsed_uuid)
        )
        if app_obj is not None:
            return app_obj

    app_obj = await db.scalar(
        select(App).options(selectinload(App.owner)).where(App.name == cleaned)
    )
    if app_obj is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="APP not found")
    return app_obj


def _matching_app_grant_sources(
    grants: list[DataGrant],
    target_names: dict[tuple[str, UUID], str],
    app_id_str: str,
    app_name: str,
) -> list[DataGrantSource]:
    return [
        DataGrantSource(
            target_type=grant.target_type,  # type: ignore[arg-type]
            target_id=grant.target_id,
            target_name=target_names.get((grant.target_type, grant.target_id), ""),
            subject_type="app",
            subject_label=app_name,
        )
        for grant in grants
        if grant.subject_type == "app" and grant.subject_id == app_id_str
    ]


async def _get_app_data_inventory(
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_auth_principal)],
    db: Annotated[AsyncSession, Depends(get_db)],
    app_id: Annotated[UUID | None, Query()] = None,
    app: Annotated[str | None, Query(max_length=128)] = None,
    source_id: Annotated[UUID | None, Query()] = None,
    action: Annotated[str | None, Query(max_length=64)] = None,
) -> AppDataInventoryResponse:
    """List all data permissions an APP has across Source > Resource > Document."""
    app_obj = await _resolve_principal_app(
        principal=principal,
        app_id=app_id,
        app_identifier=app,
        db=db,
        required=True,
    )
    assert app_obj is not None
    app_id_str = str(app_obj.id)

    if source_id is not None and principal.user is not None and not principal.user.is_admin:
        explicit_source = await db.scalar(select(DataSource).where(DataSource.id == source_id))
        if explicit_source is not None:
            ensure_owner_or_admin(principal.user, explicit_source.owner_id, "data Source")

    source_stmt = (
        select(DataSource)
        .options(
            selectinload(DataSource.actions),
            selectinload(DataSource.resources).selectinload(DataResource.documents),
        )
        .order_by(DataSource.name.asc())
    )
    if principal.user is not None and not principal.user.is_admin:
        source_stmt = source_stmt.where(DataSource.owner_id == principal.user.id)
    if source_id is not None:
        source_stmt = source_stmt.where(DataSource.id == source_id)
    sources = list((await db.scalars(source_stmt)).all())

    allowed_source_ids = [s.id for s in sources]
    if allowed_source_ids:
        grant_stmt = (
            select(DataGrant)
            .where(
                DataGrant.subject_type == "app",
                DataGrant.subject_id == app_id_str,
                DataGrant.source_id.in_(allowed_source_ids),
            )
            .order_by(DataGrant.created_at.asc())
        )
        all_grants = list((await db.scalars(grant_stmt)).all())
    else:
        all_grants = []

    grants_by_node_action: dict[tuple[str, UUID, UUID], list[DataGrant]] = {}
    for grant in all_grants:
        key = (grant.target_type, grant.target_id, grant.action_id)
        grants_by_node_action.setdefault(key, []).append(grant)

    spicedb = getattr(request.app.state, "spicedb", None)
    allowed_slots = await lookup_allowed_data_permissions(
        spicedb,
        subject_id=app_id_str,
        subject_type="app",
    )
    engine = "spicedb" if allowed_slots is not None else "db_fallback"

    action_filter = action.strip().lower() if action and action.strip() else None

    total_resources = 0
    total_documents = 0
    accessible_sources = 0
    accessible_resources = 0
    accessible_documents = 0
    source_results: list[UserDataSourcePermissions] = []

    for src in sources:
        target_names: dict[tuple[str, UUID], str] = {("source", src.id): src.name}
        for res in src.resources:
            target_names[("resource", res.id)] = res.name
            for doc in res.documents:
                target_names[("document", doc.id)] = doc.name

        filtered_actions = [
            act for act in src.actions if action_filter is None or act.name == action_filter
        ]

        src_decisions: list[DataActionDecision] = []
        src_allowed: list[str] = []
        for act in filtered_actions:
            direct_grants = grants_by_node_action.get(("source", src.id, act.id), [])
            matched = _matching_app_grant_sources(
                direct_grants,
                target_names,
                app_id_str,
                app_obj.name,
            )
            slot = data_permission_slot_id("source", str(src.id), str(act.id))
            is_allowed = (slot in allowed_slots) if allowed_slots is not None else len(matched) > 0
            if is_allowed:
                src_allowed.append(act.name)
            src_decisions.append(
                DataActionDecision(
                    id=act.id,
                    name=act.name,
                    allowed=is_allowed,
                    sources=matched if is_allowed else [],
                )
            )
        if src_allowed:
            accessible_sources += 1

        res_results: list[UserDataResourcePermissions] = []
        for res in src.resources:
            total_resources += 1
            res_decisions: list[DataActionDecision] = []
            res_allowed: list[str] = []
            for act in filtered_actions:
                lineage_grants = grants_by_node_action.get(
                    ("source", src.id, act.id), []
                ) + grants_by_node_action.get(("resource", res.id, act.id), [])
                matched = _matching_app_grant_sources(
                    lineage_grants,
                    target_names,
                    app_id_str,
                    app_obj.name,
                )
                slot = data_permission_slot_id("resource", str(res.id), str(act.id))
                is_allowed = (
                    (slot in allowed_slots) if allowed_slots is not None else len(matched) > 0
                )
                if is_allowed:
                    res_allowed.append(act.name)
                res_decisions.append(
                    DataActionDecision(
                        id=act.id,
                        name=act.name,
                        allowed=is_allowed,
                        sources=matched if is_allowed else [],
                    )
                )
            if res_allowed:
                accessible_resources += 1

            doc_results: list[UserDataDocumentPermissions] = []
            for doc in res.documents:
                total_documents += 1
                doc_decisions: list[DataActionDecision] = []
                doc_allowed: list[str] = []
                for act in filtered_actions:
                    lineage_grants = (
                        grants_by_node_action.get(("source", src.id, act.id), [])
                        + grants_by_node_action.get(("resource", res.id, act.id), [])
                        + grants_by_node_action.get(("document", doc.id, act.id), [])
                    )
                    matched = _matching_app_grant_sources(
                        lineage_grants,
                        target_names,
                        app_id_str,
                        app_obj.name,
                    )
                    slot = data_permission_slot_id("document", str(doc.id), str(act.id))
                    is_allowed = (
                        (slot in allowed_slots) if allowed_slots is not None else len(matched) > 0
                    )
                    if is_allowed:
                        doc_allowed.append(act.name)
                    doc_decisions.append(
                        DataActionDecision(
                            id=act.id,
                            name=act.name,
                            allowed=is_allowed,
                            sources=matched if is_allowed else [],
                        )
                    )
                if doc_allowed:
                    accessible_documents += 1
                doc_results.append(
                    UserDataDocumentPermissions(
                        id=doc.id,
                        name=doc.name,
                        path=f"{src.name} / {res.name} / {doc.name}",
                        allowed_actions=doc_allowed,
                        actions=doc_decisions,
                    )
                )

            res_results.append(
                UserDataResourcePermissions(
                    id=res.id,
                    name=res.name,
                    path=f"{src.name} / {res.name}",
                    allowed_actions=res_allowed,
                    actions=res_decisions,
                    documents=doc_results,
                )
            )

        source_results.append(
            UserDataSourcePermissions(
                id=src.id,
                name=src.name,
                path=src.name,
                allowed_actions=src_allowed,
                actions=src_decisions,
                resources=res_results,
            )
        )

    return AppDataInventoryResponse(
        app=PdpAppSummary(
            id=app_obj.id,
            name=app_obj.name,
            owner_id=app_obj.owner_id,
            owner_username=app_obj.owner.username,
        ),
        spicedb_subject=f"app:{app_id_str}",
        engine=engine,
        summary=UserDataInventorySummary(
            total_sources=len(sources),
            total_resources=total_resources,
            total_documents=total_documents,
            accessible_sources=accessible_sources,
            accessible_resources=accessible_resources,
            accessible_documents=accessible_documents,
        ),
        sources=source_results,
    )


async def _check_app_data_permission(
    payload: AppDataPermissionCheckRequest,
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_auth_principal)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> AppDataPermissionCheckResponse:
    app_obj = await _resolve_principal_app(
        principal=principal,
        app_id=payload.app_id,
        app_identifier=payload.app,
        db=db,
        required=True,
    )
    assert app_obj is not None
    source, resource, doc = await _resolve_target_lineage(
        payload.target_type,
        payload.target_id,
        db,
    )
    if principal.user is not None:
        ensure_owner_or_admin(principal.user, source.owner_id, "data Source")

    path_parts = [source.name]
    target_names: dict[tuple[str, UUID], str] = {("source", source.id): source.name}
    lineage_conditions = [(DataGrant.target_type == "source") & (DataGrant.target_id == source.id)]
    if resource is not None:
        path_parts.append(resource.name)
        target_names[("resource", resource.id)] = resource.name
        lineage_conditions.append(
            (DataGrant.target_type == "resource") & (DataGrant.target_id == resource.id)
        )
    if doc is not None:
        path_parts.append(doc.name)
        target_names[("document", doc.id)] = doc.name
        lineage_conditions.append(
            (DataGrant.target_type == "document") & (DataGrant.target_id == doc.id)
        )
    path = " / ".join(path_parts)

    matched_action = next((a for a in source.actions if a.name == payload.action), None)
    spicedb = getattr(request.app.state, "spicedb", None)
    if matched_action is None:
        return AppDataPermissionCheckResponse(
            app_id=app_obj.id,
            app_name=app_obj.name,
            target_type=payload.target_type,
            target_id=payload.target_id,
            path=path,
            action=payload.action,
            action_exists=False,
            allowed=False,
            engine="spicedb" if spicedb is not None else "db_fallback",
            sources=[],
        )

    lineage_grants = list(
        (
            await db.scalars(
                select(DataGrant).where(
                    DataGrant.action_id == matched_action.id,
                    DataGrant.subject_type == "app",
                    DataGrant.subject_id == str(app_obj.id),
                    or_(*lineage_conditions),
                )
            )
        ).all()
    )
    sources = _matching_app_grant_sources(
        lineage_grants,
        target_names,
        str(app_obj.id),
        app_obj.name,
    )

    slot_id = data_permission_slot_id(
        payload.target_type,
        str(payload.target_id),
        str(matched_action.id),
    )
    spicedb_decisions = await check_bulk_resource_permissions(
        spicedb,
        resource_type="data_permission",
        resource_ids=[slot_id],
        permission="allowed",
        user_id=str(app_obj.id),
        subject_type="app",
    )
    engine = "spicedb" if spicedb_decisions is not None else "db_fallback"
    allowed = (
        spicedb_decisions.get(slot_id, False) if spicedb_decisions is not None else len(sources) > 0
    )

    return AppDataPermissionCheckResponse(
        app_id=app_obj.id,
        app_name=app_obj.name,
        target_type=payload.target_type,
        target_id=payload.target_id,
        path=path,
        action=matched_action.name,
        action_exists=True,
        allowed=allowed,
        engine=engine,
        sources=sources if allowed else [],
    )


# ---------------------------------------------------------------------------
# Public endpoints. Console users (JWT) get the full explanation used by Permission Testing;
# APP API Key callers get only the decision, and unknown users or nodes are reported as a
# plain deny so responses never reveal what exists outside the APP's scope.
# ---------------------------------------------------------------------------


def _audit(principal: AuthPrincipal, endpoint: str, **fields: object) -> None:
    assert principal.app is not None
    details = " ".join(f"{key}={value!r}" for key, value in fields.items())
    audit_logger.info(
        "pdp api-key call app=%r app_id=%s endpoint=%s %s",
        principal.app.name,
        principal.app.id,
        endpoint,
        details,
    )


async def _none_if_not_found[T](awaitable: Awaitable[T]) -> T | None:
    try:
        return await awaitable
    except HTTPException as exc:
        if exc.status_code == status.HTTP_404_NOT_FOUND:
            return None
        raise


def _scope_inventory(sources: list[UserDataSourcePermissions]) -> ScopedDataInventoryResponse:
    """Keep only nodes with allowed actions (plus their ancestors), without decision details."""
    scoped_sources: list[ScopedDataSource] = []
    for src in sources:
        scoped_resources: list[ScopedDataResource] = []
        for res in src.resources:
            documents = [
                ScopedDataDocument(
                    id=doc.id, name=doc.name, path=doc.path, allowed_actions=doc.allowed_actions
                )
                for doc in res.documents
                if doc.allowed_actions
            ]
            if res.allowed_actions or documents:
                scoped_resources.append(
                    ScopedDataResource(
                        id=res.id,
                        name=res.name,
                        path=res.path,
                        allowed_actions=res.allowed_actions,
                        documents=documents,
                    )
                )
        if src.allowed_actions or scoped_resources:
            scoped_sources.append(
                ScopedDataSource(
                    id=src.id,
                    name=src.name,
                    path=src.path,
                    allowed_actions=src.allowed_actions,
                    resources=scoped_resources,
                )
            )
    return ScopedDataInventoryResponse(sources=scoped_sources)


@router.get("/permissions", response_model=UserAppPermissionsResponse | PdpAllowedActionsResponse)
async def get_user_app_permissions(
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_auth_principal)],
    db: Annotated[AsyncSession, Depends(get_db)],
    app_id: Annotated[UUID | None, Query()] = None,
    user_id: Annotated[UUID | None, Query()] = None,
    user: Annotated[str | None, Query(max_length=128)] = None,
) -> UserAppPermissionsResponse | PdpAllowedActionsResponse:
    result = _get_user_app_permissions(
        request=request, principal=principal, db=db, app_id=app_id, user_id=user_id, user=user
    )
    if principal.app is None:
        return await result
    evaluation = await _none_if_not_found(result)
    allowed_actions = evaluation.allowed_actions if evaluation is not None else []
    _audit(principal, "permissions", user=user or user_id, allowed_actions=allowed_actions)
    return PdpAllowedActionsResponse(allowed_actions=allowed_actions)


@router.post("/check", response_model=PermissionCheckResponse | PdpDecisionResponse)
async def check_permission(
    payload: PermissionCheckRequest,
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_auth_principal)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> PermissionCheckResponse | PdpDecisionResponse:
    result = _check_permission(payload=payload, request=request, principal=principal, db=db)
    if principal.app is None:
        return await result
    decision = await _none_if_not_found(result)
    allowed = decision is not None and decision.allowed
    _audit(
        principal,
        "check",
        user=payload.user or payload.user_id,
        action=payload.action,
        allowed=allowed,
    )
    return PdpDecisionResponse(allowed=allowed)


@router.get(
    "/data/permissions", response_model=UserDataPermissionsResponse | PdpAllowedActionsResponse
)
async def get_user_data_permissions(
    target_type: Annotated[DataTargetType, Query()],
    target_id: Annotated[UUID, Query()],
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_auth_principal)],
    db: Annotated[AsyncSession, Depends(get_db)],
    user_id: Annotated[UUID | None, Query()] = None,
    user: Annotated[str | None, Query(max_length=128)] = None,
    app_id: Annotated[UUID | None, Query()] = None,
    app: Annotated[str | None, Query(max_length=128)] = None,
) -> UserDataPermissionsResponse | PdpAllowedActionsResponse:
    result = _get_user_data_permissions(
        target_type=target_type,
        target_id=target_id,
        request=request,
        principal=principal,
        db=db,
        user_id=user_id,
        user=user,
        app_id=app_id,
        app=app,
    )
    if principal.app is None:
        return await result
    evaluation = await _none_if_not_found(result)
    allowed_actions = evaluation.allowed_actions if evaluation is not None else []
    _audit(
        principal,
        "data/permissions",
        user=user or user_id,
        target=f"{target_type}:{target_id}",
        allowed_actions=allowed_actions,
    )
    return PdpAllowedActionsResponse(allowed_actions=allowed_actions)


@router.post("/data/check", response_model=DataPermissionCheckResponse | PdpDecisionResponse)
async def check_data_permission(
    payload: DataPermissionCheckRequest,
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_auth_principal)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> DataPermissionCheckResponse | PdpDecisionResponse:
    result = _check_data_permission(payload=payload, request=request, principal=principal, db=db)
    if principal.app is None:
        return await result
    decision = await _none_if_not_found(result)
    allowed = decision is not None and decision.allowed
    _audit(
        principal,
        "data/check",
        user=payload.user or payload.user_id,
        target=f"{payload.target_type}:{payload.target_id}",
        action=payload.action,
        allowed=allowed,
    )
    return PdpDecisionResponse(allowed=allowed)


@router.get(
    "/data/user-permissions",
    response_model=UserDataInventoryResponse | ScopedDataInventoryResponse,
)
async def get_user_data_inventory(
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_auth_principal)],
    db: Annotated[AsyncSession, Depends(get_db)],
    user_id: Annotated[UUID | None, Query()] = None,
    user: Annotated[str | None, Query(max_length=128)] = None,
    app_id: Annotated[UUID | None, Query()] = None,
    app: Annotated[str | None, Query(max_length=128)] = None,
    source_id: Annotated[UUID | None, Query()] = None,
    action: Annotated[str | None, Query(max_length=64)] = None,
) -> UserDataInventoryResponse | ScopedDataInventoryResponse:
    """List data permissions for User, APP only (when user omitted), or User ∩ APP."""
    result = _get_user_data_inventory(
        request=request,
        principal=principal,
        db=db,
        user_id=user_id,
        user=user,
        app_id=app_id,
        app=app,
        source_id=source_id,
        action=action,
    )
    if principal.app is None:
        return await result
    inventory = await _none_if_not_found(result)
    scoped = _scope_inventory(inventory.sources if inventory is not None else [])
    _audit(principal, "data/user-permissions", user=user or user_id, sources=len(scoped.sources))
    return scoped


@router.get(
    "/data/app-permissions",
    response_model=AppDataInventoryResponse | ScopedDataInventoryResponse,
)
async def get_app_data_inventory(
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_auth_principal)],
    db: Annotated[AsyncSession, Depends(get_db)],
    app_id: Annotated[UUID | None, Query()] = None,
    app: Annotated[str | None, Query(max_length=128)] = None,
    source_id: Annotated[UUID | None, Query()] = None,
    action: Annotated[str | None, Query(max_length=64)] = None,
) -> AppDataInventoryResponse | ScopedDataInventoryResponse:
    """List all data permissions an APP has across Source > Resource > Document."""
    result = _get_app_data_inventory(
        request=request,
        principal=principal,
        db=db,
        app_id=app_id,
        app=app,
        source_id=source_id,
        action=action,
    )
    if principal.app is None:
        return await result
    inventory = await _none_if_not_found(result)
    scoped = _scope_inventory(inventory.sources if inventory is not None else [])
    _audit(principal, "data/app-permissions", sources=len(scoped.sources))
    return scoped


@router.post("/data/app-check", response_model=AppDataPermissionCheckResponse | PdpDecisionResponse)
async def check_app_data_permission(
    payload: AppDataPermissionCheckRequest,
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_auth_principal)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> AppDataPermissionCheckResponse | PdpDecisionResponse:
    result = _check_app_data_permission(
        payload=payload, request=request, principal=principal, db=db
    )
    if principal.app is None:
        return await result
    decision = await _none_if_not_found(result)
    allowed = decision is not None and decision.allowed
    _audit(
        principal,
        "data/app-check",
        target=f"{payload.target_type}:{payload.target_id}",
        action=payload.action,
        allowed=allowed,
    )
    return PdpDecisionResponse(allowed=allowed)
