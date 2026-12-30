from typing import Annotated

from fastapi import APIRouter, Depends, Path, status
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from dance_crm.database import get_session
from dance_crm.schemas import ClientResponse, GroupClientCreate
from dance_crm.security import CurrentUser
from dance_crm.services import clients as client_service

router = APIRouter(prefix="/api/v1/groups", tags=["clients"])


@router.post(
    "/{group_id}/clients",
    response_model=ClientResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_group_client(
    group_id: Annotated[int, Path(ge=1)],
    payload: GroupClientCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    current_user: CurrentUser,
) -> ClientResponse:
    client = await client_service.create_group_client(
        session, group_id, current_user.role, current_user.id, payload
    )
    return ClientResponse.model_validate(client)


@router.delete(
    "/{group_id}/clients/{client_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_group_client(
    group_id: Annotated[int, Path(ge=1)],
    client_id: Annotated[int, Path(ge=1)],
    session: Annotated[AsyncSession, Depends(get_session)],
    current_user: CurrentUser,
) -> Response:
    await client_service.delete_group_client_link(
        session, group_id, client_id, current_user.role
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
