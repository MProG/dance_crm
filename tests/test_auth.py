import hashlib
from collections.abc import AsyncGenerator
from datetime import timedelta

import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from dance_crm.database import get_session
from dance_crm.models import AuthSession, User
from dance_crm.security import (
    SESSION_COOKIE_NAME,
    CurrentUser,
    create_session,
    hash_token,
)


@pytest_asyncio.fixture
async def user(db_session: AsyncSession) -> User:
    new_user = User(
        username="alice",
        password_hash="hashed",
        full_name="Alice Trainer",
        role="trainer",
    )
    db_session.add(new_user)
    await db_session.commit()
    await db_session.refresh(new_user)
    return new_user


@pytest_asyncio.fixture
async def auth_client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    test_app = FastAPI()

    @test_app.get("/me")
    async def read_me(current_user: CurrentUser) -> dict[str, object]:
        return {"id": current_user.id, "username": current_user.username}

    async def override_get_session() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    test_app.dependency_overrides[get_session] = override_get_session
    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://testserver"
    ) as ac:
        yield ac


def test_hash_token_is_sha256_hex() -> None:
    token = "random-session-token"

    digest = hash_token(token)

    assert digest == hashlib.sha256(token.encode("utf-8")).hexdigest()
    assert len(digest) == 64
    assert hash_token("other-token") != digest


async def test_create_session_stores_only_token_hash(
    db_session: AsyncSession, user: User
) -> None:
    token = await create_session(db_session, user.id)

    auth_session = await db_session.scalar(select(AuthSession))
    assert auth_session is not None
    assert auth_session.token_hash == hash_token(token)
    assert auth_session.token_hash != token
    assert auth_session.user_id == user.id
    assert auth_session.expires_at is not None
    assert "token" not in AuthSession.__table__.c


async def test_valid_session_returns_active_user(
    db_session: AsyncSession, user: User, auth_client: AsyncClient
) -> None:
    token = await create_session(db_session, user.id)
    auth_client.cookies.set(SESSION_COOKIE_NAME, token)

    response = await auth_client.get("/me")

    assert response.status_code == 200
    assert response.json() == {"id": user.id, "username": user.username}


async def test_missing_session_cookie_returns_401(
    auth_client: AsyncClient,
) -> None:
    response = await auth_client.get("/me")

    assert response.status_code == 401


async def test_unknown_session_token_returns_401(
    auth_client: AsyncClient,
) -> None:
    auth_client.cookies.set(SESSION_COOKIE_NAME, "unknown-token")

    response = await auth_client.get("/me")

    assert response.status_code == 401


async def test_expired_session_returns_401(
    db_session: AsyncSession, user: User, auth_client: AsyncClient
) -> None:
    token = await create_session(db_session, user.id, ttl=timedelta(seconds=-10))
    auth_client.cookies.set(SESSION_COOKIE_NAME, token)

    response = await auth_client.get("/me")

    assert response.status_code == 401


async def test_inactive_user_with_valid_session_returns_401(
    db_session: AsyncSession, user: User, auth_client: AsyncClient
) -> None:
    token = await create_session(db_session, user.id)
    user.is_active = False
    await db_session.commit()
    auth_client.cookies.set(SESSION_COOKIE_NAME, token)

    response = await auth_client.get("/me")

    assert response.status_code == 401
