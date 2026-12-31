import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from dance_crm.models import Group, GroupTrainer, User


async def create_group_request(
    manager_client: AsyncClient,
    trainer_ids: list[int],
    name: str = "WCS1",
    duration: int = 60,
    schedule_slots: list[dict[str, object]] | None = None,
) -> Response:
    return await manager_client.post(
        "/api/v1/groups",
        json={
            "name": name,
            "default_duration_minutes": duration,
            "trainer_ids": trainer_ids,
            "schedule_slots": schedule_slots
            if schedule_slots is not None
            else [{"weekday": 2, "start_time": "19:00", "duration_minutes": 60}],
        },
    )


async def add_user(
    session: AsyncSession,
    username: str,
    role: str = "trainer",
    is_active: bool = True,
) -> User:
    user = User(
        email=f"{username}@gmail.com",
        username=username,
        password_hash="hashed",
        full_name=username.title(),
        role=role,
        is_active=is_active,
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


async def test_group_list(manager_client: AsyncClient) -> None:
    response = await manager_client.get("/api/v1/groups")

    assert response.status_code == 200


async def test_group_list_ordering(manager_client: AsyncClient, trainer: User) -> None:
    await create_group_request(manager_client, [trainer.id], name="WCS1")
    await create_group_request(manager_client, [trainer.id], name="Hustle2")

    response = await manager_client.get("/api/v1/groups")

    assert response.status_code == 200
    names = [group["name"] for group in response.json()]
    assert names == ["Hustle2", "WCS1"]


async def test_failed_group_search(manager_client: AsyncClient) -> None:
    response = await manager_client.get("/api/v1/groups/33")

    assert response.status_code == 404
    body = response.json()
    assert body["error"]["code"] == "NOT_FOUND"


async def test_group_search(
    manager_client: AsyncClient, db_session: AsyncSession, trainer: User
) -> None:
    group = Group(name="Zumba", default_duration_minutes=60, trainers=[trainer])
    db_session.add(group)
    await db_session.commit()

    response = await manager_client.get(f"/api/v1/groups/{group.id}")

    assert response.status_code == 200
    assert response.json()["name"] == "Zumba"
    assert [t["id"] for t in response.json()["trainers"]] == [trainer.id]


async def test_success_creation_group(
    manager_client: AsyncClient, trainer: User
) -> None:
    response = await create_group_request(manager_client, [trainer.id], duration=120)

    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "WCS1"
    assert [t["id"] for t in body["trainers"]] == [trainer.id]
    assert "password_hash" not in body["trainers"][0]


async def test_group_trainers_sorted_by_id(
    manager_client: AsyncClient, db_session: AsyncSession, trainer: User
) -> None:
    second = await add_user(db_session, "trainer_second")

    response = await create_group_request(manager_client, [second.id, trainer.id])

    assert response.status_code == 201
    assert [t["id"] for t in response.json()["trainers"]] == [trainer.id, second.id]


async def test_create_group_requires_trainer_ids(manager_client: AsyncClient) -> None:
    response = await manager_client.post(
        "/api/v1/groups",
        json={
            "name": "WCS1",
            "default_duration_minutes": 60,
            "schedule_slots": [
                {"weekday": 1, "start_time": "10:00", "duration_minutes": 60}
            ],
        },
    )

    assert response.status_code == 400
    assert (await manager_client.get("/api/v1/groups")).json() == []


async def test_create_group_empty_trainer_ids(manager_client: AsyncClient) -> None:
    response = await create_group_request(manager_client, [])

    assert response.status_code == 400
    assert (await manager_client.get("/api/v1/groups")).json() == []


async def test_create_group_duplicate_trainer_ids(
    manager_client: AsyncClient, trainer: User
) -> None:
    response = await create_group_request(manager_client, [trainer.id, trainer.id])

    assert response.status_code == 400
    assert (await manager_client.get("/api/v1/groups")).json() == []


async def test_create_group_rejects_invalid_trainers(
    manager_client: AsyncClient, db_session: AsyncSession
) -> None:
    inactive = await add_user(db_session, "inactive_trainer", is_active=False)
    inactive_manager = await add_user(
        db_session, "inactive_manager", role="manager", is_active=False
    )

    for ids in ([inactive.id], [inactive_manager.id], [999999]):
        response = await create_group_request(manager_client, ids)
        assert response.status_code == 400

    assert (await manager_client.get("/api/v1/groups")).json() == []


async def test_update_group_name_only_keeps_trainers(
    manager_client: AsyncClient, db_session: AsyncSession, trainer: User
) -> None:
    second = await add_user(db_session, "trainer_second")
    created = await create_group_request(
        manager_client, [second.id, trainer.id], duration=120
    )
    group_id = created.json()["id"]

    response = await manager_client.patch(
        f"/api/v1/groups/{group_id}", json={"name": "WCS2"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "WCS2"
    assert body["default_duration_minutes"] == 120
    assert body["created_at"] != body["updated_at"]
    assert [t["id"] for t in body["trainers"]] == [trainer.id, second.id]


async def test_update_group_duration_only(
    manager_client: AsyncClient, trainer: User
) -> None:
    created = await create_group_request(manager_client, [trainer.id], duration=60)
    group_id = created.json()["id"]

    response = await manager_client.patch(
        f"/api/v1/groups/{group_id}", json={"default_duration_minutes": 120}
    )

    assert response.status_code == 200
    assert response.json()["default_duration_minutes"] == 120
    assert [t["id"] for t in response.json()["trainers"]] == [trainer.id]


async def test_update_group_trainers_only_replaces_assignments(
    manager_client: AsyncClient, db_session: AsyncSession, trainer: User
) -> None:
    second = await add_user(db_session, "trainer_second")
    third = await add_user(db_session, "trainer_third")
    created = await create_group_request(
        manager_client, [trainer.id, second.id], name="Hustle"
    )
    group_id = created.json()["id"]

    response = await manager_client.patch(
        f"/api/v1/groups/{group_id}", json={"trainer_ids": [third.id]}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "Hustle"
    assert [t["id"] for t in body["trainers"]] == [third.id]

    fetched = await manager_client.get(f"/api/v1/groups/{group_id}")
    assert [t["id"] for t in fetched.json()["trainers"]] == [third.id]

    rows = (
        (
            await db_session.execute(
                select(GroupTrainer.trainer_id).where(GroupTrainer.group_id == group_id)
            )
        )
        .scalars()
        .all()
    )
    assert list(rows) == [third.id]


async def test_update_group_invalid_trainers_leave_no_partial_changes(
    manager_client: AsyncClient, trainer: User
) -> None:
    created = await create_group_request(manager_client, [trainer.id], name="Original")
    group_id = created.json()["id"]

    response = await manager_client.patch(
        f"/api/v1/groups/{group_id}",
        json={"name": "Changed", "trainer_ids": [999999]},
    )

    assert response.status_code == 400
    fetched = await manager_client.get(f"/api/v1/groups/{group_id}")
    assert fetched.json()["name"] == "Original"
    assert [t["id"] for t in fetched.json()["trainers"]] == [trainer.id]


async def test_update_group_rejects_duplicate_trainer_ids(
    manager_client: AsyncClient, trainer: User
) -> None:
    created = await create_group_request(manager_client, [trainer.id])
    group_id = created.json()["id"]

    response = await manager_client.patch(
        f"/api/v1/groups/{group_id}",
        json={"trainer_ids": [trainer.id, trainer.id]},
    )

    assert response.status_code == 400
    fetched = await manager_client.get(f"/api/v1/groups/{group_id}")
    assert [t["id"] for t in fetched.json()["trainers"]] == [trainer.id]


async def test_update_group_visible_after_new_get(
    manager_client: AsyncClient, trainer: User
) -> None:
    created = await create_group_request(manager_client, [trainer.id])
    group_id = created.json()["id"]

    await manager_client.patch(f"/api/v1/groups/{group_id}", json={"name": "Renamed"})

    response = await manager_client.get(f"/api/v1/groups/{group_id}")
    assert response.status_code == 200
    assert response.json()["name"] == "Renamed"


async def test_update_group_empty_payload(
    manager_client: AsyncClient, trainer: User
) -> None:
    created = await create_group_request(manager_client, [trainer.id])
    group_id = created.json()["id"]

    response = await manager_client.patch(f"/api/v1/groups/{group_id}", json={})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "BAD_REQUEST"


async def test_create_group_rejects_90_minutes_duration(
    manager_client: AsyncClient, trainer: User
) -> None:
    response = await create_group_request(manager_client, [trainer.id], duration=90)

    assert response.status_code == 400
    assert (await manager_client.get("/api/v1/groups")).json() == []


@pytest.mark.parametrize("duration", [0, 30, 90, 240])
async def test_update_group_invalid_duration(
    manager_client: AsyncClient, trainer: User, duration: int
) -> None:
    created = await create_group_request(manager_client, [trainer.id])
    group_id = created.json()["id"]

    response = await manager_client.patch(
        f"/api/v1/groups/{group_id}", json={"default_duration_minutes": duration}
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize(
    "payload",
    [
        {"name": None},
        {"default_duration_minutes": None},
        {"trainer_ids": None},
        {"schedule_slots": None},
    ],
)
async def test_update_group_rejects_explicit_null(
    manager_client: AsyncClient, trainer: User, payload: dict[str, object]
) -> None:
    created = await create_group_request(manager_client, [trainer.id])
    group_id = created.json()["id"]

    response = await manager_client.patch(f"/api/v1/groups/{group_id}", json=payload)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert (await manager_client.get(f"/api/v1/groups/{group_id}")).json() == {
        **created.json(),
        "client_count": 0,
        "clients": [],
    }


async def test_update_group_not_found(manager_client: AsyncClient) -> None:
    response = await manager_client.patch("/api/v1/groups/999", json={"name": "Ghost"})

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"
