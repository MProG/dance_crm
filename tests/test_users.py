import pytest_asyncio
from fastapi import status
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from dance_crm.models import User


@pytest_asyncio.fixture
async def user_list(db_session: AsyncSession) -> list[User]:
    user1 = User(
        email="test@gmail.com",
        username="user_name",
        password_hash="hashed",
        full_name="Alice Trainer",
        role="trainer",
        is_active=True,
    )
    user2 = User(
        email="test2@gmail.com",
        username="Tom",
        password_hash="hd333ashed",
        full_name="Tom Trainer",
        role="trainer",
        is_active=False,
    )
    db_session.add(user1)
    db_session.add(user2)
    await db_session.commit()
    return [user1, user2]


async def test_active_user_list(
    manager_client: AsyncClient, user_list: list[User]
) -> None:
    response = await manager_client.get("/api/v1/users", params={"role": "trainer"})
    assert response.status_code == status.HTTP_200_OK
    assert [item["username"] for item in response.json()] == [user_list[0].username]
    assert all("password_hash" not in item for item in response.json())


async def test_full_user_list(
    manager_client: AsyncClient, user_list: list[User], manager: User
) -> None:
    response = await manager_client.get("/api/v1/users")
    assert response.status_code == status.HTTP_200_OK
    assert {item["username"] for item in response.json()} == {
        user_list[0].username,
        manager.username,
    }
    assert all("password_hash" not in item for item in response.json())


async def test_user_list_guest_returns_401(client: AsyncClient) -> None:
    response = await client.get("/api/v1/users")

    assert response.status_code == status.HTTP_401_UNAUTHORIZED
    assert response.json()["error"]["code"] == "AUTH_REQUIRED"


async def test_user_list_guest_with_role_filter_returns_401(
    client: AsyncClient,
) -> None:
    response = await client.get("/api/v1/users", params={"role": "trainer"})

    assert response.status_code == status.HTTP_401_UNAUTHORIZED
    assert response.json()["error"]["code"] == "AUTH_REQUIRED"


async def test_user_list_trainer_returns_403(
    trainer_client: AsyncClient,
) -> None:
    response = await trainer_client.get("/api/v1/users", params={"active": "true"})

    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert response.json()["error"]["code"] == "FORBIDDEN"


async def test_user_list_active_true_includes_managers_and_active_trainers(
    manager_client: AsyncClient, user_list: list[User], manager: User
) -> None:
    response = await manager_client.get("/api/v1/users", params={"active": "true"})

    assert response.status_code == status.HTTP_200_OK
    roles = {item["username"]: item["role"] for item in response.json()}
    assert roles == {
        user_list[0].username: "trainer",
        manager.username: "manager",
    }


async def test_user_list_active_false_returns_only_inactive(
    manager_client: AsyncClient, user_list: list[User]
) -> None:
    response = await manager_client.get("/api/v1/users", params={"active": "false"})

    assert response.status_code == status.HTTP_200_OK
    assert [item["username"] for item in response.json()] == [user_list[1].username]
