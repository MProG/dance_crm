import re
from typing import Literal

from fastapi import status
from sqlalchemy import ColumnElement, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from starlette.exceptions import HTTPException

from dance_crm.models import Client, ClientGroup, Group, GroupTrainer
from dance_crm.schemas import ClientCreate, ClientUpdate, GroupClientCreate


def require_manager(role: str) -> None:
    if role != "manager":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only managers can manage clients",
        )


async def query_clients(
    session: AsyncSession,
    role: str,
    user_id: int,
    query: str | None,
    status_filter: Literal["active", "inactive"] | None,
    group_id: int | None,
    limit: int,
    offset: int,
) -> tuple[list[Client], int]:
    if role == "trainer" and group_id is not None:
        assigned = await session.scalar(
            select(GroupTrainer.group_id).where(
                GroupTrainer.group_id == group_id,
                GroupTrainer.trainer_id == user_id,
            )
        )
        if assigned is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Group is not assigned to this trainer",
            )

    filters: list[ColumnElement[bool]] = []
    if status_filter is not None:
        filters.append(Client.status == status_filter)
    if group_id is not None:
        filters.append(Client.groups.any(Group.id == group_id))
    if role == "trainer":
        filters.append(
            exists().where(
                ClientGroup.client_id == Client.id,
                GroupTrainer.group_id == ClientGroup.group_id,
                GroupTrainer.trainer_id == user_id,
            )
        )

    query_tokens = _name_tokens(query) if query else []
    if query_tokens:
        rows = (
            await session.execute(select(Client.id, Client.full_name).where(*filters))
        ).all()
        matched = sorted(
            (
                (client_id, full_name)
                for client_id, full_name in rows
                if _matches_name_prefix(full_name, query_tokens)
            ),
            key=lambda item: (item[1], item[0]),
        )
        total = len(matched)
        page_ids = [item[0] for item in matched[offset : offset + limit]]
        if not page_ids:
            return [], total
        clients = list(
            (
                await session.scalars(
                    select(Client)
                    .where(Client.id.in_(page_ids))
                    .options(selectinload(Client.groups))
                    .execution_options(populate_existing=True)
                    .order_by(Client.full_name, Client.id)
                )
            ).all()
        )
        return clients, total

    total = (
        await session.scalar(select(func.count()).select_from(Client).where(*filters))
    ) or 0
    clients = list(
        (
            await session.scalars(
                select(Client)
                .where(*filters)
                .options(selectinload(Client.groups))
                .execution_options(populate_existing=True)
                .order_by(Client.full_name, Client.id)
                .limit(limit)
                .offset(offset)
            )
        ).all()
    )
    return clients, total


async def create_client(session: AsyncSession, payload: ClientCreate) -> Client:
    groups = await find_groups(payload.group_ids, session)
    new_client = Client(
        full_name=payload.full_name,
        phone=payload.phone,
        contact_info=payload.contact_info,
        groups=groups,
    )
    return await save_and_load_client(new_client, session)


async def create_group_client(
    session: AsyncSession,
    group_id: int,
    role: str,
    user_id: int,
    payload: GroupClientCreate,
) -> Client:
    group = await session.get(Group, group_id)
    if group is None:
        raise HTTPException(status_code=404, detail="Group not found")

    if role == "trainer":
        assigned_id = await session.scalar(
            select(GroupTrainer.group_id).where(
                GroupTrainer.group_id == group_id,
                GroupTrainer.trainer_id == user_id,
            )
        )
        if assigned_id is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Group is not assigned to this trainer",
            )
    else:
        require_manager(role)

    new_client = Client(
        full_name=payload.full_name,
        phone=payload.phone,
        contact_info=payload.contact_info,
        groups=[group],
    )
    return await save_and_load_client(new_client, session)


async def get_client_for_user(
    session: AsyncSession, client_id: int, role: str, user_id: int
) -> Client:
    client = await load_client(client_id, session)
    if client is None:
        raise HTTPException(status_code=404, detail="Client not found")
    if role == "trainer" and not await shares_group_with_trainer(
        client_id, user_id, session
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Client is not in any of this trainer's groups",
        )
    return client


async def update_client(
    session: AsyncSession,
    client_id: int,
    role: str,
    user_id: int,
    payload: ClientUpdate,
) -> Client:
    client = await load_client(client_id, session)
    if client is None:
        raise HTTPException(status_code=404, detail="Client not found")

    data = payload.model_dump(exclude_unset=True)
    if role == "trainer":
        if "group_ids" in data or not await shares_group_with_trainer(
            client_id, user_id, session
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Trainers can only edit client profile in their groups",
            )
    else:
        require_manager(role)

    if not data:
        raise HTTPException(status_code=400, detail="No fields to update")

    group_ids = data.pop("group_ids", None)
    if group_ids is not None:
        client.groups = await find_groups(group_ids, session)

    for field, value in data.items():
        setattr(client, field, value)

    await session.commit()
    loaded = await load_client(client_id, session)
    assert loaded is not None
    return loaded


async def delete_group_client_link(
    session: AsyncSession, group_id: int, client_id: int, role: str
) -> None:
    require_manager(role)
    if await session.get(Group, group_id) is None:
        raise HTTPException(status_code=404, detail="Group not found")
    if await session.get(Client, client_id) is None:
        raise HTTPException(status_code=404, detail="Client not found")

    link = await session.scalar(
        select(ClientGroup).where(
            ClientGroup.group_id == group_id,
            ClientGroup.client_id == client_id,
        )
    )
    if link is None:
        raise HTTPException(
            status_code=404, detail="Client is not linked to this group"
        )
    await session.delete(link)
    await session.commit()


async def shares_group_with_trainer(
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


async def find_groups(ids: list[int], session: AsyncSession) -> list[Group]:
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


async def save_and_load_client(client: Client, session: AsyncSession) -> Client:
    session.add(client)
    await session.flush()
    client_id = client.id
    await session.commit()

    loaded = await load_client(client_id, session)
    assert loaded is not None
    return loaded


async def load_client(client_id: int, session: AsyncSession) -> Client | None:
    return await session.scalar(
        select(Client)
        .where(Client.id == client_id)
        .options(selectinload(Client.groups))
        .execution_options(populate_existing=True)
    )


def _name_tokens(text: str) -> list[str]:
    return re.findall(r"\w+", text.casefold())


def _matches_name_prefix(full_name: str, query_tokens: list[str]) -> bool:
    words = _name_tokens(full_name)
    return all(any(word.startswith(token) for word in words) for token in query_tokens)
