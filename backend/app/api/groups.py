from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_user, require_admin
from app.db.session import get_db
from app.models.data import DataGrant
from app.models.group import Group, GroupExternalMember, GroupMember
from app.models.user import User
from app.schemas.group import (
    GroupCreateRequest,
    GroupMemberAddRequest,
    GroupMemberResponse,
    GroupResponse,
)
from app.spicedb.client import (
    delete_relationship,
    delete_resource_relationships,
    delete_subject_relationships,
    to_external_spicedb_subject_id,
    touch_relationship,
)

router = APIRouter(prefix="/groups", tags=["groups"])


def _to_group_response(group: Group) -> GroupResponse:
    members = [
        GroupMemberResponse(id=str(member.id), username=member.username, is_external=False)
        for member in group.members
    ]
    external_members = [
        GroupMemberResponse(
            id=ext.user_identifier,
            username=ext.user_identifier,
            is_external=True,
        )
        for ext in group.external_members
    ]
    return GroupResponse(
        id=group.id,
        name=group.name,
        created_at=group.created_at,
        members=members + external_members,
    )


@router.get("", response_model=list[GroupResponse])
async def list_groups(
    _current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[GroupResponse]:
    result = await db.scalars(
        select(Group)
        .options(
            selectinload(Group.members),
            selectinload(Group.external_members),
        )
        .order_by(Group.name.asc())
    )
    return [_to_group_response(group) for group in result.all()]


@router.post("", response_model=GroupResponse, status_code=status.HTTP_201_CREATED)
async def create_group(
    payload: GroupCreateRequest,
    _current_user: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> GroupResponse:
    existing = await db.scalar(select(Group).where(Group.name == payload.name))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Group '{payload.name}' already exists",
        )

    group = Group(name=payload.name)
    db.add(group)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Group '{payload.name}' already exists",
        ) from exc

    await db.refresh(group)
    return GroupResponse(
        id=group.id,
        name=group.name,
        created_at=group.created_at,
        members=[],
    )


@router.delete("/{group_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_group(
    group_id: UUID,
    request: Request,
    _current_user: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    group = await db.scalar(select(Group).where(Group.id == group_id))
    if group is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Group not found",
        )

    await db.execute(
        delete(DataGrant).where(
            DataGrant.subject_type == "group",
            DataGrant.subject_id == str(group_id),
        )
    )
    await db.delete(group)
    await db.commit()

    spicedb = getattr(request.app.state, "spicedb", None)
    await delete_resource_relationships(spicedb, resource_type="group", resource_id=str(group_id))
    await delete_subject_relationships(
        spicedb,
        subject_type="group",
        subject_id=str(group_id),
        subject_relation="member",
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{group_id}/members",
    response_model=GroupResponse,
    status_code=status.HTTP_201_CREATED,
)
async def add_group_member(
    group_id: UUID,
    payload: GroupMemberAddRequest,
    request: Request,
    _current_user: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> GroupResponse:
    group = await db.scalar(select(Group).where(Group.id == group_id))
    if group is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Group not found",
        )

    user: User | None = None
    external_identifier: str | None = None

    if payload.user_id is not None:
        user = await db.scalar(select(User).where(User.id == payload.user_id))
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found",
            )
    else:
        assert payload.user is not None
        try:
            parsed_uuid = UUID(payload.user)
        except ValueError:
            parsed_uuid = None

        if parsed_uuid is not None:
            user = await db.scalar(select(User).where(User.id == parsed_uuid))
        if user is None:
            user = await db.scalar(select(User).where(User.username == payload.user))
        if user is None:
            external_identifier = payload.user

    spicedb = getattr(request.app.state, "spicedb", None)

    if user is not None:
        existing = await db.scalar(
            select(GroupMember).where(
                GroupMember.group_id == group_id,
                GroupMember.user_id == user.id,
            )
        )
        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"User '{user.username}' is already in Group '{group.name}'",
            )

        db.add(GroupMember(group_id=group_id, user_id=user.id))
        try:
            await db.commit()
        except IntegrityError as exc:
            await db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"User '{user.username}' is already in Group '{group.name}'",
            ) from exc

        await touch_relationship(
            spicedb,
            resource_type="group",
            resource_id=str(group_id),
            relation="member",
            subject_type="user",
            subject_id=str(user.id),
        )
    else:
        assert external_identifier is not None
        existing_ext = await db.scalar(
            select(GroupExternalMember).where(
                GroupExternalMember.group_id == group_id,
                GroupExternalMember.user_identifier == external_identifier,
            )
        )
        if existing_ext is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"External user '{external_identifier}' is already in Group '{group.name}'",
            )

        db.add(GroupExternalMember(group_id=group_id, user_identifier=external_identifier))
        try:
            await db.commit()
        except IntegrityError as exc:
            await db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"External user '{external_identifier}' is already in Group '{group.name}'",
            ) from exc

        await touch_relationship(
            spicedb,
            resource_type="group",
            resource_id=str(group_id),
            relation="member",
            subject_type="user",
            subject_id=to_external_spicedb_subject_id(external_identifier),
        )

    refreshed = await db.scalar(
        select(Group)
        .options(
            selectinload(Group.members),
            selectinload(Group.external_members),
        )
        .where(Group.id == group_id)
        .execution_options(populate_existing=True)
    )
    assert refreshed is not None
    return _to_group_response(refreshed)


@router.delete("/{group_id}/members", status_code=status.HTTP_204_NO_CONTENT)
async def remove_group_member_by_identifier(
    group_id: UUID,
    user: Annotated[str, Query(min_length=1, max_length=128)],
    request: Request,
    _current_user: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    cleaned = user.strip()
    spicedb = getattr(request.app.state, "spicedb", None)

    ext_membership = await db.scalar(
        select(GroupExternalMember).where(
            GroupExternalMember.group_id == group_id,
            GroupExternalMember.user_identifier == cleaned,
        )
    )
    if ext_membership is not None:
        await db.delete(ext_membership)
        await db.commit()
        await delete_relationship(
            spicedb,
            resource_type="group",
            resource_id=str(group_id),
            relation="member",
            subject_type="user",
            subject_id=to_external_spicedb_subject_id(cleaned),
        )
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    try:
        parsed_uuid = UUID(cleaned)
    except ValueError:
        parsed_uuid = None

    if parsed_uuid is not None:
        membership = await db.scalar(
            select(GroupMember).where(
                GroupMember.group_id == group_id,
                GroupMember.user_id == parsed_uuid,
            )
        )
        if membership is not None:
            await db.delete(membership)
            await db.commit()
            await delete_relationship(
                spicedb,
                resource_type="group",
                resource_id=str(group_id),
                relation="member",
                subject_type="user",
                subject_id=str(parsed_uuid),
            )
            return Response(status_code=status.HTTP_204_NO_CONTENT)

    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="This user does not belong to this Group",
    )


@router.delete("/{group_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_group_member(
    group_id: UUID,
    user_id: UUID,
    request: Request,
    _current_user: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    membership = await db.scalar(
        select(GroupMember).where(
            GroupMember.group_id == group_id,
            GroupMember.user_id == user_id,
        )
    )
    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="This user does not belong to this Group",
        )

    await db.delete(membership)
    await db.commit()

    spicedb = getattr(request.app.state, "spicedb", None)
    await delete_relationship(
        spicedb,
        resource_type="group",
        resource_id=str(group_id),
        relation="member",
        subject_type="user",
        subject_id=str(user_id),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
