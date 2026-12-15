from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.app import App
from app.models.user import User
from app.schemas.app import AppCreateRequest, AppResponse
from app.spicedb.client import delete_resource_relationships, touch_relationship

router = APIRouter(prefix="/apps", tags=["apps"])


def _to_response(app_obj: App) -> AppResponse:
    return AppResponse(
        id=app_obj.id,
        name=app_obj.name,
        owner_id=app_obj.owner_id,
        owner_username=app_obj.owner.username,
        created_at=app_obj.created_at,
    )


@router.get("", response_model=list[AppResponse])
async def list_apps(
    _current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[AppResponse]:
    result = await db.scalars(
        select(App).options(selectinload(App.owner)).order_by(App.created_at.asc())
    )
    return [_to_response(app_obj) for app_obj in result.all()]


@router.post("", response_model=AppResponse, status_code=status.HTTP_201_CREATED)
async def create_app(
    payload: AppCreateRequest,
    request: Request,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> AppResponse:
    target_owner_id = payload.owner_id or current_user.id
    owner = await db.scalar(select(User).where(User.id == target_owner_id))
    if owner is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="找不到指定的 Owner 使用者",
        )

    existing = await db.scalar(select(App).where(App.name == payload.name))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"APP「{payload.name}」已存在",
        )

    app_obj = App(name=payload.name, owner_id=owner.id)
    db.add(app_obj)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"APP「{payload.name}」已存在",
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

    return _to_response(app_obj)


@router.delete("/{app_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_app(
    app_id: UUID,
    request: Request,
    _current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    app_obj = await db.scalar(select(App).where(App.id == app_id))
    if app_obj is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="找不到該 APP",
        )

    await db.delete(app_obj)
    await db.commit()

    spicedb = getattr(request.app.state, "spicedb", None)
    await delete_resource_relationships(spicedb, resource_type="app", resource_id=str(app_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
