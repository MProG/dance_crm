from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException

from dance_crm.database import get_session
from dance_crm.models import User
from dance_crm.schemas import UserBrief
from dance_crm.security import CurrentUser

router = APIRouter(prefix="/api/v1/users", tags=["users"])


@router.get("", response_model=list[UserBrief])
async def active_users(
    session: Annotated[AsyncSession, Depends(get_session)],
    current_user: CurrentUser,
    role: str | None = Query(default=None, pattern="^(manager|trainer)$"),
    active: bool = Query(default=True),
) -> Sequence[User]:
    if current_user.role != "manager":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden for trainers",
        )

    stmt = select(User).where(User.is_active.is_(active)).order_by(User.username)
    if role is not None:
        stmt = stmt.where(User.role == role)

    result = await session.execute(stmt)
    return result.scalars().all()
