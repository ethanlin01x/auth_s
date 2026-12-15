from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import delete, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import (
    AuthPrincipal,
    ensure_owner_or_admin,
    get_auth_principal,
    require_admin,
)
from app.db.session import get_db
from app.models.app import App
from app.models.data import (
    DataDocument,
    DataGrant,
    DataResource,
    DataSource,
    DataSourceAction,
    GlobalDataAction,
)
from app.models.group import Group
from app.models.user import User
from app.schemas.data import (
    DataDocumentCreateRequest,
    DataDocumentResponse,
    DataGrantCreateRequest,
    DataGrantResponse,
    DataNodeGrantsResponse,
    DataResourceCreateRequest,
    DataResourceResponse,
    DataSourceActionCreateRequest,
    DataSourceActionResponse,
    DataSourceCreateRequest,
    DataSourceResponse,
    DataSourceUpdateRequest,
    DataTargetType,
    GlobalDataActionCreateRequest,
    GlobalDataActionResponse,
)
from app.spicedb.client import (
    check_bulk_resource_permissions,
    data_permission_slot_id,
    delete_relationship,
    delete_resource_relationships,
    delete_subject_relationships,
    lookup_allowed_data_permissions,
    to_external_spicedb_subject_id,
    touch_relationship,
    touch_relationships_batch,
)

router = APIRouter(prefix="/data", tags=["data"])

WRITE_DATA_ACTIONS: tuple[str, ...] = ("write", "insert", "manage")
DELETE_DATA_ACTIONS: tuple[str, ...] = ("delete", "manage")
MANAGE_WRITE_DATA_ACTIONS: tuple[str, ...] = ("manage", "write")
MANAGE_DELETE_DATA_ACTIONS: tuple[str, ...] = ("manage", "delete")


def _to_action_response(
    action: DataSourceAction,
    global_names: set[str] | None = None,
) -> DataSourceActionResponse:
    return DataSourceActionResponse(
        id=action.id,
        source_id=action.source_id,
        name=action.name,
        is_global=action.name in global_names if global_names is not None else False,
        created_at=action.created_at,
    )


def _to_document_response(doc: DataDocument) -> DataDocumentResponse:
    return DataDocumentResponse(
        id=doc.id,
        resource_id=doc.resource_id,
        name=doc.name,
        created_at=doc.created_at,
    )


def _to_resource_response(
    resource: DataResource,
    include_documents: bool = True,
) -> DataResourceResponse:
    documents = (
        [_to_document_response(doc) for doc in resource.documents] if include_documents else []
    )
    return DataResourceResponse(
        id=resource.id,
        source_id=resource.source_id,
        name=resource.name,
        created_at=resource.created_at,
        documents=documents,
    )


def _to_source_response(
    source: DataSource,
    global_names: set[str] | None = None,
) -> DataSourceResponse:
    return DataSourceResponse(
        id=source.id,
        name=source.name,
        owner_id=source.owner_id,
        owner_username=source.owner.username,
        created_at=source.created_at,
        actions=[_to_action_response(action, global_names) for action in source.actions],
        resources=[_to_resource_response(res) for res in source.resources],
    )


async def _get_global_action_names(db: AsyncSession) -> set[str]:
    names = (await db.scalars(select(GlobalDataAction.name))).all()
    return set(names)


def _grant_spicedb_subject(
    subject_type: str,
    subject_id: str,
    is_external_user: bool = False,
) -> tuple[str, str, str]:
    if subject_type == "public":
        return "user", "*", ""
    if subject_type == "group":
        return "group", subject_id, "member"
    if subject_type == "app":
        return "app", subject_id, ""
    if is_external_user:
        return "user", to_external_spicedb_subject_id(subject_id), ""
    return "user", subject_id, ""


async def _cleanup_slots(spicedb: object, slot_ids: list[str]) -> None:
    for slot_id in slot_ids:
        await delete_resource_relationships(
            spicedb,  # type: ignore[arg-type]
            resource_type="data_permission",
            resource_id=slot_id,
        )
        await delete_subject_relationships(
            spicedb,  # type: ignore[arg-type]
            subject_type="data_permission",
            subject_id=slot_id,
        )


async def _resolve_target_lineage(
    target_type: DataTargetType,
    target_id: UUID,
    db: AsyncSession,
) -> tuple[DataSource, DataResource | None, DataDocument | None]:
    if target_type == "source":
        source = await db.scalar(
            select(DataSource)
            .options(selectinload(DataSource.actions))
            .where(DataSource.id == target_id)
        )
        if source is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found")
        return source, None, None

    if target_type == "resource":
        resource = await db.scalar(
            select(DataResource)
            .options(selectinload(DataResource.source).selectinload(DataSource.actions))
            .where(DataResource.id == target_id)
        )
        if resource is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resource not found")
        return resource.source, resource, None

    doc = await db.scalar(
        select(DataDocument)
        .options(
            selectinload(DataDocument.resource)
            .selectinload(DataResource.source)
            .selectinload(DataSource.actions)
        )
        .where(DataDocument.id == target_id)
    )
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    return doc.resource.source, doc.resource, doc


