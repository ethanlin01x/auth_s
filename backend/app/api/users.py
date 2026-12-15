from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import String, cast, delete, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_user, require_admin
from app.core.security import hash_password
from app.db.session import get_db
from app.models.app import App
from app.models.data import DataGrant, DataSource
from app.models.user import User
from app.schemas.auth import GroupSummary, UserCreateRequest, UserResponse, UserUpdateRequest
from app.spicedb.client import delete_subject_relationships

router = APIRouter(prefix="/users", tags=["users"])


def _to_user_response(user: User, include_groups: bool = True) -> UserResponse:
    groups = (
        [GroupSummary(id=group.id, name=group.name) for group in user.groups]
        if include_groups
        else []
    )
    return UserResponse(
        id=user.id,
        username=user.username,
        is_admin=user.is_admin,
        created_at=user.created_at,
        groups=groups,
        sso_linked=user.sso_subject is not None,
        has_password=user.password_hash is not None,
    )


@router.get("", response_model=list[UserResponse])
async def list_users(
    _current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    q: Annotated[str | None, Query(max_length=100)] = None,
) -> list[UserResponse]:
    stmt = select(User).options(selectinload(User.groups))
    if q is not None and q.strip():
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                User.username.ilike(pattern),
                cast(User.id, String).ilike(pattern),
            )
        )
    result = await db.scalars(stmt.order_by(User.created_at.asc()))
    return [_to_user_response(user) for user in result.all()]


@router.post("", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def create_user(
    payload: UserCreateRequest,
    _current_user: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> UserResponse:
    existing = await db.scalar(select(User).where(User.username == payload.username))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Account '{payload.username}' already exists",
        )

    user = User(
        username=payload.username,
        password_hash=hash_password(payload.password) if payload.password else None,
        is_admin=payload.is_admin,
    )
    db.add(user)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Account '{payload.username}' already exists",
        ) from exc

    await db.refresh(user)
    return _to_user_response(user, include_groups=False)


@router.patch("/{user_id}", response_model=UserResponse)
async def update_user(
    user_id: UUID,
    payload: UserUpdateRequest,
    current_user: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> UserResponse:
    if user_id == current_user.id and not payload.is_admin:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot revoke your own Admin privileges",
        )

    user = await db.scalar(
        select(User).options(selectinload(User.groups)).where(User.id == user_id)
    )
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    user.is_admin = payload.is_admin
    await db.commit()
    await db.refresh(user, attribute_names=["groups"])
    return _to_user_response(user)


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(
    user_id: UUID,
    request: Request,
    current_user: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    if user_id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot remove the currently logged-in account",
        )

    user = await db.scalar(select(User).where(User.id == user_id))
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    owned_app = await db.scalar(select(App).where(App.owner_id == user_id).limit(1))
    if owned_app is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"This user is still the Owner of APP '{owned_app.name}'; "
                "remove the related APP first"
            ),
        )

    owned_source = await db.scalar(
        select(DataSource).where(DataSource.owner_id == user_id).limit(1)
    )
    if owned_source is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"This user is still the Owner of data Source '{owned_source.name}'; "
                "remove the related Source first"
            ),
        )

    await db.execute(
        delete(DataGrant).where(
            DataGrant.subject_type == "user",
            DataGrant.subject_id == str(user_id),
        )
    )
    await db.delete(user)
    await db.commit()

    spicedb = getattr(request.app.state, "spicedb", None)
    await delete_subject_relationships(spicedb, subject_type="user", subject_id=str(user_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
