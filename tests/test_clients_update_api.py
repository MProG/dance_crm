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


async def make_client(
    session: AsyncSession, name: str = "Иван Иванов", groups: list[Group] | None = None
) -> Client:
    client = Client(full_name=name, phone="+375290000001", groups=groups or [])
    session.add(client)
    await session.commit()
    return client


async def count_rows(session: AsyncSession, model: type) -> int:
    return (await session.scalar(select(func.count()).select_from(model))) or 0


@pytest.mark.asyncio
async def test_patch_client_fields_and_clear_contacts(
    manager_client: AsyncClient, db_session: AsyncSession
) -> None:
    client = await make_client(db_session)

    response = await manager_client.patch(
        f"/api/v1/clients/{client.id}",
        json={"full_name": "Пётр Петров", "contact_info": "папа"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["full_name"] == "Пётр Петров"
    assert body["phone"] == "+375290000001"
    assert body["contact_info"] == "папа"

    cleared = await manager_client.patch(
        f"/api/v1/clients/{client.id}",
        json={"phone": None, "contact_info": None},
    )
    assert cleared.status_code == 200
    assert cleared.json()["phone"] is None
    assert cleared.json()["contact_info"] is None


@pytest.mark.asyncio
async def test_patch_client_group_ids_replaces_links_atomically(
    manager_client: AsyncClient, db_session: AsyncSession
) -> None:
    first = await make_group(db_session, "G1")
    second = await make_group(db_session, "G2")
    third = await make_group(db_session, "G3")
    client = await make_client(db_session, groups=[first, second])

    response = await manager_client.patch(
        f"/api/v1/clients/{client.id}",
        json={"group_ids": [third.id, second.id]},
    )
    assert response.status_code == 200
    assert response.json()["groups"] == [
        {"id": second.id, "name": "G2"},
        {"id": third.id, "name": "G3"},
    ]
    assert await count_rows(db_session, ClientGroup) == 2

    detached = await manager_client.patch(
        f"/api/v1/clients/{client.id}", json={"group_ids": []}
    )
    assert detached.status_code == 200
    assert detached.json()["groups"] == []
    assert await count_rows(db_session, Client) == 1
    assert await count_rows(db_session, ClientGroup) == 0


@pytest.mark.asyncio
async def test_patch_client_inactive_keeps_groups(
    manager_client: AsyncClient, db_session: AsyncSession
) -> None:
    group = await make_group(db_session, "G1")
    client = await make_client(db_session, groups=[group])

    response = await manager_client.patch(
        f"/api/v1/clients/{client.id}", json={"status": "inactive"}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "inactive"
    assert body["groups"] == [{"id": group.id, "name": "G1"}]
    assert await count_rows(db_session, ClientGroup) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload, code",
    [
        ({}, "BAD_REQUEST"),
        ({"group_ids": None}, "VALIDATION_ERROR"),
        ({"full_name": None}, "VALIDATION_ERROR"),
        ({"status": None}, "VALIDATION_ERROR"),
        ({"status": "archived"}, "VALIDATION_ERROR"),
        ({"full_name": "  "}, "VALIDATION_ERROR"),
        ({"group_ids": [0]}, "VALIDATION_ERROR"),
    ],
)
async def test_patch_client_invalid_payload_returns_400(
    manager_client: AsyncClient,
    db_session: AsyncSession,
    payload: dict[str, object],
    code: str,
) -> None:
    client = await make_client(db_session)
    response = await manager_client.patch(f"/api/v1/clients/{client.id}", json=payload)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == code


@pytest.mark.asyncio
@pytest.mark.parametrize("ids_mode", ["missing", "duplicate"])
async def test_patch_client_invalid_group_ids_leaves_data_unchanged(
    manager_client: AsyncClient, db_session: AsyncSession, ids_mode: str
) -> None:
    group = await make_group(db_session, "G1")
    client = await make_client(db_session, groups=[group])

    bad_ids = [999999] if ids_mode == "missing" else [group.id, group.id]
    response = await manager_client.patch(
        f"/api/v1/clients/{client.id}",
        json={"full_name": "Новое Имя", "group_ids": bad_ids},
    )
    assert response.status_code == 400

    await db_session.refresh(client, attribute_names=["groups"])
    assert client.full_name == "Иван Иванов"
    assert [g.id for g in client.groups] == [group.id]
    assert await count_rows(db_session, ClientGroup) == 1


@pytest.mark.asyncio
async def test_patch_missing_client_returns_404(
    manager_client: AsyncClient,
) -> None:
    response = await manager_client.patch(
        "/api/v1/clients/999999", json={"full_name": "Кто-то"}
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


@pytest.mark.asyncio
async def test_trainer_can_patch_profile_and_status_in_own_group(
    trainer_client: AsyncClient,
    trainer: User,
    db_session: AsyncSession,
) -> None:
    group = Group(name="Своя", default_duration_minutes=60, trainers=[trainer])
    db_session.add(group)
    await db_session.commit()
    client = await make_client(db_session, groups=[group])

    response = await trainer_client.patch(
        f"/api/v1/clients/{client.id}",
        json={
            "full_name": "Новое Имя",
            "phone": None,
            "status": "inactive",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["full_name"] == "Новое Имя"
    assert body["phone"] is None
    assert body["status"] == "inactive"
    assert body["groups"] == [{"id": group.id, "name": "Своя"}]


@pytest.mark.asyncio
async def test_trainer_cannot_patch_group_ids_foreign_or_ungrouped_client(
    trainer_client: AsyncClient,
    trainer: User,
    db_session: AsyncSession,
) -> None:
    own = Group(name="Своя", default_duration_minutes=60, trainers=[trainer])
    foreign = Group(name="Чужая", default_duration_minutes=60)
    db_session.add_all([own, foreign])
    await db_session.commit()

    own_client = await make_client(db_session, name="Свой клиент", groups=[own])
    foreign_client = await make_client(
        db_session, name="Чужой клиент", groups=[foreign]
    )
    ungrouped = await make_client(db_session, name="Без группы")

    forbidden_group_ids = await trainer_client.patch(
        f"/api/v1/clients/{own_client.id}", json={"group_ids": [own.id]}
    )
    forbidden_empty_group_ids = await trainer_client.patch(
        f"/api/v1/clients/{own_client.id}", json={"group_ids": []}
    )
    foreign_patch = await trainer_client.patch(
        f"/api/v1/clients/{foreign_client.id}", json={"phone": "+375200000000"}
    )
    ungrouped_patch = await trainer_client.patch(
        f"/api/v1/clients/{ungrouped.id}", json={"phone": "+375200000000"}
    )
    missing_patch = await trainer_client.patch(
        "/api/v1/clients/999999", json={"phone": "+375200000000"}
    )

    assert forbidden_group_ids.status_code == 403
    assert forbidden_empty_group_ids.status_code == 403
    assert foreign_patch.status_code == 403
    assert ungrouped_patch.status_code == 403
    assert missing_patch.status_code == 404

    await db_session.refresh(own_client)
    assert own_client.full_name == "Свой клиент"
    assert own_client.phone == "+375290000001"
    assert foreign_client.phone == "+375290000001"
    assert await count_rows(db_session, ClientGroup) == 2


@pytest.mark.asyncio
async def test_guest_cannot_patch_client(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    target = await make_client(db_session)
    response = await client.patch(
        f"/api/v1/clients/{target.id}", json={"full_name": "Гость"}
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTH_REQUIRED"
