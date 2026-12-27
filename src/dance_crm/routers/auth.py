from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from dance_crm.config import get_settings
from dance_crm.database import get_session
from dance_crm.models import AuthSession, User
from dance_crm.schemas import (
    AuthUserResponse,
    LoginRequest,
    LogoutResponse,
    UserBrief,
)
from dance_crm.security import (
    SESSION_COOKIE_NAME,
    CurrentUser,
    create_session,
    hash_password,
    hash_token,
    verify_password,
)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

_DUMMY_PASSWORD_HASH = hash_password("dummy-password-for-timing")
_INVALID_CREDENTIALS_DETAIL = {
    "code": "INVALID_CREDENTIALS",
    "message": "Invalid username or password",
}


@router.post("/login", response_model=AuthUserResponse)
async def login(
    payload: LoginRequest,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> AuthUserResponse:
    user = await session.scalar(select(User).where(User.username == payload.username))
    if user is None:
        # protection from time attack
        verify_password(payload.password, _DUMMY_PASSWORD_HASH)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=_INVALID_CREDENTIALS_DETAIL,
        )

    if not verify_password(payload.password, user.password_hash) or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=_INVALID_CREDENTIALS_DETAIL,
        )

    settings = get_settings()
    token = await create_session(session, user.id)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=settings.session_ttl_days * 24 * 60 * 60,
        path="/",
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
    )
    return AuthUserResponse(user=UserBrief.model_validate(user))


@router.post("/logout", response_model=LogoutResponse)
async def logout(
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
    current_user: CurrentUser,
    session_token: Annotated[str | None, Cookie(alias=SESSION_COOKIE_NAME)] = None,
) -> LogoutResponse:
    if session_token:
        await session.execute(
            delete(AuthSession).where(
                AuthSession.token_hash == hash_token(session_token)
            )
        )
        await session.commit()

    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return LogoutResponse(success=True)


@router.get("/me", response_model=AuthUserResponse)
async def me(current_user: CurrentUser) -> AuthUserResponse:
    return AuthUserResponse(user=UserBrief.model_validate(current_user))
