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
    hash_password,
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


@pytest_asyncio.fixture
async def active_user(db_session: AsyncSession) -> User:
    new_user = User(
        username="manager1",
        password_hash=hash_password("correct-password"),
        full_name="Main Manager",
        role="manager",
        is_active=True,
    )
    db_session.add(new_user)
    await db_session.commit()
    await db_session.refresh(new_user)
    return new_user


async def test_login_sets_cookie_and_returns_user(
    db_session: AsyncSession, active_user: User, client: AsyncClient
) -> None:
    response = await client.post(
        "/api/v1/auth/login",
        json={"username": "manager1", "password": "correct-password"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body == {
        "user": {
            "id": active_user.id,
            "username": "manager1",
            "full_name": "Main Manager",
            "role": "manager",
        }
    }
    set_cookie = response.headers["set-cookie"]
    assert "HttpOnly" in set_cookie
    assert "samesite=lax" in set_cookie.lower()
    assert "path=/" in set_cookie.lower()

    token = client.cookies.get(SESSION_COOKIE_NAME)
    assert token is not None
    auth_session = await db_session.scalar(select(AuthSession))
    assert auth_session is not None
    assert auth_session.token_hash == hash_token(token)
    assert auth_session.token_hash != token


async def test_login_wrong_password_and_unknown_user_return_same_error(
    client: AsyncClient, active_user: User
) -> None:
    wrong_password = await client.post(
        "/api/v1/auth/login",
        json={"username": "manager1", "password": "wrong-password"},
    )
    unknown_user = await client.post(
        "/api/v1/auth/login",
        json={"username": "ghost", "password": "wrong-password"},
    )

    assert wrong_password.status_code == 401
    assert unknown_user.status_code == 401
    assert wrong_password.json() == unknown_user.json()
    assert wrong_password.json()["error"]["code"] == "INVALID_CREDENTIALS"
    assert SESSION_COOKIE_NAME not in wrong_password.cookies


async def test_login_inactive_user_returns_invalid_credentials(
    db_session: AsyncSession, active_user: User, client: AsyncClient
) -> None:
    active_user.is_active = False
    await db_session.commit()

    response = await client.post(
        "/api/v1/auth/login",
        json={"username": "manager1", "password": "correct-password"},
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_CREDENTIALS"


async def test_me_reads_login_cookie(client: AsyncClient, active_user: User) -> None:
    login_response = await client.post(
        "/api/v1/auth/login",
        json={"username": "manager1", "password": "correct-password"},
    )
    assert login_response.status_code == 200

    response = await client.get("/api/v1/auth/me")

    assert response.status_code == 200
    assert response.json() == login_response.json()


async def test_me_without_cookie_returns_401(client: AsyncClient) -> None:
    response = await client.get("/api/v1/auth/me")

    assert response.status_code == 401


async def test_logout_deletes_session_row_and_cookie(
    db_session: AsyncSession, client: AsyncClient, active_user: User
) -> None:
    await client.post(
        "/api/v1/auth/login",
        json={"username": "manager1", "password": "correct-password"},
    )
    token = client.cookies.get(SESSION_COOKIE_NAME)
    assert token is not None

    response = await client.post("/api/v1/auth/logout")

    assert response.status_code == 200
    assert response.json() == {"success": True}
    auth_sessions = (await db_session.scalars(select(AuthSession))).all()
    assert list(auth_sessions) == []
    assert SESSION_COOKIE_NAME not in client.cookies

    me_response = await client.get("/api/v1/auth/me")
    assert me_response.status_code == 401

    repeated_logout = await client.post("/api/v1/auth/logout")
    assert repeated_logout.status_code == 401
