from typing import Annotated

from fastapi import APIRouter, Depends, Path, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from starlette.exceptions import HTTPException

from dance_crm.database import get_session
from dance_crm.models import Client, ClientGroup, Group, GroupTrainer
from dance_crm.schemas import (
    ClientCreate,
    ClientResponse,
    ClientUpdate,
    GroupClientCreate,
)
from dance_crm.security import CurrentUser

router = APIRouter(prefix="/api/v1/clients", tags=["clients"])
group_clients_router = APIRouter(prefix="/api/v1/groups", tags=["clients"])


@router.post("", response_model=ClientResponse, status_code=status.HTTP_201_CREATED)
async def create_client(
    payload: ClientCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    current_user: CurrentUser,
) -> Client:
    _require_manager(current_user.role)
    groups = await _find_groups(payload.group_ids, session)
    new_client = Client(
        full_name=payload.full_name,
        phone=payload.phone,
        contact_info=payload.contact_info,
        groups=groups,
    )
    return await _save_and_load(new_client, session)


@group_clients_router.post(
    "/{group_id}/clients",
    response_model=ClientResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_group_client(
    group_id: Annotated[int, Path(ge=1)],
    payload: GroupClientCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    current_user: CurrentUser,
) -> Client:
    group = await session.get(Group, group_id)
    if group is None:
        raise HTTPException(status_code=404, detail="Group not found")

    if current_user.role == "trainer":
        assigned_id = await session.scalar(
            select(GroupTrainer.group_id).where(
                GroupTrainer.group_id == group_id,
                GroupTrainer.trainer_id == current_user.id,
            )
        )
        if assigned_id is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Group is not assigned to this trainer",
            )
    else:
        _require_manager(current_user.role)

    new_client = Client(
        full_name=payload.full_name,
        phone=payload.phone,
        contact_info=payload.contact_info,
        groups=[group],
    )
    return await _save_and_load(new_client, session)


@router.patch("/{client_id}", response_model=ClientResponse)
async def update_client(
    client_id: Annotated[int, Path(ge=1)],
    payload: ClientUpdate,
    session: Annotated[AsyncSession, Depends(get_session)],
    current_user: CurrentUser,
) -> Client:
    client = await _load_client(client_id, session)
    if client is None:
        raise HTTPException(status_code=404, detail="Client not found")

    data = payload.model_dump(exclude_unset=True)
    if current_user.role == "trainer":
        if "group_ids" in data or not await _shares_group_with_trainer(
            client_id, current_user.id, session
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Trainers can only edit client profile in their groups",
            )
    else:
        _require_manager(current_user.role)

    if not data:
        raise HTTPException(status_code=400, detail="No fields to update")

    group_ids = data.pop("group_ids", None)
    if group_ids is not None:
        client.groups = await _find_groups(group_ids, session)

    for field, value in data.items():
        setattr(client, field, value)

    await session.commit()
    loaded = await _load_client(client_id, session)
    assert loaded is not None
    return loaded


def _require_manager(role: str) -> None:
    if role != "manager":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only managers can manage clients",
        )


async def _shares_group_with_trainer(
    client_id: int, trainer_id: int, session: AsyncSession
) -> bool:
    link = await session.scalar(
        select(ClientGroup.group_id)
        .where(
            ClientGroup.client_id == client_id,
            ClientGroup.group_id.in_(
                select(GroupTrainer.group_id).where(
                    GroupTrainer.trainer_id == trainer_id
                )
            ),
        )
        .limit(1)
    )
    return link is not None


async def _find_groups(ids: list[int], session: AsyncSession) -> list[Group]:
    if not ids:
        return []
    if len(set(ids)) != len(ids):
        raise HTTPException(status_code=400, detail="Wrong id list")

    result = await session.execute(
        select(Group).where(Group.id.in_(ids)).order_by(Group.id)
    )
    groups = list(result.scalars().all())
    if len(groups) != len(ids):
        raise HTTPException(status_code=400, detail="Wrong id list")
    return groups


async def _save_and_load(client: Client, session: AsyncSession) -> Client:
    session.add(client)
    await session.flush()
    client_id = client.id
    await session.commit()

    loaded = await _load_client(client_id, session)
    assert loaded is not None
    return loaded


async def _load_client(client_id: int, session: AsyncSession) -> Client | None:
    return await session.scalar(
        select(Client)
        .where(Client.id == client_id)
        .options(selectinload(Client.groups))
        .execution_options(populate_existing=True)
    )
