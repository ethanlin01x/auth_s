from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import ensure_owner_or_admin, get_current_user, require_admin
from app.core.security import generate_app_api_key
from app.db.session import get_db
from app.models.app import App, AppAction, AppActionGroup, AppApiKey
from app.models.data import DataGrant
from app.models.group import Group
from app.models.user import User
from app.schemas.app import (
    AppActionCreateRequest,
    AppActionGroupBindRequest,
    AppActionResponse,
    AppActionUpdateRequest,
    AppApiKeyCreateRequest,
    AppApiKeyCreateResponse,
    AppApiKeyResponse,
    AppCreateRequest,
    AppOptionResponse,
    AppResponse,
    AppUpdateRequest,
)
from app.schemas.auth import GroupSummary
from app.spicedb.client import (
    delete_relationship,
    delete_resource_relationships,
    delete_subject_relationships,
    touch_relationship,
)

router = APIRouter(prefix="/apps", tags=["apps"])


def _to_action_response(action: AppAction, include_groups: bool = True) -> AppActionResponse:
    groups = (
        [GroupSummary(id=group.id, name=group.name) for group in action.groups]
        if include_groups
        else []
    )
    return AppActionResponse(
        id=action.id,
        app_id=action.app_id,
        name=action.name,
        is_public=action.is_public,
        created_at=action.created_at,
        groups=groups,
    )


def _to_app_response(app_obj: App, include_actions: bool = True) -> AppResponse:
    actions = [_to_action_response(action) for action in app_obj.actions] if include_actions else []
    return AppResponse(
        id=app_obj.id,
        name=app_obj.name,
        owner_id=app_obj.owner_id,
        owner_username=app_obj.owner.username,
        created_at=app_obj.created_at,
        actions=actions,
    )


@router.get("/options", response_model=list[AppOptionResponse])
async def list_app_options(
    _current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[AppOptionResponse]:
    """Lightweight APP directory for Data Source Owners assigning APP data grants."""
    result = await db.scalars(select(App).options(selectinload(App.owner)).order_by(App.name.asc()))
    return [
        AppOptionResponse(
            id=app_obj.id,
            name=app_obj.name,
            owner_id=app_obj.owner_id,
            owner_username=app_obj.owner.username,
        )
        for app_obj in result.all()
    ]


@router.get("", response_model=list[AppResponse])
async def list_apps(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[AppResponse]:
    stmt = (
        select(App)
        .options(
            selectinload(App.owner),
            selectinload(App.actions).selectinload(AppAction.groups),
        )
        .order_by(App.created_at.asc())
    )
    if not current_user.is_admin:
        stmt = stmt.where(App.owner_id == current_user.id)
    result = await db.scalars(stmt)
    return [_to_app_response(app_obj) for app_obj in result.all()]


@router.post("", response_model=AppResponse, status_code=status.HTTP_201_CREATED)
async def create_app(
    payload: AppCreateRequest,
    request: Request,
    current_user: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> AppResponse:
    target_owner_id = payload.owner_id or current_user.id
    owner = await db.scalar(select(User).where(User.id == target_owner_id))
    if owner is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Specified Owner user not found",
        )

    existing = await db.scalar(select(App).where(App.name == payload.name))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"APP '{payload.name}' already exists",
        )

    app_obj = App(name=payload.name, owner_id=owner.id)
    db.add(app_obj)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"APP '{payload.name}' already exists",
        ) from exc

    await db.refresh(app_obj, attribute_names=["owner"])

    spicedb = getattr(request.app.state, "spicedb", None)
    await touch_relationship(
        spicedb,
        resource_type="app",
        resource_id=str(app_obj.id),
        relation="owner",
        subject_type="user",
        subject_id=str(owner.id),
    )

    return _to_app_response(app_obj, include_actions=False)


