from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, Depends, Path, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from starlette.exceptions import HTTPException

from dance_crm.database import get_session
from dance_crm.models import (
    Client,
    ClientGroup,
    Group,
    GroupScheduleSlot,
    GroupTrainer,
    User,
)
from dance_crm.schemas import (
    GroupClientResponse,
    GroupCreate,
    GroupDetailResponse,
    GroupResponse,
    GroupScheduleSlotCreate,
    GroupScheduleSlotResponse,
    GroupUpdate,
    UserBrief,
)
from dance_crm.security import CurrentUser

router = APIRouter(prefix="/api/v1/groups", tags=["groups"])


@router.post("", response_model=GroupResponse, status_code=status.HTTP_201_CREATED)
async def create_group(
    payload: GroupCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    current_user: CurrentUser,
) -> Group:
    if current_user.role != "manager":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only managers can create groups",
        )

    trainers = await _find_trainers(payload.trainer_ids, session)

    new_group = Group(
        name=payload.name,
        default_duration_minutes=payload.default_duration_minutes,
        trainers=trainers,
        schedule_slots=_build_schedule_slots(payload.schedule_slots),
    )
    session.add(new_group)
    await session.commit()
    await session.refresh(new_group)
    return new_group


@router.get("/{group_id}", response_model=GroupDetailResponse)
async def find_group(
    group_id: Annotated[int, Path(ge=1)],
    session: Annotated[AsyncSession, Depends(get_session)],
    current_user: CurrentUser,
) -> GroupDetailResponse:
    group = await _get_group_or_404(group_id, session, current_user)
    clients = list(
        (
            await session.scalars(
                select(Client)
                .join(ClientGroup, ClientGroup.client_id == Client.id)
                .where(
                    ClientGroup.group_id == group_id,
                    Client.status == "active",
                )
                .order_by(Client.full_name, Client.id)
            )
        ).all()
    )
    return GroupDetailResponse(
        id=group.id,
        name=group.name,
        default_duration_minutes=group.default_duration_minutes,
        created_at=group.created_at,
        updated_at=group.updated_at,
        trainers=[UserBrief.model_validate(user) for user in group.trainers],
        schedule_slots=[
            GroupScheduleSlotResponse.model_validate(slot)
            for slot in group.schedule_slots
        ],
        client_count=len(clients),
        clients=[
            GroupClientResponse(
                id=client.id,
                full_name=client.full_name,
                status=client.status,
                balance_minutes=client.balance_minutes,
            )
            for client in clients
        ],
    )


@router.get("", response_model=list[GroupResponse])
async def group_list(
    session: Annotated[AsyncSession, Depends(get_session)],
    current_user: CurrentUser,
) -> Sequence[Group]:
    stmt = (
        select(Group)
        .order_by(Group.name, Group.id)
        .execution_options(populate_existing=True)
    )
    if current_user.role == "trainer":
        stmt = stmt.where(
            Group.id.in_(
                select(GroupTrainer.group_id).where(
                    GroupTrainer.trainer_id == current_user.id
                )
            )
        )
    groups = await session.execute(stmt)
    return groups.scalars().all()


@router.patch("/{group_id}", response_model=GroupResponse)
async def update_group(
    group_id: Annotated[int, Path(ge=1)],
    payload: GroupUpdate,
    session: Annotated[AsyncSession, Depends(get_session)],
    current_user: CurrentUser,
) -> Group:
    group = await _get_group_or_404(group_id, session)
    data = payload.model_dump(exclude_unset=True)

    if current_user.role != "manager":
        is_assigned = any(user.id == current_user.id for user in group.trainers)
        if not is_assigned:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Group is not assigned to this trainer",
            )
        if set(data) - {"schedule_slots"}:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Trainers can only update schedule_slots",
            )

    if not data:
        raise HTTPException(status_code=400, detail="No fields to update")

    slots_payload = payload.schedule_slots if "schedule_slots" in data else None
    data.pop("schedule_slots", None)

    trainer_ids = data.pop("trainer_ids", None)
    if trainer_ids is not None:
        trainers = await _find_trainers(trainer_ids, session)
        group.trainers = trainers

    for field, value in data.items():
        setattr(group, field, value)

    if slots_payload is not None:
        group.schedule_slots = _build_schedule_slots(slots_payload)

    await session.commit()
    return group


async def _get_group_or_404(
    group_id: int,
    session: AsyncSession,
    current_user: User | None = None,
) -> Group:
    stmt = (
        select(Group)
        .where(Group.id == group_id)
        .options(selectinload(Group.schedule_slots))
        .execution_options(populate_existing=True)
    )
    if current_user is not None and current_user.role == "trainer":
        stmt = stmt.where(Group.trainers.any(User.id == current_user.id))
    group = await session.scalar(stmt)
    if group is None:
        raise HTTPException(status_code=404, detail="Group not found")
    return group


def _build_schedule_slots(
    slots: list[GroupScheduleSlotCreate],
) -> list[GroupScheduleSlot]:
    ordered = sorted(slots, key=lambda slot: (slot.weekday, slot.start_time))
    return [
        GroupScheduleSlot(
            weekday=slot.weekday,
            start_time=slot.start_time,
            duration_minutes=slot.duration_minutes,
        )
        for slot in ordered
    ]


async def _find_trainers(ids: list[int], session: AsyncSession) -> list[User]:
    if len(set(ids)) != len(ids):
        raise HTTPException(status_code=400, detail="Wrong id list")

    request = (
        select(User)
        .where(
            User.id.in_(ids),
            User.role.in_(("manager", "trainer")),
            User.is_active.is_(True),
        )
        .order_by(User.id)
    )
    result = await session.execute(request)
    users = result.scalars().all()

    if len(users) != len(ids):
        raise HTTPException(status_code=400, detail="Wrong id list")

    return list(users)
