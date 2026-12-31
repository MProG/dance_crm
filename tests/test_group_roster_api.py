from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from dance_crm.models import Client, ClientGroup, Group, User


async def make_group(
    session: AsyncSession, name: str = "Group", trainers: list[User] | None = None
) -> Group:
    group = Group(name=name, default_duration_minutes=60, trainers=trainers or [])
    session.add(group)
    await session.commit()
    return group


async def add_client(
    session: AsyncSession,
    full_name: str,
    groups: list[Group] | None = None,
    status: str = "active",
    balance_minutes: int = 0,
) -> Client:
    client = Client(
        full_name=full_name,
        groups=groups or [],
        status=status,
        balance_minutes=balance_minutes,
    )
    session.add(client)
    await session.commit()
    return client


async def get_roster(
    manager_client: AsyncClient, group_id: int
) -> tuple[int, list[dict[str, object]]]:
    response = await manager_client.get(f"/api/v1/groups/{group_id}")
    assert response.status_code == 200
    body = response.json()
    return body["client_count"], body["clients"]


async def test_group_detail_empty_roster(
    manager_client: AsyncClient, db_session: AsyncSession
) -> None:
    group = await make_group(db_session)

    count, clients = await get_roster(manager_client, group.id)

    assert count == 0
    assert clients == []


async def test_group_detail_sorts_by_full_name_and_id(
    manager_client: AsyncClient, db_session: AsyncSession
) -> None:
    group = await make_group(db_session)
    first_alex = await add_client(db_session, "Alex", [group])
    bella = await add_client(db_session, "Bella", [group])
    second_alex = await add_client(db_session, "Alex", [group])
    zoe = await add_client(db_session, "Zoe", [group])
    assert first_alex.id < second_alex.id

    count, clients = await get_roster(manager_client, group.id)

    assert count == 4
    assert [item["id"] for item in clients] == [
        first_alex.id,
        second_alex.id,
        bella.id,
        zoe.id,
    ]


async def test_group_detail_excludes_foreign_unlinked_and_inactive(
    manager_client: AsyncClient, db_session: AsyncSession
) -> None:
    group = await make_group(db_session)
    other_group = await make_group(db_session, "Other")
    member = await add_client(db_session, "Member", [group])
    await add_client(db_session, "Foreign", [other_group])
    await add_client(db_session, "GroupLess")
    await add_client(db_session, "Inactive", [group], status="inactive")
    detached = await add_client(db_session, "Detached", [group])

    response = await manager_client.patch(
        f"/api/v1/clients/{detached.id}", json={"group_ids": []}
    )
    assert response.status_code == 200

    count, clients = await get_roster(manager_client, group.id)

    assert count == 1
    assert [item["id"] for item in clients] == [member.id]


async def test_group_detail_multi_group_client_in_each_group(
    manager_client: AsyncClient, db_session: AsyncSession
) -> None:
    first = await make_group(db_session, "First")
    second = await make_group(db_session, "Second")
    client = await add_client(db_session, "Shared", [first, second])

    for group in (first, second):
        count, clients = await get_roster(manager_client, group.id)
        assert count == 1
        assert [item["id"] for item in clients] == [client.id]


async def test_group_detail_member_fields_balance_and_subscription(
    manager_client: AsyncClient, db_session: AsyncSession
) -> None:
    group = await make_group(db_session)
    client = await add_client(db_session, "Balanced", [group], balance_minutes=480)

    count, clients = await get_roster(manager_client, group.id)

    assert count == 1
    assert len(clients) == 1
    assert set(clients[0]) == {
        "id",
        "full_name",
        "status",
        "balance_minutes",
        "active_subscription",
    }
    assert clients[0] == {
        "id": client.id,
        "full_name": "Balanced",
        "status": "active",
        "balance_minutes": 480,
        "active_subscription": None,
    }


async def test_client_status_toggle_updates_roster_and_keeps_link(
    manager_client: AsyncClient, db_session: AsyncSession
) -> None:
    group = await make_group(db_session)
    client = await add_client(db_session, "Toggle", [group])

    inactive = await manager_client.patch(
        f"/api/v1/clients/{client.id}", json={"status": "inactive"}
    )
    assert inactive.status_code == 200
    count, clients = await get_roster(manager_client, group.id)
    assert count == 0
    assert clients == []

    link_count = await db_session.scalar(
        select(func.count())
        .select_from(ClientGroup)
        .where(
            ClientGroup.group_id == group.id,
            ClientGroup.client_id == client.id,
        )
    )
    assert link_count == 1

    reactivated = await manager_client.patch(
        f"/api/v1/clients/{client.id}", json={"status": "active"}
    )
    assert reactivated.status_code == 200
    count, clients = await get_roster(manager_client, group.id)
    assert count == 1
    assert [item["id"] for item in clients] == [client.id]


async def test_delete_link_removes_from_roster_without_deleting_client(
    manager_client: AsyncClient, db_session: AsyncSession
) -> None:
    first = await make_group(db_session, "First")
    second = await make_group(db_session, "Second")
    client = await add_client(
        db_session, "Linked", [first, second], balance_minutes=120
    )

    response = await manager_client.delete(
        f"/api/v1/groups/{first.id}/clients/{client.id}"
    )
    assert response.status_code == 204

    count, clients = await get_roster(manager_client, first.id)
    assert count == 0
    assert clients == []
    count, clients = await get_roster(manager_client, second.id)
    assert count == 1
    assert [item["id"] for item in clients] == [client.id]

    stored = await db_session.get(Client, client.id)
    assert stored is not None
    assert stored.status == "active"
    assert stored.balance_minutes == 120
    card = await manager_client.get(f"/api/v1/clients/{client.id}")
    assert card.status_code == 200
    assert card.json()["groups"] == [{"id": second.id, "name": second.name}]


def assert_base_group_fields(body: dict[str, object]) -> None:
    assert "clients" not in body
    assert "client_count" not in body
    assert "id" in body
    assert "name" in body
    assert "trainers" in body
    assert "schedule_slots" in body


async def test_list_create_and_patch_keep_base_group_response(
    manager_client: AsyncClient, trainer: User
) -> None:
    created = await manager_client.post(
        "/api/v1/groups",
        json={
            "name": "BaseContract",
            "default_duration_minutes": 60,
            "trainer_ids": [trainer.id],
        },
    )
    assert created.status_code == 201
    assert_base_group_fields(created.json())
    group_id = created.json()["id"]

    listed = await manager_client.get("/api/v1/groups")
    assert listed.status_code == 200
    assert len(listed.json()) == 1
    assert_base_group_fields(listed.json()[0])

    updated = await manager_client.patch(
        f"/api/v1/groups/{group_id}", json={"name": "BaseContractUpdated"}
    )
    assert updated.status_code == 200
    assert_base_group_fields(updated.json())

    detail = await manager_client.get(f"/api/v1/groups/{group_id}")
    assert "clients" in detail.json()
    assert "client_count" in detail.json()
