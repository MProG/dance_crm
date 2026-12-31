import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from dance_crm.models import Group, GroupScheduleSlot, User


async def create_group(
    manager_client: AsyncClient,
    trainer_id: int,
    default_duration_minutes: int = 60,
    schedule_slots: list[dict[str, object]] | None = None,
):
    payload: dict[str, object] = {
        "name": "WCS1",
        "default_duration_minutes": default_duration_minutes,
        "trainer_ids": [trainer_id],
    }
    if schedule_slots is not None:
        payload["schedule_slots"] = schedule_slots
    return await manager_client.post("/api/v1/groups", json=payload)


async def db_slot_rows(session: AsyncSession, group_id: int) -> list[GroupScheduleSlot]:
    result = await session.execute(
        select(GroupScheduleSlot).where(GroupScheduleSlot.group_id == group_id)
    )
    return list(result.scalars().all())


async def test_create_group_stores_and_sorts_slot_durations(
    manager_client: AsyncClient, trainer: User
) -> None:
    response = await create_group(
        manager_client,
        trainer.id,
        default_duration_minutes=120,
        schedule_slots=[
            {"weekday": 5, "start_time": "19:00", "duration_minutes": 60},
            {"weekday": 2, "start_time": "19:00", "duration_minutes": 120},
            {"weekday": 2, "start_time": "18:30", "duration_minutes": 120},
        ],
    )

    assert response.status_code == 201
    slots = response.json()["schedule_slots"]
    assert slots == [
        {"weekday": 2, "start_time": "18:30", "duration_minutes": 120},
        {"weekday": 2, "start_time": "19:00", "duration_minutes": 120},
        {"weekday": 5, "start_time": "19:00", "duration_minutes": 60},
    ]

    fetched = await manager_client.get(f"/api/v1/groups/{response.json()['id']}")
    assert fetched.json()["schedule_slots"] == slots

    listed = await manager_client.get("/api/v1/groups")
    assert listed.json()[0]["schedule_slots"] == slots


async def test_group_without_slots_created_directly_returns_empty_list(
    manager_client: AsyncClient, db_session: AsyncSession, trainer: User
) -> None:
    group = Group(name="Manual", default_duration_minutes=60, trainers=[trainer])
    db_session.add(group)
    await db_session.commit()

    response = await manager_client.get(f"/api/v1/groups/{group.id}")

    assert response.status_code == 200
    assert response.json()["schedule_slots"] == []