async def _serialize_grants(
    grants: list[DataGrant],
    target_names: dict[tuple[str, UUID], str],
    db: AsyncSession,
) -> list[DataGrantResponse]:
    user_uuids: set[UUID] = set()
    group_uuids: set[UUID] = set()
    app_uuids: set[UUID] = set()
    for grant in grants:
        if grant.subject_type == "user":
            try:
                user_uuids.add(UUID(grant.subject_id))
            except ValueError:
                pass
        elif grant.subject_type == "group":
            try:
                group_uuids.add(UUID(grant.subject_id))
            except ValueError:
                pass
        elif grant.subject_type == "app":
            try:
                app_uuids.add(UUID(grant.subject_id))
            except ValueError:
                pass

    user_map: dict[str, str] = {}
    if user_uuids:
        users = (await db.scalars(select(User).where(User.id.in_(user_uuids)))).all()
        user_map = {str(u.id): u.username for u in users}

    group_map: dict[str, str] = {}
    if group_uuids:
        groups = (await db.scalars(select(Group).where(Group.id.in_(group_uuids)))).all()
        group_map = {str(g.id): g.name for g in groups}

    app_map: dict[str, str] = {}
    if app_uuids:
        apps = (await db.scalars(select(App).where(App.id.in_(app_uuids)))).all()
        app_map = {str(a.id): a.name for a in apps}

    responses: list[DataGrantResponse] = []
    for grant in grants:
        subject_is_external = False
        if grant.subject_type == "public":
            label = "Everyone (user:*)"
        elif grant.subject_type == "group":
            label = group_map.get(grant.subject_id, grant.subject_id)
        elif grant.subject_type == "app":
            label = app_map.get(grant.subject_id, grant.subject_id)
        elif grant.subject_id in user_map:
            label = user_map[grant.subject_id]
        else:
            label = grant.subject_id
            subject_is_external = True

        responses.append(
            DataGrantResponse(
                id=grant.id,
                source_id=grant.source_id,
                target_type=grant.target_type,  # type: ignore[arg-type]
                target_id=grant.target_id,
                target_name=target_names.get((grant.target_type, grant.target_id), ""),
                action_id=grant.action_id,
                action_name=grant.action.name,
                subject_type=grant.subject_type,  # type: ignore[arg-type]
                subject_id=grant.subject_id,
                subject_label=label,
                subject_is_external=subject_is_external,
                created_at=grant.created_at,
            )
        )
    return responses


async def _ensure_principal_data_access(
    principal: AuthPrincipal,
    source: DataSource,
    target_type: DataTargetType,
    target_id: UUID,
    request: Request,
    db: AsyncSession,
    required_actions: tuple[str, ...] | None = None,
    resource: DataResource | None = None,
    doc: DataDocument | None = None,
) -> None:
    """Enforce either Console User RBAC (Admin/Owner) or APP API Key SpiceDB permission."""
    if principal.user is not None:
        ensure_owner_or_admin(principal.user, source.owner_id, "data Source")
        return

    assert principal.app is not None
    app_obj = principal.app

    if required_actions is None:
        candidate_actions = list(source.actions)
    else:
        required_set = set(required_actions)
        candidate_actions = [a for a in source.actions if a.name in required_set]

    if not candidate_actions:
        needed = " / ".join(required_actions) if required_actions else "any data"
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"APP '{app_obj.name}' is not allowed to perform this operation "
                f"(requires {needed} permission)"
            ),
        )

    spicedb = getattr(request.app.state, "spicedb", None)
    slot_ids = [
        data_permission_slot_id(target_type, str(target_id), str(act.id))
        for act in candidate_actions
    ]
    spicedb_decisions = await check_bulk_resource_permissions(
        spicedb,
        resource_type="data_permission",
        resource_ids=slot_ids,
        permission="allowed",
        user_id=str(app_obj.id),
        subject_type="app",
    )

    if spicedb_decisions is not None:
        allowed = any(spicedb_decisions.values())
    else:
        lineage_conditions = [
            (DataGrant.target_type == "source") & (DataGrant.target_id == source.id),
        ]
        if resource is not None:
            lineage_conditions.append(
                (DataGrant.target_type == "resource") & (DataGrant.target_id == resource.id)
            )
        if doc is not None:
            lineage_conditions.append(
                (DataGrant.target_type == "document") & (DataGrant.target_id == doc.id)
            )
        candidate_action_ids = [a.id for a in candidate_actions]
        matched_grant = await db.scalar(
            select(DataGrant.id)
            .where(
                DataGrant.subject_type == "app",
                DataGrant.subject_id == str(app_obj.id),
                DataGrant.action_id.in_(candidate_action_ids),
                or_(*lineage_conditions),
            )
            .limit(1)
        )
        allowed = matched_grant is not None

    if not allowed:
        needed = " / ".join(required_actions) if required_actions else "any data"
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"APP '{app_obj.name}' is not allowed to perform this operation on the target node "
                f"(requires {needed} permission)"
            ),
        )


