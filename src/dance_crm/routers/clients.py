from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from dance_crm.database import get_session
from dance_crm.schemas import (
    ClientCreate,
    ClientDetailResponse,
    ClientListResponse,
    ClientResponse,
    ClientUpdate,
)
from dance_crm.security import CurrentUser
from dance_crm.services import clients as client_service

router = APIRouter(prefix="/api/v1/clients", tags=["clients"])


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
    items, total = await client_service.query_clients(
        session,
        role=current_user.role,
        user_id=current_user.id,
        query=query,
        status_filter=status_filter,
        group_id=group_id,
        limit=limit,
        offset=offset,
    )
    return ClientListResponse(
        items=[ClientResponse.model_validate(client) for client in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=ClientResponse, status_code=status.HTTP_201_CREATED)
async def create_client(
    payload: ClientCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    current_user: CurrentUser,
) -> ClientResponse:
    client_service.require_manager(current_user.role)
    client = await client_service.create_client(session, payload)
    return ClientResponse.model_validate(client)


@router.get("/{client_id}", response_model=ClientDetailResponse)
async def get_client(
    client_id: Annotated[int, Path(ge=1)],
    session: Annotated[AsyncSession, Depends(get_session)],
    current_user: CurrentUser,
) -> ClientDetailResponse:
    client = await client_service.get_client_for_user(
        session, client_id, current_user.role, current_user.id
    )
    return ClientDetailResponse.model_validate(client)


@router.patch("/{client_id}", response_model=ClientResponse)
async def update_client(
    client_id: Annotated[int, Path(ge=1)],
    payload: ClientUpdate,
    session: Annotated[AsyncSession, Depends(get_session)],
    current_user: CurrentUser,
) -> ClientResponse:
    client = await client_service.update_client(
        session, client_id, current_user.role, current_user.id, payload
    )
    return ClientResponse.model_validate(client)