@router.patch("/{app_id}", response_model=AppResponse)
async def update_app(
    app_id: UUID,
    payload: AppUpdateRequest,
    request: Request,
    _current_user: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> AppResponse:
    app_obj = await db.scalar(
        select(App)
        .options(
            selectinload(App.owner),
            selectinload(App.actions).selectinload(AppAction.groups),
        )
        .where(App.id == app_id)
    )
    if app_obj is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="APP not found",
        )

    new_owner = await db.scalar(select(User).where(User.id == payload.owner_id))
    if new_owner is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Specified Owner user not found",
        )

    previous_owner_id = app_obj.owner_id
    if previous_owner_id != new_owner.id:
        app_obj.owner_id = new_owner.id
        app_obj.owner = new_owner
        await db.commit()

        spicedb = getattr(request.app.state, "spicedb", None)
        await delete_relationship(
            spicedb,
            resource_type="app",
            resource_id=str(app_id),
            relation="owner",
            subject_type="user",
            subject_id=str(previous_owner_id),
        )
        await touch_relationship(
            spicedb,
            resource_type="app",
            resource_id=str(app_id),
            relation="owner",
            subject_type="user",
            subject_id=str(new_owner.id),
        )

    refreshed = await db.scalar(
        select(App)
        .options(
            selectinload(App.owner),
            selectinload(App.actions).selectinload(AppAction.groups),
        )
        .where(App.id == app_id)
        .execution_options(populate_existing=True)
    )
    assert refreshed is not None
    return _to_app_response(refreshed)