def _filter_sources_for_app(
    sources: list[DataSource],
    allowed_nodes: set[tuple[str, str]],
    global_names: set[str],
) -> list[DataSourceResponse]:
    filtered: list[DataSourceResponse] = []
    for source in sources:
        src_allowed = ("source", str(source.id)) in allowed_nodes
        res_items: list[DataResourceResponse] = []
        for res in source.resources:
            res_allowed = src_allowed or ("resource", str(res.id)) in allowed_nodes
            doc_items = [
                _to_document_response(doc)
                for doc in res.documents
                if res_allowed or ("document", str(doc.id)) in allowed_nodes
            ]
            if res_allowed or doc_items:
                res_items.append(
                    DataResourceResponse(
                        id=res.id,
                        source_id=res.source_id,
                        name=res.name,
                        created_at=res.created_at,
                        documents=doc_items,
                    )
                )
        if src_allowed or res_items:
            filtered.append(
                DataSourceResponse(
                    id=source.id,
                    name=source.name,
                    owner_id=source.owner_id,
                    owner_username=source.owner.username,
                    created_at=source.created_at,
                    actions=[_to_action_response(a, global_names) for a in source.actions],
                    resources=res_items,
                )
            )
    return filtered


@router.get("/global-actions", response_model=list[GlobalDataActionResponse])
async def list_global_data_actions(
    _principal: Annotated[AuthPrincipal, Depends(get_auth_principal)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[GlobalDataActionResponse]:
    actions = (
        await db.scalars(select(GlobalDataAction).order_by(GlobalDataAction.name.asc()))
    ).all()
    return [
        GlobalDataActionResponse(
            id=item.id,
            name=item.name,
            created_at=item.created_at,
        )
        for item in actions
    ]


@router.post(
    "/global-actions",
    response_model=GlobalDataActionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_global_data_action(
    payload: GlobalDataActionCreateRequest,
    request: Request,
    _current_user: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> GlobalDataActionResponse:
    existing = await db.scalar(
        select(GlobalDataAction).where(GlobalDataAction.name == payload.name)
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"System-wide Action '{payload.name}' already exists",
        )

    global_action = GlobalDataAction(name=payload.name)
    db.add(global_action)

    # Propagate to all existing Sources that don't yet have this action
    sources = list(
        (
            await db.scalars(
                select(DataSource).options(
                    selectinload(DataSource.actions),
                    selectinload(DataSource.resources).selectinload(DataResource.documents),
                )
            )
        ).all()
    )

    added_source_actions: list[tuple[DataSource, DataSourceAction]] = []
    for src in sources:
        if any(a.name == payload.name for a in src.actions):
            continue
        src_action = DataSourceAction(source_id=src.id, name=payload.name)
        db.add(src_action)
        added_source_actions.append((src, src_action))

    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"System-wide Action '{payload.name}' already exists",
        ) from exc

    await db.refresh(global_action)

    # Wire SpiceDB inheritance edges for all newly added Source actions
    parent_tuples: list[tuple[str, str, str, str, str, str]] = []
    for src, src_action in added_source_actions:
        aid = str(src_action.id)
        source_slot = data_permission_slot_id("source", str(src.id), aid)
        for res in src.resources:
            res_slot = data_permission_slot_id("resource", str(res.id), aid)
            parent_tuples.append(
                ("data_permission", res_slot, "parent", "data_permission", source_slot, "")
            )
            for doc in res.documents:
                doc_slot = data_permission_slot_id("document", str(doc.id), aid)
                parent_tuples.append(
                    ("data_permission", doc_slot, "parent", "data_permission", res_slot, "")
                )

    spicedb = getattr(request.app.state, "spicedb", None)
    await touch_relationships_batch(spicedb, parent_tuples)

    return GlobalDataActionResponse(
        id=global_action.id,
        name=global_action.name,
        created_at=global_action.created_at,
        applied_sources_count=len(added_source_actions),
    )


@router.delete("/global-actions/{action_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_global_data_action(
    action_id: UUID,
    request: Request,
    _current_user: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    global_action = await db.scalar(
        select(GlobalDataAction).where(GlobalDataAction.id == action_id)
    )
    if global_action is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="System-wide Action not found"
        )

    # Collect matching per-Source actions to remove and clean up SpiceDB slots
    sources = list(
        (
            await db.scalars(
                select(DataSource).options(
                    selectinload(DataSource.actions),
                    selectinload(DataSource.resources).selectinload(DataResource.documents),
                )
            )
        ).all()
    )

    slot_ids: list[str] = []
    for src in sources:
        matched_action = next((a for a in src.actions if a.name == global_action.name), None)
        if matched_action is None:
            continue
        aid = str(matched_action.id)
        slot_ids.append(data_permission_slot_id("source", str(src.id), aid))
        for res in src.resources:
            slot_ids.append(data_permission_slot_id("resource", str(res.id), aid))
            for doc in res.documents:
                slot_ids.append(data_permission_slot_id("document", str(doc.id), aid))
        await db.delete(matched_action)

    await db.delete(global_action)
    await db.commit()

    spicedb = getattr(request.app.state, "spicedb", None)
    await _cleanup_slots(spicedb, slot_ids)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/sources", response_model=list[DataSourceResponse])
async def list_data_sources(
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_auth_principal)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[DataSourceResponse]:
    global_names = await _get_global_action_names(db)
    stmt = (
        select(DataSource)
        .options(
            selectinload(DataSource.owner),
            selectinload(DataSource.actions),
            selectinload(DataSource.resources).selectinload(DataResource.documents),
        )
        .order_by(DataSource.name.asc())
    )
    if principal.user is not None:
        if not principal.user.is_admin:
            stmt = stmt.where(DataSource.owner_id == principal.user.id)
        result = await db.scalars(stmt)
        return [_to_source_response(source, global_names) for source in result.all()]

    assert principal.app is not None
    all_sources = list((await db.scalars(stmt)).all())
    app_id_str = str(principal.app.id)

    spicedb = getattr(request.app.state, "spicedb", None)
    allowed_slots = await lookup_allowed_data_permissions(
        spicedb,
        subject_id=app_id_str,
        subject_type="app",
    )
    allowed_nodes: set[tuple[str, str]] = set()
    if allowed_slots is not None:
        for slot in allowed_slots:
            parts = slot.split("/")
            if len(parts) == 3:
                allowed_nodes.add((parts[0], parts[1]))
    else:
        grants = (
            await db.scalars(
                select(DataGrant).where(
                    DataGrant.subject_type == "app",
                    DataGrant.subject_id == app_id_str,
                )
            )
        ).all()
        for grant in grants:
            allowed_nodes.add((grant.target_type, str(grant.target_id)))

    return _filter_sources_for_app(all_sources, allowed_nodes, global_names)


@router.post("/sources", response_model=DataSourceResponse, status_code=status.HTTP_201_CREATED)
async def create_data_source(
    payload: DataSourceCreateRequest,
    current_user: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> DataSourceResponse:
    target_owner_id = payload.owner_id or current_user.id
    owner = await db.scalar(select(User).where(User.id == target_owner_id))
    if owner is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Specified Owner user not found",
        )

    existing = await db.scalar(select(DataSource).where(DataSource.name == payload.name))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Source '{payload.name}' already exists",
        )

    source = DataSource(name=payload.name, owner_id=owner.id)
    db.add(source)
    await db.flush()

    global_actions = (
        await db.scalars(select(GlobalDataAction.name).order_by(GlobalDataAction.name.asc()))
    ).all()
    initial_actions = payload.actions if payload.actions is not None else list(global_actions)
    for action_name in initial_actions:
        db.add(DataSourceAction(source_id=source.id, name=action_name))

    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Source '{payload.name}' already exists",
        ) from exc

    refreshed = await db.scalar(
        select(DataSource)
        .options(
            selectinload(DataSource.owner),
            selectinload(DataSource.actions),
            selectinload(DataSource.resources).selectinload(DataResource.documents),
        )
        .where(DataSource.id == source.id)
    )
    assert refreshed is not None
    return _to_source_response(refreshed, set(global_actions))


@router.patch("/sources/{source_id}", response_model=DataSourceResponse)
async def update_data_source(
    source_id: UUID,
    payload: DataSourceUpdateRequest,
    _current_user: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> DataSourceResponse:
    source = await db.scalar(select(DataSource).where(DataSource.id == source_id))
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found")

    new_owner = await db.scalar(select(User).where(User.id == payload.owner_id))
    if new_owner is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Specified Owner user not found",
        )

    if source.owner_id != new_owner.id:
        source.owner_id = new_owner.id
        source.owner = new_owner
        await db.commit()

    global_names = await _get_global_action_names(db)
    refreshed = await db.scalar(
        select(DataSource)
        .options(
            selectinload(DataSource.owner),
            selectinload(DataSource.actions),
            selectinload(DataSource.resources).selectinload(DataResource.documents),
        )
        .where(DataSource.id == source_id)
        .execution_options(populate_existing=True)
    )
    assert refreshed is not None
    return _to_source_response(refreshed, global_names)


@router.delete("/sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_data_source(
    source_id: UUID,
    request: Request,
    _current_user: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    source = await db.scalar(
        select(DataSource)
        .options(
            selectinload(DataSource.actions),
            selectinload(DataSource.resources).selectinload(DataResource.documents),
        )
        .where(DataSource.id == source_id)
    )
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found")

    action_ids = [str(a.id) for a in source.actions]
    slot_ids: list[str] = []
    for aid in action_ids:
        slot_ids.append(data_permission_slot_id("source", str(source.id), aid))
        for res in source.resources:
            slot_ids.append(data_permission_slot_id("resource", str(res.id), aid))
            for doc in res.documents:
                slot_ids.append(data_permission_slot_id("document", str(doc.id), aid))

    await db.delete(source)
    await db.commit()

    spicedb = getattr(request.app.state, "spicedb", None)
    await _cleanup_slots(spicedb, slot_ids)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/sources/{source_id}/actions",
    response_model=DataSourceActionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_data_source_action(
    source_id: UUID,
    payload: DataSourceActionCreateRequest,
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_auth_principal)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> DataSourceActionResponse:
    source = await db.scalar(
        select(DataSource)
        .options(
            selectinload(DataSource.actions),
            selectinload(DataSource.resources).selectinload(DataResource.documents),
        )
        .where(DataSource.id == source_id)
    )
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found")
    await _ensure_principal_data_access(
        principal=principal,
        source=source,
        target_type="source",
        target_id=source.id,
        request=request,
        db=db,
        required_actions=MANAGE_WRITE_DATA_ACTIONS,
    )

    existing = await db.scalar(
        select(DataSourceAction).where(
            DataSourceAction.source_id == source_id,
            DataSourceAction.name == payload.name,
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Source '{source.name}' already has Action '{payload.name}'",
        )

    action = DataSourceAction(source_id=source_id, name=payload.name)
    db.add(action)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Source '{source.name}' already has Action '{payload.name}'",
        ) from exc

    await db.refresh(action)

    # Wire inheritance edges across all existing resources & documents under this source
    aid = str(action.id)
    source_slot = data_permission_slot_id("source", str(source.id), aid)
    parent_tuples: list[tuple[str, str, str, str, str, str]] = []
    for res in source.resources:
        res_slot = data_permission_slot_id("resource", str(res.id), aid)
        parent_tuples.append(
            ("data_permission", res_slot, "parent", "data_permission", source_slot, "")
        )
        for doc in res.documents:
            doc_slot = data_permission_slot_id("document", str(doc.id), aid)
            parent_tuples.append(
                ("data_permission", doc_slot, "parent", "data_permission", res_slot, "")
            )

    spicedb = getattr(request.app.state, "spicedb", None)
    await touch_relationships_batch(spicedb, parent_tuples)

    global_names = await _get_global_action_names(db)
    return _to_action_response(action, global_names)


@router.delete("/sources/{source_id}/actions/{action_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_data_source_action(
    source_id: UUID,
    action_id: UUID,
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_auth_principal)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    source = await db.scalar(
        select(DataSource)
        .options(
            selectinload(DataSource.actions),
            selectinload(DataSource.resources).selectinload(DataResource.documents),
        )
        .where(DataSource.id == source_id)
    )
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found")
    await _ensure_principal_data_access(
        principal=principal,
        source=source,
        target_type="source",
        target_id=source.id,
        request=request,
        db=db,
        required_actions=MANAGE_DELETE_DATA_ACTIONS,
    )

    action = await db.scalar(
        select(DataSourceAction).where(
            DataSourceAction.id == action_id,
            DataSourceAction.source_id == source_id,
        )
    )
    if action is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Action not found")

    aid = str(action_id)
    slot_ids = [data_permission_slot_id("source", str(source.id), aid)]
    for res in source.resources:
        slot_ids.append(data_permission_slot_id("resource", str(res.id), aid))
        for doc in res.documents:
            slot_ids.append(data_permission_slot_id("document", str(doc.id), aid))

    await db.delete(action)
    await db.commit()

    spicedb = getattr(request.app.state, "spicedb", None)
    await _cleanup_slots(spicedb, slot_ids)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/sources/{source_id}/resources",
    response_model=DataResourceResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_data_resource(
    source_id: UUID,
    payload: DataResourceCreateRequest,
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_auth_principal)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> DataResourceResponse:
    source = await db.scalar(
        select(DataSource)
        .options(selectinload(DataSource.actions))
        .where(DataSource.id == source_id)
    )
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found")
    await _ensure_principal_data_access(
        principal=principal,
        source=source,
        target_type="source",
        target_id=source.id,
        request=request,
        db=db,
        required_actions=WRITE_DATA_ACTIONS,
    )

    existing = await db.scalar(
        select(DataResource).where(
            DataResource.source_id == source_id,
            DataResource.name == payload.name,
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Source '{source.name}' already has Resource '{payload.name}'",
        )

    resource = DataResource(source_id=source_id, name=payload.name)
    db.add(resource)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Source '{source.name}' already has Resource '{payload.name}'",
        ) from exc

    await db.refresh(resource)

    parent_tuples = [
        (
            "data_permission",
            data_permission_slot_id("resource", str(resource.id), str(action.id)),
            "parent",
            "data_permission",
            data_permission_slot_id("source", str(source.id), str(action.id)),
            "",
        )
        for action in source.actions
    ]
    spicedb = getattr(request.app.state, "spicedb", None)
    await touch_relationships_batch(spicedb, parent_tuples)

    return _to_resource_response(resource, include_documents=False)


@router.delete("/resources/{resource_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_data_resource(
    resource_id: UUID,
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_auth_principal)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    resource = await db.scalar(
        select(DataResource)
        .options(
            selectinload(DataResource.documents),
            selectinload(DataResource.source).selectinload(DataSource.actions),
        )
        .where(DataResource.id == resource_id)
    )
    if resource is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resource not found")
    await _ensure_principal_data_access(
        principal=principal,
        source=resource.source,
        target_type="resource",
        target_id=resource.id,
        request=request,
        db=db,
        required_actions=DELETE_DATA_ACTIONS,
        resource=resource,
    )

    doc_ids = [doc.id for doc in resource.documents]
    action_ids = [str(action.id) for action in resource.source.actions]

    slot_ids: list[str] = []
    for aid in action_ids:
        slot_ids.append(data_permission_slot_id("resource", str(resource.id), aid))
        for doc_id in doc_ids:
            slot_ids.append(data_permission_slot_id("document", str(doc_id), aid))

    grant_conditions = [
        (DataGrant.target_type == "resource") & (DataGrant.target_id == resource.id),
    ]
    if doc_ids:
        grant_conditions.append(
            (DataGrant.target_type == "document") & (DataGrant.target_id.in_(doc_ids))
        )
    await db.execute(delete(DataGrant).where(or_(*grant_conditions)))
    await db.delete(resource)
    await db.commit()

    spicedb = getattr(request.app.state, "spicedb", None)
    await _cleanup_slots(spicedb, slot_ids)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/resources/{resource_id}/documents",
    response_model=DataDocumentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_data_document(
    resource_id: UUID,
    payload: DataDocumentCreateRequest,
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_auth_principal)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> DataDocumentResponse:
    resource = await db.scalar(
        select(DataResource)
        .options(selectinload(DataResource.source).selectinload(DataSource.actions))
        .where(DataResource.id == resource_id)
    )
    if resource is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resource not found")
    await _ensure_principal_data_access(
        principal=principal,
        source=resource.source,
        target_type="resource",
        target_id=resource.id,
        request=request,
        db=db,
        required_actions=WRITE_DATA_ACTIONS,
        resource=resource,
    )

    existing = await db.scalar(
        select(DataDocument).where(
            DataDocument.resource_id == resource_id,
            DataDocument.name == payload.name,
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Resource '{resource.name}' already has Document '{payload.name}'",
        )

    doc = DataDocument(resource_id=resource_id, name=payload.name)
    db.add(doc)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Resource '{resource.name}' already has Document '{payload.name}'",
        ) from exc

    await db.refresh(doc)

    parent_tuples = [
        (
            "data_permission",
            data_permission_slot_id("document", str(doc.id), str(action.id)),
            "parent",
            "data_permission",
            data_permission_slot_id("resource", str(resource.id), str(action.id)),
            "",
        )
        for action in resource.source.actions
    ]
    spicedb = getattr(request.app.state, "spicedb", None)
    await touch_relationships_batch(spicedb, parent_tuples)

    return _to_document_response(doc)


@router.delete("/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_data_document(
    document_id: UUID,
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_auth_principal)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    doc = await db.scalar(
        select(DataDocument)
        .options(
            selectinload(DataDocument.resource)
            .selectinload(DataResource.source)
            .selectinload(DataSource.actions)
        )
        .where(DataDocument.id == document_id)
    )
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    await _ensure_principal_data_access(
        principal=principal,
        source=doc.resource.source,
        target_type="document",
        target_id=doc.id,
        request=request,
        db=db,
        required_actions=DELETE_DATA_ACTIONS,
        resource=doc.resource,
        doc=doc,
    )

    action_ids = [str(action.id) for action in doc.resource.source.actions]
    slot_ids = [data_permission_slot_id("document", str(doc.id), aid) for aid in action_ids]

    await db.execute(
        delete(DataGrant).where(
            DataGrant.target_type == "document",
            DataGrant.target_id == doc.id,
        )
    )
    await db.delete(doc)
    await db.commit()

    spicedb = getattr(request.app.state, "spicedb", None)
    await _cleanup_slots(spicedb, slot_ids)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/grants", response_model=DataNodeGrantsResponse)
async def list_data_grants(
    target_type: Annotated[DataTargetType, Query()],
    target_id: Annotated[UUID, Query()],
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_auth_principal)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> DataNodeGrantsResponse:
    source, resource, doc = await _resolve_target_lineage(target_type, target_id, db)
    await _ensure_principal_data_access(
        principal=principal,
        source=source,
        target_type=target_type,
        target_id=target_id,
        request=request,
        db=db,
        required_actions=None,
        resource=resource,
        doc=doc,
    )

    target_names: dict[tuple[str, UUID], str] = {("source", source.id): source.name}
    lineage_conditions = [(DataGrant.target_type == "source") & (DataGrant.target_id == source.id)]
    if resource is not None:
        target_names[("resource", resource.id)] = resource.name
        lineage_conditions.append(
            (DataGrant.target_type == "resource") & (DataGrant.target_id == resource.id)
        )
    if doc is not None:
        target_names[("document", doc.id)] = doc.name
        lineage_conditions.append(
            (DataGrant.target_type == "document") & (DataGrant.target_id == doc.id)
        )

    all_grants = (
        await db.scalars(
            select(DataGrant)
            .options(selectinload(DataGrant.action))
            .where(or_(*lineage_conditions))
            .order_by(DataGrant.created_at.asc())
        )
    ).all()

    serialized = await _serialize_grants(list(all_grants), target_names, db)
    direct = [g for g in serialized if g.target_type == target_type and g.target_id == target_id]
    inherited = [
        g for g in serialized if not (g.target_type == target_type and g.target_id == target_id)
    ]

    return DataNodeGrantsResponse(
        source_id=source.id,
        target_type=target_type,
        target_id=target_id,
        direct_grants=direct,
        inherited_grants=inherited,
    )


@router.get("/grants/by-app/{app_id}", response_model=list[DataGrantResponse])
async def list_app_data_grants(
    app_id: UUID,
    principal: Annotated[AuthPrincipal, Depends(get_auth_principal)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[DataGrantResponse]:
    app_obj = await db.scalar(select(App).where(App.id == app_id))
    if app_obj is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="APP not found")
    if principal.user is not None:
        ensure_owner_or_admin(principal.user, app_obj.owner_id, " APP")
    elif principal.app is not None and principal.app.id != app_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="An API Key can only query data grants of its own APP",
        )

    grants = list(
        (
            await db.scalars(
                select(DataGrant)
                .options(selectinload(DataGrant.action))
                .where(
                    DataGrant.subject_type == "app",
                    DataGrant.subject_id == str(app_id),
                )
                .order_by(DataGrant.created_at.asc())
            )
        ).all()
    )
    if not grants:
        return []

    source_ids = {g.source_id for g in grants}
    sources = (
        await db.scalars(
            select(DataSource)
            .options(selectinload(DataSource.resources).selectinload(DataResource.documents))
            .where(DataSource.id.in_(source_ids))
        )
    ).all()

    target_paths: dict[tuple[str, UUID], str] = {}
    for src in sources:
        target_paths[("source", src.id)] = src.name
        for res in src.resources:
            target_paths[("resource", res.id)] = f"{src.name} / {res.name}"
            for doc in res.documents:
                target_paths[("document", doc.id)] = f"{src.name} / {res.name} / {doc.name}"

    return await _serialize_grants(grants, target_paths, db)


@router.post("/grants", response_model=DataGrantResponse, status_code=status.HTTP_201_CREATED)
async def create_data_grant(
    payload: DataGrantCreateRequest,
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_auth_principal)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> DataGrantResponse:
    source, resource, doc = await _resolve_target_lineage(
        payload.target_type,
        payload.target_id,
        db,
    )
    await _ensure_principal_data_access(
        principal=principal,
        source=source,
        target_type=payload.target_type,
        target_id=payload.target_id,
        request=request,
        db=db,
        required_actions=MANAGE_WRITE_DATA_ACTIONS,
        resource=resource,
        doc=doc,
    )

    action = next((a for a in source.actions if a.id == payload.action_id), None)
    if action is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Specified Action not found under this Source",
        )

    assert payload.subject_id is not None
    is_external_user = False
    if payload.subject_type == "user":
        user: User | None = None
        try:
            subject_uuid = UUID(payload.subject_id)
        except ValueError:
            subject_uuid = None
        if subject_uuid is not None:
            user = await db.scalar(select(User).where(User.id == subject_uuid))
        if user is None:
            user = await db.scalar(select(User).where(User.username == payload.subject_id))
        if user is not None:
            normalized_subject_id = str(user.id)
        else:
            normalized_subject_id = payload.subject_id
            is_external_user = True
    elif payload.subject_type == "group":
        try:
            subject_uuid = UUID(payload.subject_id)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Invalid Group ID format",
            ) from exc
        group = await db.scalar(select(Group).where(Group.id == subject_uuid))
        if group is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Group not found")
        normalized_subject_id = str(group.id)
    elif payload.subject_type == "app":
        try:
            subject_uuid = UUID(payload.subject_id)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Invalid APP ID format",
            ) from exc
        app_obj = await db.scalar(select(App).where(App.id == subject_uuid))
        if app_obj is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="APP not found")
        normalized_subject_id = str(app_obj.id)
    else:
        normalized_subject_id = "*"

    existing = await db.scalar(
        select(DataGrant).where(
            DataGrant.target_type == payload.target_type,
            DataGrant.target_id == payload.target_id,
            DataGrant.action_id == payload.action_id,
            DataGrant.subject_type == payload.subject_type,
            DataGrant.subject_id == normalized_subject_id,
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="This grant rule already exists"
        )

    grant = DataGrant(
        source_id=source.id,
        target_type=payload.target_type,
        target_id=payload.target_id,
        action_id=action.id,
        subject_type=payload.subject_type,
        subject_id=normalized_subject_id,
    )
    db.add(grant)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This grant rule already exists",
        ) from exc

    spicedb = getattr(request.app.state, "spicedb", None)
    slot_id = data_permission_slot_id(payload.target_type, str(payload.target_id), str(action.id))
    subj_type, subj_id, subj_rel = _grant_spicedb_subject(
        payload.subject_type,
        normalized_subject_id,
        is_external_user=is_external_user,
    )
    await touch_relationship(
        spicedb,
        resource_type="data_permission",
        resource_id=slot_id,
        relation="grantee",
        subject_type=subj_type,
        subject_id=subj_id,
        subject_relation=subj_rel,
    )

    refreshed = await db.scalar(
        select(DataGrant).options(selectinload(DataGrant.action)).where(DataGrant.id == grant.id)
    )
    assert refreshed is not None
    target_name = (
        doc.name if doc is not None else (resource.name if resource is not None else source.name)
    )
    serialized = await _serialize_grants(
        [refreshed],
        {(payload.target_type, payload.target_id): target_name},
        db,
    )
    return serialized[0]


