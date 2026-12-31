from typing import Annotated

from fastapi import APIRouter, Depends, Path, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException

from dance_crm.config import get_settings
from dance_crm.database import get_session
from dance_crm.models import Tariff
from dance_crm.schemas import (
    TariffCreate,
    TariffListResponse,
    TariffResponse,
    TariffUpdate,
)
from dance_crm.security import CurrentUser

SessionDep = Annotated[AsyncSession, Depends(get_session)]
TariffIdPath = Annotated[int, Path(ge=1)]


async def require_manager_user(current_user: CurrentUser) -> None:
    if current_user.role != "manager":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only managers can manage tariffs",
        )


router = APIRouter(
    prefix="/api/v1/tariffs",
    tags=["tariffs"],
    dependencies=[Depends(require_manager_user)],
)


def _to_response(tariff: Tariff) -> TariffResponse:
    return TariffResponse(
        id=tariff.id,
        name=tariff.name,
        minutes=tariff.minutes,
        price_minor=tariff.price_minor,
        currency=get_settings().currency,
        validity_days=tariff.validity_days,
        description=tariff.description,
    )


async def _get_tariff_or_404(tariff_id: int, session: AsyncSession) -> Tariff:
    tariff = await session.scalar(
        select(Tariff)
        .where(Tariff.id == tariff_id)
        .execution_options(populate_existing=True)
    )
    if tariff is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Tariff not found"
        )
    return tariff


@router.post("", response_model=TariffResponse, status_code=status.HTTP_201_CREATED)
async def create_tariff(payload: TariffCreate, session: SessionDep) -> TariffResponse:
    tariff = Tariff(
        name=payload.name,
        minutes=payload.minutes,
        price_minor=payload.price_minor,
        validity_days=payload.validity_days,
        description=payload.description,
    )
    session.add(tariff)
    await session.commit()
    await session.refresh(tariff)
    return _to_response(tariff)


@router.get("", response_model=TariffListResponse)
async def list_tariffs(session: SessionDep) -> TariffListResponse:
    tariffs = list(
        (await session.scalars(select(Tariff).order_by(Tariff.name, Tariff.id))).all()
    )
    return TariffListResponse(items=[_to_response(t) for t in tariffs])


@router.get("/{tariff_id}", response_model=TariffResponse)
async def get_tariff(tariff_id: TariffIdPath, session: SessionDep) -> TariffResponse:
    return _to_response(await _get_tariff_or_404(tariff_id, session))


@router.patch("/{tariff_id}", response_model=TariffResponse)
async def update_tariff(
    tariff_id: TariffIdPath, payload: TariffUpdate, session: SessionDep
) -> TariffResponse:
    tariff = await _get_tariff_or_404(tariff_id, session)
    data = payload.model_dump(exclude_unset=True)
    if not data:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No fields to update",
        )
    for field, value in data.items():
        setattr(tariff, field, value)
    await session.commit()
    await session.refresh(tariff)
    return _to_response(tariff)