@pytest.mark.parametrize(
    "schedule_slots",
    [
        [{"weekday": 0, "start_time": "19:00", "duration_minutes": 60}],
        [{"weekday": 8, "start_time": "19:00", "duration_minutes": 60}],
        [{"weekday": 1, "start_time": "invalid", "duration_minutes": 60}],
        [{"weekday": 1, "start_time": "19:00", "duration_minutes": 90}],
        [{"weekday": 1, "start_time": "19:00", "duration_minutes": None}],
        [{"weekday": 1, "start_time": "19:00"}],
        [
            {"weekday": 1, "start_time": "19:00", "duration_minutes": 60},
            {"weekday": 1, "start_time": "19:00", "duration_minutes": 120},
        ],
    ],
)
async def test_create_group_rejects_invalid_slots_without_saving(
    manager_client: AsyncClient, trainer: User, schedule_slots: list[dict[str, object]]
) -> None:
    response = await create_group(
        manager_client, trainer.id, schedule_slots=schedule_slots
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert (await manager_client.get("/api/v1/groups")).json() == []


@pytest.mark.parametrize("schedule_slots", [None, []])
async def test_create_group_allows_no_slots(
    manager_client: AsyncClient,
    trainer: User,
    schedule_slots: list[dict[str, object]] | None,
) -> None:
    response = await create_group(
        manager_client, trainer.id, schedule_slots=schedule_slots
    )

    assert response.status_code == 201
    assert response.json()["schedule_slots"] == []
    fetched = await manager_client.get(f"/api/v1/groups/{response.json()['id']}")
    assert fetched.json()["schedule_slots"] == []


async def test_create_group_rejects_explicit_null_schedule_slots(
    manager_client: AsyncClient, trainer: User
) -> None:
    response = await manager_client.post(
        "/api/v1/groups",
        json={
            "name": "Null slots",
            "default_duration_minutes": 60,
            "trainer_ids": [trainer.id],
            "schedule_slots": None,
        },
    )

    assert response.status_code == 400
    assert (await manager_client.get("/api/v1/groups")).json() == []


async def test_create_group_invalid_trainers_saves_no_slots(
    manager_client: AsyncClient, trainer: User, db_session: AsyncSession
) -> None:
    response = await manager_client.post(
        "/api/v1/groups",
        json={
            "name": "Bad trainers",
            "default_duration_minutes": 60,
            "trainer_ids": [999999],
            "schedule_slots": [
                {"weekday": 1, "start_time": "19:00", "duration_minutes": 60}
            ],
        },
    )

    assert response.status_code == 400
    assert await db_slot_rows(db_session, 1) == []


async def test_patch_group_replaces_slots_atomically(
    manager_client: AsyncClient, trainer: User, db_session: AsyncSession
) -> None:
    created = await create_group(
        manager_client,
        trainer.id,
        default_duration_minutes=120,
        schedule_slots=[
            {"weekday": 1, "start_time": "19:00", "duration_minutes": 120},
            {"weekday": 3, "start_time": "20:00", "duration_minutes": 120},
        ],
    )
    group_id = created.json()["id"]
    old_ids = {row.id for row in await db_slot_rows(db_session, group_id)}

    response = await manager_client.patch(
        f"/api/v1/groups/{group_id}",
        json={
            "default_duration_minutes": 60,
            "schedule_slots": [
                {"weekday": 7, "start_time": "11:00", "duration_minutes": 60},
                {"weekday": 2, "start_time": "18:00", "duration_minutes": 120},
            ],
        },
    )

    assert response.status_code == 200
    expected = [
        {"weekday": 2, "start_time": "18:00", "duration_minutes": 120},
        {"weekday": 7, "start_time": "11:00", "duration_minutes": 60},
    ]
    assert response.json()["schedule_slots"] == expected
    fetched = await manager_client.get(f"/api/v1/groups/{group_id}")
    assert fetched.json()["schedule_slots"] == expected

    rows = await db_slot_rows(db_session, group_id)
    assert {row.id for row in rows}.isdisjoint(old_ids)
    assert len(rows) == 2


async def test_patch_default_duration_alone_keeps_existing_slot_durations(
    manager_client: AsyncClient, trainer: User
) -> None:
    created = await create_group(
        manager_client,
        trainer.id,
        default_duration_minutes=60,
        schedule_slots=[{"weekday": 1, "start_time": "19:00", "duration_minutes": 60}],
    )
    group_id = created.json()["id"]

    response = await manager_client.patch(
        f"/api/v1/groups/{group_id}", json={"default_duration_minutes": 120}
    )

    assert response.status_code == 200
    assert response.json()["schedule_slots"] == [
        {"weekday": 1, "start_time": "19:00", "duration_minutes": 60}
    ]


async def test_patch_slots_without_duration_rejected(
    manager_client: AsyncClient, trainer: User
) -> None:
    created = await create_group(
        manager_client,
        trainer.id,
        default_duration_minutes=120,
        schedule_slots=[{"weekday": 1, "start_time": "10:00", "duration_minutes": 120}],
    )
    before = created.json()

    response = await manager_client.patch(
        f"/api/v1/groups/{before['id']}",
        json={"schedule_slots": [{"weekday": 4, "start_time": "20:00"}]},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    fetched = await manager_client.get(f"/api/v1/groups/{before['id']}")
    assert fetched.json() == {**before, "client_count": 0, "clients": []}


async def test_patch_empty_slots_clears_all(
    manager_client: AsyncClient, trainer: User, db_session: AsyncSession
) -> None:
    created = await create_group(
        manager_client,
        trainer.id,
        schedule_slots=[
            {"weekday": 1, "start_time": "19:00", "duration_minutes": 60},
            {"weekday": 3, "start_time": "20:00", "duration_minutes": 120},
        ],
    )
    group_id = created.json()["id"]

    response = await manager_client.patch(
        f"/api/v1/groups/{group_id}", json={"schedule_slots": []}
    )

    assert response.status_code == 200
    assert response.json()["schedule_slots"] == []
    fetched = await manager_client.get(f"/api/v1/groups/{group_id}")
    assert fetched.json()["schedule_slots"] == []
    assert await db_slot_rows(db_session, group_id) == []


@pytest.mark.parametrize(
    "patch_payload",
    [
        {"schedule_slots": None},
        {
            "schedule_slots": [
                {"weekday": 1, "start_time": "19:00", "duration_minutes": 60},
                {"weekday": 1, "start_time": "19:00", "duration_minutes": 120},
            ]
        },
        {
            "schedule_slots": [
                {"weekday": 8, "start_time": "19:00", "duration_minutes": 60}
            ]
        },
        {
            "schedule_slots": [
                {"weekday": 1, "start_time": "19:00", "duration_minutes": 30}
            ]
        },
    ],
)
async def test_patch_invalid_slots_leave_old_slots_and_fields_untouched(
    manager_client: AsyncClient, trainer: User, patch_payload: dict[str, object]
) -> None:
    initial_slots = [{"weekday": 1, "start_time": "19:00", "duration_minutes": 60}]
    created = await create_group(
        manager_client, trainer.id, schedule_slots=initial_slots
    )
    before = created.json()

    response = await manager_client.patch(
        f"/api/v1/groups/{before['id']}",
        json={"name": "Should not apply", **patch_payload},
    )

    assert response.status_code == 400
    assert (await manager_client.get(f"/api/v1/groups/{before['id']}")).json() == {
        **before,
        "client_count": 0,
        "clients": [],
    }


async def test_patch_invalid_trainers_with_valid_slots_saves_nothing(
    manager_client: AsyncClient, trainer: User
) -> None:
    created = await create_group(
        manager_client,
        trainer.id,
        schedule_slots=[{"weekday": 1, "start_time": "19:00", "duration_minutes": 60}],
    )
    before = created.json()

    response = await manager_client.patch(
        f"/api/v1/groups/{before['id']}",
        json={
            "trainer_ids": [999999],
            "schedule_slots": [
                {"weekday": 6, "start_time": "12:00", "duration_minutes": 60}
            ],
        },
    )

    assert response.status_code == 400
    assert (await manager_client.get(f"/api/v1/groups/{before['id']}")).json() == {
        **before,
        "client_count": 0,
        "clients": [],
    }
