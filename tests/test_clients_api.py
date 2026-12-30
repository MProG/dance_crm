import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from dance_crm.models import Client, ClientGroup, Group, User


async def make_group(session: AsyncSession, name: str) -> Group:
    group = Group(name=name, default_duration_minutes=60)
    session.add(group)
    await session.commit()
    return group


async def count_rows(session: AsyncSession, model: type) -> int:
    return (await session.scalar(select(func.count()).select_from(model))) or 0


@pytest.mark.asyncio
async def test_create_client_with_groups(
    manager_client: AsyncClient, db_session: AsyncSession
) -> None:
    first = await make_group(db_session, "Hip-hop")
    second = await make_group(db_session, "Contemporary")

    response = await manager_client.post(
        "/api/v1/clients",
        json={
            "full_name": "Анна Смирнова",
            "phone": "+375290000001",
            "contact_info": "Мама",
            "group_ids": [second.id, first.id],
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["full_name"] == "Анна Смирнова"
    assert body["phone"] == "+375290000001"
    assert body["contact_info"] == "Мама"
    assert body["status"] == "active"
    assert body["balance_minutes"] == 0
    assert body["groups"] == [
        {"id": first.id, "name": "Hip-hop"},
        {"id": second.id, "name": "Contemporary"},
    ]
    assert "main_group" not in body
    assert "active_subscription" not in body
    assert await count_rows(db_session, ClientGroup) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("extra", [{}, {"group_ids": []}])
async def test_create_client_without_groups(
    manager_client: AsyncClient, db_session: AsyncSession, extra: dict[str, object]
) -> None:
    response = await manager_client.post(
        "/api/v1/clients",
        json={"full_name": "Иван Петров", **extra},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["groups"] == []
    assert body["phone"] is None
    assert body["contact_info"] is None
    assert body["status"] == "active"
    assert body["balance_minutes"] == 0
    assert await count_rows(db_session, Client) == 1
    assert await count_rows(db_session, ClientGroup) == 0


@pytest.mark.asyncio
async def test_create_client_ignores_status_in_body(
    manager_client: AsyncClient, db_session: AsyncSession
) -> None:
    response = await manager_client.post(
        "/api/v1/clients",
        json={"full_name": "Статус Тест", "status": "inactive"},
    )
    assert response.status_code == 201
    assert response.json()["status"] == "active"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "group_ids, expected_code",
    [
        ([999999], "BAD_REQUEST"),
        ("DUPLICATE", "BAD_REQUEST"),
        (None, "VALIDATION_ERROR"),
        ([0], "VALIDATION_ERROR"),
    ],
)
async def test_create_client_invalid_group_ids_creates_nothing(
    manager_client: AsyncClient,
    db_session: AsyncSession,
    group_ids: object,
    expected_code: str,
) -> None:
    group = await make_group(db_session, "Existing")
    ids: object = [group.id, group.id] if group_ids == "DUPLICATE" else group_ids

    response = await manager_client.post(
        "/api/v1/clients",
        json={"full_name": "Без группы", "group_ids": ids},
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == expected_code
    assert await count_rows(db_session, Client) == 0
    assert await count_rows(db_session, ClientGroup) == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["", "   "])
async def test_create_client_blank_name_returns_400(
    manager_client: AsyncClient, db_session: AsyncSession, name: str
) -> None:
    response = await manager_client.post("/api/v1/clients", json={"full_name": name})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert await count_rows(db_session, Client) == 0


@pytest.mark.asyncio
async def test_create_group_client(
    manager_client: AsyncClient, db_session: AsyncSession
) -> None:
    group = await make_group(db_session, "Salsa")

    response = await manager_client.post(
        f"/api/v1/groups/{group.id}/clients",
        json={"full_name": "Ольга Ким", "phone": None, "contact_info": "tg: @olga"},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["full_name"] == "Ольга Ким"
    assert body["groups"] == [{"id": group.id, "name": "Salsa"}]
    assert body["status"] == "active"
    assert body["balance_minutes"] == 0
    assert await count_rows(db_session, Client) == 1
    assert await count_rows(db_session, ClientGroup) == 1


@pytest.mark.asyncio
async def test_create_group_client_unknown_group_returns_404_without_client(
    manager_client: AsyncClient, db_session: AsyncSession
) -> None:
    response = await manager_client.post(
        "/api/v1/groups/999999/clients", json={"full_name": "Несуществующий"}
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"
    assert await count_rows(db_session, Client) == 0


@pytest.mark.asyncio
async def test_trainer_can_create_client_in_own_group(
    trainer_client: AsyncClient,
    trainer: User,
    db_session: AsyncSession,
) -> None:
    group = Group(name="Тренерская", default_duration_minutes=60, trainers=[trainer])
    db_session.add(group)
    await db_session.commit()

    response = await trainer_client.post(
        f"/api/v1/groups/{group.id}/clients",
        json={"full_name": "Клиент Тренера"},
    )
    assert response.status_code == 201
    assert response.json()["groups"] == [{"id": group.id, "name": "Тренерская"}]
    assert await count_rows(db_session, Client) == 1
    assert await count_rows(db_session, ClientGroup) == 1


@pytest.mark.asyncio
async def test_trainer_cannot_create_client_globally_or_in_foreign_group(
    trainer_client: AsyncClient,
    trainer: User,
    db_session: AsyncSession,
) -> None:
    own = Group(name="Своя", default_duration_minutes=60, trainers=[trainer])
    foreign = Group(name="Чужая", default_duration_minutes=60)
    db_session.add_all([own, foreign])
    await db_session.commit()

    general = await trainer_client.post(
        "/api/v1/clients",
        json={"full_name": "Клиент", "group_ids": [own.id]},
    )
    foreign_nested = await trainer_client.post(
        f"/api/v1/groups/{foreign.id}/clients", json={"full_name": "Клиент"}
    )
    missing_nested = await trainer_client.post(
        "/api/v1/groups/999999/clients", json={"full_name": "Клиент"}
    )
    assert general.status_code == 403
    assert foreign_nested.status_code == 403
    assert missing_nested.status_code == 404
    assert await count_rows(db_session, Client) == 0
    assert await count_rows(db_session, ClientGroup) == 0


@pytest.mark.asyncio
async def test_guest_cannot_create_client(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    group = await make_group(db_session, "Гостевая")

    general = await client.post("/api/v1/clients", json={"full_name": "Клиент"})
    nested = await client.post(
        f"/api/v1/groups/{group.id}/clients", json={"full_name": "Клиент"}
    )
    assert general.status_code == 401
    assert nested.status_code == 401
    assert general.json()["error"]["code"] == "AUTH_REQUIRED"
    assert await count_rows(db_session, Client) == 0
