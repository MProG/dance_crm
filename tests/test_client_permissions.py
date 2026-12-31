import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from dance_crm.models import Client, ClientGroup, Group, User
from dance_crm.security import SESSION_COOKIE_NAME, create_session


def group_payload(trainer_id: int, name: str) -> dict[str, object]:
    return {
        "name": name,
        "default_duration_minutes": 60,
        "trainer_ids": [trainer_id],
        "schedule_slots": [
            {"weekday": 2, "start_time": "18:00", "duration_minutes": 60}
        ],
    }


async def login_as(ac: AsyncClient, session: AsyncSession, user: User) -> AsyncClient:
    token = await create_session(session, user.id)
    ac.cookies.set(SESSION_COOKIE_NAME, token)
    return ac


async def make_group(
    session: AsyncSession, name: str, trainers: list[User] | None = None
) -> Group:
    group = Group(name=name, default_duration_minutes=60, trainers=trainers or [])
    session.add(group)
    await session.commit()
    return group


async def make_client_row(
    session: AsyncSession,
    full_name: str,
    groups: list[Group],
    status: str = "active",
) -> Client:
    client_row = Client(
        full_name=full_name,
        groups=groups,
        status=status,
        balance_minutes=0,
    )
    session.add(client_row)
    await session.commit()
    return client_row


async def link_group_ids(session: AsyncSession, client_id: int) -> list[int]:
    rows = await session.scalars(
        select(ClientGroup.group_id)
        .where(ClientGroup.client_id == client_id)
        .order_by(ClientGroup.group_id)
    )
    return list(rows)


@pytest.mark.asyncio
async def test_group_roster_permissions_for_manager_and_trainer(
    db_session: AsyncSession,
    manager_client: AsyncClient,
    trainer_client: AsyncClient,
    manager: User,
    trainer: User,
) -> None:
    own = await make_group(db_session, "Own group", [trainer])
    foreign = await make_group(db_session, "Foreign group")
    active_student = await make_client_row(db_session, "Active Student", [own, foreign])
    await make_client_row(db_session, "Inactive Student", [own], status="inactive")
    foreign_student = await make_client_row(db_session, "Foreign Student", [foreign])

    await login_as(manager_client, db_session, manager)
    manager_own = await manager_client.get(f"/api/v1/groups/{own.id}")
    assert manager_own.status_code == 200
    assert manager_own.json()["client_count"] == 1
    assert [c["id"] for c in manager_own.json()["clients"]] == [active_student.id]

    manager_foreign = await manager_client.get(f"/api/v1/groups/{foreign.id}")
    assert manager_foreign.status_code == 200
    assert manager_foreign.json()["client_count"] == 2
    assert [c["id"] for c in manager_foreign.json()["clients"]] == [
        active_student.id,
        foreign_student.id,
    ]

    await login_as(trainer_client, db_session, trainer)
    trainer_own = await trainer_client.get(f"/api/v1/groups/{own.id}")
    assert trainer_own.status_code == 200
    assert trainer_own.json()["client_count"] == 1
    assert [c["id"] for c in trainer_own.json()["clients"]] == [active_student.id]

    trainer_foreign = await trainer_client.get(f"/api/v1/groups/{foreign.id}")
    assert trainer_foreign.status_code == 404
    assert trainer_foreign.json()["error"]["code"] == "NOT_FOUND"

    missing = await trainer_client.get("/api/v1/groups/999999")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "NOT_FOUND"


@pytest.mark.asyncio
async def test_client_stage_scenario_through_api(
    db_session: AsyncSession,
    manager_client: AsyncClient,
    manager: User,
    trainer: User,
) -> None:
    manager_ac = await login_as(manager_client, db_session, manager)

    first_resp = await manager_ac.post(
        "/api/v1/groups", json=group_payload(trainer.id, "Alpha Group")
    )
    second_resp = await manager_ac.post(
        "/api/v1/groups", json=group_payload(trainer.id, "Beta Group")
    )
    assert first_resp.status_code == 201
    assert second_resp.status_code == 201
    first_id = first_resp.json()["id"]
    second_id = second_resp.json()["id"]

    created = await manager_ac.post(
        f"/api/v1/groups/{first_id}/clients",
        json={"full_name": "Мария Иванова", "phone": "+375291112233"},
    )
    assert created.status_code == 201
    client_id = created.json()["id"]
    assert created.json()["groups"] == [{"id": first_id, "name": "Alpha Group"}]

    client_row = await db_session.get(Client, client_id)
    assert client_row is not None
    client_row.balance_minutes = 120
    await db_session.commit()

    found = await manager_ac.get(
        "/api/v1/clients", params={"query": "мария", "limit": 20, "offset": 0}
    )
    assert found.status_code == 200
    assert [item["id"] for item in found.json()["items"]] == [client_id]

    patched = await manager_ac.patch(
        f"/api/v1/clients/{client_id}",
        json={"group_ids": [first_id, second_id]},
    )
    assert patched.status_code == 200
    assert [g["id"] for g in patched.json()["groups"]] == [first_id, second_id]

    deleted = await manager_ac.delete(f"/api/v1/groups/{first_id}/clients/{client_id}")
    assert deleted.status_code == 204
    assert deleted.content == b""

    card = await manager_ac.get(f"/api/v1/clients/{client_id}")
    assert card.status_code == 200
    body = card.json()
    assert body["full_name"] == "Мария Иванова"
    assert body["status"] == "active"
    assert body["balance_minutes"] == 120
    assert body["groups"] == [{"id": second_id, "name": "Beta Group"}]
    assert await link_group_ids(db_session, client_id) == [second_id]

    second_group = await manager_ac.get(f"/api/v1/groups/{second_id}")
    assert second_group.status_code == 200
    assert second_group.json()["client_count"] == 1
    assert [c["id"] for c in second_group.json()["clients"]] == [client_id]

    first_group = await manager_ac.get(f"/api/v1/groups/{first_id}")
    assert first_group.status_code == 200
    assert first_group.json()["client_count"] == 0
    assert first_group.json()["clients"] == []

    deactivated = await manager_ac.patch(
        f"/api/v1/clients/{client_id}", json={"status": "inactive"}
    )
    assert deactivated.status_code == 200
    assert deactivated.json()["status"] == "inactive"
    assert [g["id"] for g in deactivated.json()["groups"]] == [second_id]

    after_second = await manager_ac.get(f"/api/v1/groups/{second_id}")
    assert after_second.status_code == 200
    assert after_second.json()["client_count"] == 0
    assert after_second.json()["clients"] == []

    await db_session.refresh(client_row)
    assert client_row.status == "inactive"
    assert client_row.balance_minutes == 120
    assert await link_group_ids(db_session, client_id) == [second_id]

    inactive_card = await manager_ac.get(f"/api/v1/clients/{client_id}")
    assert inactive_card.status_code == 200
    assert inactive_card.json()["groups"] == [{"id": second_id, "name": "Beta Group"}]
