from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, Depends, Path, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException

from dance_crm.database import get_session
from dance_crm.models import Group, User
from dance_crm.schemas import GroupCreate, GroupResponse, GroupUpdate

router = APIRouter(prefix="/api/v1/groups", tags=["groups"])


@router.post("", response_model=GroupResponse, status_code=status.HTTP_201_CREATED)
async def create_group(
    payload: GroupCreate, session: Annotated[AsyncSession, Depends(get_session)]
) -> Group:
    trainers = await _find_trainers(payload.trainer_ids, session)

    new_group = Group(
        name=payload.name,
        default_duration_minutes=payload.default_duration_minutes,
        trainers=trainers,
    )
    session.add(new_group)
    await session.commit()
    await session.refresh(new_group)
    return new_group


@router.get("/{group_id}", response_model=GroupResponse)
async def find_group(
    group_id: Annotated[int, Path(ge=1)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Group:
    group = await session.get(Group, group_id)
    if group is None:
        raise HTTPException(status_code=404, detail="Group not found")
    return group


@router.get("", response_model=list[GroupResponse])
async def group_list(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Sequence[Group]:
    groups = await session.execute(select(Group).order_by(Group.name, Group.id))
    return groups.scalars().all()


@router.patch("/{group_id}", response_model=GroupResponse)
async def update_group(
    group_id: Annotated[int, Path(ge=1)],
    payload: GroupUpdate,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Group:
    group = await session.get(Group, group_id)
    if group is None:
        raise HTTPException(status_code=404, detail="Group not found")

    data = payload.model_dump(exclude_unset=True)

    if not data:
        raise HTTPException(status_code=400, detail="No fields to update")

    trainer_ids = data.pop("trainer_ids", None)
    if trainer_ids is not None:
        group.trainers = await _find_trainers(trainer_ids, session)

    for field, value in data.items():
        setattr(group, field, value)

    await session.commit()
    return group


async def _find_trainers(ids: list[int], session: AsyncSession) -> list[User]:
    if len(set(ids)) != len(ids):
        raise HTTPException(status_code=400, detail="Wrong id list")

    request = (
        select(User)
        .where(User.id.in_(ids), User.role == "trainer", User.is_active.is_(True))
        .order_by(User.id)
    )
    result = await session.execute(request)
    users = result.scalars().all()

    if len(users) != len(ids):
        raise HTTPException(status_code=400, detail="Wrong id list")

    return list(users)