@router.delete("/{app_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_app(
    app_id: UUID,
    request: Request,
    _current_user: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    app_obj = await db.scalar(
        select(App).options(selectinload(App.actions)).where(App.id == app_id)
    )
    if app_obj is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="APP not found",
        )

    action_ids = [str(action.id) for action in app_obj.actions]

    await db.execute(
        delete(DataGrant).where(
            DataGrant.subject_type == "app",
            DataGrant.subject_id == str(app_id),
        )
    )
    await db.delete(app_obj)
    await db.commit()

    spicedb = getattr(request.app.state, "spicedb", None)
    for action_id in action_ids:
        await delete_resource_relationships(
            spicedb,
            resource_type="app_action",
            resource_id=action_id,
        )
    await delete_resource_relationships(spicedb, resource_type="app", resource_id=str(app_id))
    await delete_subject_relationships(spicedb, subject_type="app", subject_id=str(app_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{app_id}/actions", response_model=list[AppActionResponse])
async def list_app_actions(
    app_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[AppActionResponse]:
    app_obj = await db.scalar(select(App).where(App.id == app_id))
    if app_obj is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="APP not found")
    ensure_owner_or_admin(current_user, app_obj.owner_id, " APP")

    result = await db.scalars(
        select(AppAction)
        .options(selectinload(AppAction.groups))
        .where(AppAction.app_id == app_id)
        .order_by(AppAction.name.asc())
    )
    return [_to_action_response(action) for action in result.all()]


@router.post(
    "/{app_id}/actions",
    response_model=AppActionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_app_action(
    app_id: UUID,
    payload: AppActionCreateRequest,
    request: Request,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> AppActionResponse:
    app_obj = await db.scalar(select(App).where(App.id == app_id))
    if app_obj is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="APP not found")
    ensure_owner_or_admin(current_user, app_obj.owner_id, " APP")

    existing = await db.scalar(
        select(AppAction).where(AppAction.app_id == app_id, AppAction.name == payload.name)
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"APP '{app_obj.name}' already has Action '{payload.name}'",
        )

    action = AppAction(app_id=app_id, name=payload.name, is_public=payload.is_public)
    db.add(action)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"APP '{app_obj.name}' already has Action '{payload.name}'",
        ) from exc

    await db.refresh(action)

    spicedb = getattr(request.app.state, "spicedb", None)
    await touch_relationship(
        spicedb,
        resource_type="app_action",
        resource_id=str(action.id),
        relation="app",
        subject_type="app",
        subject_id=str(app_id),
    )
    if action.is_public:
        await touch_relationship(
            spicedb,
            resource_type="app_action",
            resource_id=str(action.id),
            relation="grantee",
            subject_type="user",
            subject_id="*",
        )

    return _to_action_response(action, include_groups=False)


@router.patch("/{app_id}/actions/{action_id}", response_model=AppActionResponse)
async def update_app_action(
    app_id: UUID,
    action_id: UUID,
    payload: AppActionUpdateRequest,
    request: Request,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> AppActionResponse:
    app_obj = await db.scalar(select(App).where(App.id == app_id))
    if app_obj is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="APP not found")
    ensure_owner_or_admin(current_user, app_obj.owner_id, " APP")

    action = await db.scalar(
        select(AppAction)
        .options(selectinload(AppAction.groups))
        .where(AppAction.id == action_id, AppAction.app_id == app_id)
    )
    if action is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Action not found")

    action.is_public = payload.is_public
    await db.commit()

    spicedb = getattr(request.app.state, "spicedb", None)
    if payload.is_public:
        await touch_relationship(
            spicedb,
            resource_type="app_action",
            resource_id=str(action_id),
            relation="grantee",
            subject_type="user",
            subject_id="*",
        )
    else:
        await delete_relationship(
            spicedb,
            resource_type="app_action",
            resource_id=str(action_id),
            relation="grantee",
            subject_type="user",
            subject_id="*",
        )

    refreshed = await db.scalar(
        select(AppAction).options(selectinload(AppAction.groups)).where(AppAction.id == action_id)
    )
    assert refreshed is not None
    return _to_action_response(refreshed)


@router.delete("/{app_id}/actions/{action_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_app_action(
    app_id: UUID,
    action_id: UUID,
    request: Request,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    app_obj = await db.scalar(select(App).where(App.id == app_id))
    if app_obj is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="APP not found")
    ensure_owner_or_admin(current_user, app_obj.owner_id, " APP")

    action = await db.scalar(
        select(AppAction).where(AppAction.id == action_id, AppAction.app_id == app_id)
    )
    if action is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Action not found")

    await db.delete(action)
    await db.commit()

    spicedb = getattr(request.app.state, "spicedb", None)
    await delete_resource_relationships(
        spicedb,
        resource_type="app_action",
        resource_id=str(action_id),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{app_id}/actions/{action_id}/groups",
    response_model=AppActionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def bind_group_to_action(
    app_id: UUID,
    action_id: UUID,
    payload: AppActionGroupBindRequest,
    request: Request,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> AppActionResponse:
    app_obj = await db.scalar(select(App).where(App.id == app_id))
    if app_obj is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="APP not found")
    ensure_owner_or_admin(current_user, app_obj.owner_id, " APP")

    action = await db.scalar(
        select(AppAction).where(AppAction.id == action_id, AppAction.app_id == app_id)
    )
    if action is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Action not found")

    group = await db.scalar(select(Group).where(Group.id == payload.group_id))
    if group is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Group not found")

    existing = await db.scalar(
        select(AppActionGroup).where(
            AppActionGroup.action_id == action_id,
            AppActionGroup.group_id == payload.group_id,
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Group '{group.name}' is already bound to Action '{action.name}'",
        )

    db.add(AppActionGroup(action_id=action_id, group_id=payload.group_id))
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Group '{group.name}' is already bound to Action '{action.name}'",
        ) from exc

    spicedb = getattr(request.app.state, "spicedb", None)
    await touch_relationship(
        spicedb,
        resource_type="app_action",
        resource_id=str(action_id),
        relation="grantee",
        subject_type="group",
        subject_id=str(payload.group_id),
        subject_relation="member",
    )

    refreshed = await db.scalar(
        select(AppAction).options(selectinload(AppAction.groups)).where(AppAction.id == action_id)
    )
    assert refreshed is not None
    return _to_action_response(refreshed)


@router.delete(
    "/{app_id}/actions/{action_id}/groups/{group_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def unbind_group_from_action(
    app_id: UUID,
    action_id: UUID,
    group_id: UUID,
    request: Request,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    app_obj = await db.scalar(select(App).where(App.id == app_id))
    if app_obj is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="APP not found")
    ensure_owner_or_admin(current_user, app_obj.owner_id, " APP")

    action = await db.scalar(
        select(AppAction).where(AppAction.id == action_id, AppAction.app_id == app_id)
    )
    if action is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Action not found")

    binding = await db.scalar(
        select(AppActionGroup).where(
            AppActionGroup.action_id == action_id,
            AppActionGroup.group_id == group_id,
        )
    )
    if binding is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="This Group is not bound to this Action",
        )

    await db.delete(binding)
    await db.commit()

    spicedb = getattr(request.app.state, "spicedb", None)
    await delete_relationship(
        spicedb,
        resource_type="app_action",
        resource_id=str(action_id),
        relation="grantee",
        subject_type="group",
        subject_id=str(group_id),
        subject_relation="member",
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _to_api_key_response(key: AppApiKey) -> AppApiKeyResponse:
    return AppApiKeyResponse(
        id=key.id,
        app_id=key.app_id,
        name=key.name,
        key_prefix=key.key_prefix,
        is_active=key.is_active,
        expires_at=key.expires_at,
        last_used_at=key.last_used_at,
        created_at=key.created_at,
    )


@router.get("/{app_id}/api-keys", response_model=list[AppApiKeyResponse])
async def list_app_api_keys(
    app_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[AppApiKeyResponse]:
    app_obj = await db.scalar(select(App).where(App.id == app_id))
    if app_obj is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="APP not found")
    ensure_owner_or_admin(current_user, app_obj.owner_id, " APP")

    keys = (
        await db.scalars(
            select(AppApiKey)
            .where(AppApiKey.app_id == app_id)
            .order_by(AppApiKey.created_at.desc())
        )
    ).all()
    return [_to_api_key_response(k) for k in keys]


@router.post(
    "/{app_id}/api-keys",
    response_model=AppApiKeyCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_app_api_key(
    app_id: UUID,
    payload: AppApiKeyCreateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> AppApiKeyCreateResponse:
    app_obj = await db.scalar(select(App).where(App.id == app_id))
    if app_obj is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="APP not found")
    ensure_owner_or_admin(current_user, app_obj.owner_id, " APP")

    raw_key, key_prefix, key_hash = generate_app_api_key()
    expires_at = (
        datetime.now(UTC) + timedelta(days=payload.expires_in_days)
        if payload.expires_in_days is not None
        else None
    )

    api_key_row = AppApiKey(
        app_id=app_id,
        name=payload.name,
        key_prefix=key_prefix,
        key_hash=key_hash,
        is_active=True,
        expires_at=expires_at,
        created_by_user_id=current_user.id,
    )
    db.add(api_key_row)
    await db.commit()
    await db.refresh(api_key_row)

    return AppApiKeyCreateResponse(
        id=api_key_row.id,
        app_id=api_key_row.app_id,
        name=api_key_row.name,
        key_prefix=api_key_row.key_prefix,
        is_active=api_key_row.is_active,
        expires_at=api_key_row.expires_at,
        last_used_at=api_key_row.last_used_at,
        created_at=api_key_row.created_at,
        api_key=raw_key,
    )


@router.delete("/{app_id}/api-keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_app_api_key(
    app_id: UUID,
    key_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    app_obj = await db.scalar(select(App).where(App.id == app_id))
    if app_obj is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="APP not found")
    ensure_owner_or_admin(current_user, app_obj.owner_id, " APP")

    key_row = await db.scalar(
        select(AppApiKey).where(AppApiKey.id == key_id, AppApiKey.app_id == app_id)
    )
    if key_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="API Key not found")

    await db.delete(key_row)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