@router.delete("/grants/{grant_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_data_grant(
    grant_id: UUID,
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_auth_principal)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    grant = await db.scalar(select(DataGrant).where(DataGrant.id == grant_id))
    if grant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grant rule not found")
    source, resource, doc = await _resolve_target_lineage(
        grant.target_type,  # type: ignore[arg-type]
        grant.target_id,
        db,
    )
    await _ensure_principal_data_access(
        principal=principal,
        source=source,
        target_type=grant.target_type,  # type: ignore[arg-type]
        target_id=grant.target_id,
        request=request,
        db=db,
        required_actions=MANAGE_DELETE_DATA_ACTIONS,
        resource=resource,
        doc=doc,
    )

    slot_id = data_permission_slot_id(grant.target_type, str(grant.target_id), str(grant.action_id))
    is_external_user = False
    if grant.subject_type == "user":
        try:
            subject_uuid = UUID(grant.subject_id)
        except ValueError:
            is_external_user = True
        else:
            existing_user = await db.scalar(select(User).where(User.id == subject_uuid))
            is_external_user = existing_user is None

    subj_type, subj_id, subj_rel = _grant_spicedb_subject(
        grant.subject_type,
        grant.subject_id,
        is_external_user=is_external_user,
    )

    await db.delete(grant)
    await db.commit()

    spicedb = getattr(request.app.state, "spicedb", None)
    await delete_relationship(
        spicedb,
        resource_type="data_permission",
        resource_id=slot_id,
        relation="grantee",
        subject_type=subj_type,
        subject_id=subj_id,
        subject_relation=subj_rel,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
