import re
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, status
from sqlalchemy import ColumnElement, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from starlette.exceptions import HTTPException

from dance_crm.database import get_session
from dance_crm.models import Client, ClientGroup, Group, GroupTrainer
from dance_crm.schemas import (
    ClientCreate,
    ClientListResponse,
    ClientResponse,
    ClientUpdate,
    GroupClientCreate,
)
from dance_crm.security import CurrentUser

router = APIRouter(prefix="/api/v1/clients", tags=["clients"])
group_clients_router = APIRouter(prefix="/api/v1/groups", tags=["clients"])


@router.get("", response_model=ClientListResponse)
async def list_clients(
    session: Annotated[AsyncSession, Depends(get_session)],
    current_user: CurrentUser,
    query: str | None = Query(default=None),
    status_filter: Literal["active", "inactive"] | None = Query(
        default=None, alias="status"
    ),
    group_id: int | None = Query(default=None, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> ClientListResponse:
    if current_user.role == "trainer" and group_id is not None:
        assigned = await session.scalar(
            select(GroupTrainer.group_id).where(
                GroupTrainer.group_id == group_id,
                GroupTrainer.trainer_id == current_user.id,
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
    if current_user.role == "trainer":
        filters.append(
            exists().where(
                ClientGroup.client_id == Client.id,
                GroupTrainer.group_id == ClientGroup.group_id,
                GroupTrainer.trainer_id == current_user.id,
            )
        )

    query_tokens = _name_tokens(query) if query else []
    if not query_tokens:
        total = (
            await session.scalar(
                select(func.count()).select_from(Client).where(*filters)
            )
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
    else:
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
        clients = []
        if page_ids:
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

    return ClientListResponse(
        items=[ClientResponse.model_validate(client) for client in clients],
        total=total,
        limit=limit,
        offset=offset,
    )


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


def _name_tokens(text: str) -> list[str]:
    return re.findall(r"\w+", text.casefold())


def _matches_name_prefix(full_name: str, query_tokens: list[str]) -> bool:
    words = _name_tokens(full_name)
    return all(any(word.startswith(token) for word in words) for token in query_tokens)
