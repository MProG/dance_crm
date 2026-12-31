from collections.abc import AsyncGenerator, Awaitable, Callable
from datetime import time

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from dance_crm.main import app
from dance_crm.models import Group, GroupScheduleSlot, User
from dance_crm.security import SESSION_COOKIE_NAME, create_session

ClientFactory = Callable[[User], Awaitable[AsyncClient]]


@pytest_asyncio.fixture
async def make_client(
    client: AsyncClient, db_session: AsyncSession
) -> AsyncGenerator[ClientFactory, None]:
    created: list[AsyncClient] = []

    async def factory(user: User) -> AsyncClient:
        token = await create_session(db_session, user.id)
        ac = AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://testserver",
            cookies={SESSION_COOKIE_NAME: token},
        )
        created.append(ac)
        return ac

    yield factory
    for ac in created:
        await ac.aclose()


async def add_user(
    session: AsyncSession,
    username: str,
    role: str = "trainer",
    is_active: bool = True,
) -> User:
    user = User(
        email=f"{username}@example.com",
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


async def make_group(session: AsyncSession, name: str, trainers: list[User]) -> Group:
    group = Group(
        name=name,
        default_duration_minutes=60,
        trainers=trainers,
        schedule_slots=[
            GroupScheduleSlot(weekday=1, start_time=time(19, 0), duration_minutes=60)
        ],
    )
    session.add(group)
    await session.commit()
    await session.refresh(group)
    return group


def group_payload(trainer_id: int, name: str = "Created") -> dict[str, object]:
    return {
        "name": name,
        "default_duration_minutes": 60,
        "trainer_ids": [trainer_id],
        "schedule_slots": [
            {"weekday": 2, "start_time": "18:00", "duration_minutes": 60}
        ],
    }


async def test_guest_group_endpoints_return_401(client: AsyncClient) -> None:
    responses = [
        await client.get("/api/v1/groups"),
        await client.get("/api/v1/groups/1"),
        await client.post("/api/v1/groups", json=group_payload(1)),
        await client.patch("/api/v1/groups/1", json={"name": "New"}),
        await client.get("/api/v1/users", params={"active": "true"}),
    ]

    for response in responses:
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "AUTH_REQUIRED"


async def test_manager_access_and_manager_as_group_trainer(
    db_session: AsyncSession, manager: User, trainer: User, make_client: ClientFactory
) -> None:
    second_manager = await add_user(db_session, "manager_second", role="manager")
    foreign_trainer = await add_user(db_session, "trainer_foreign")
    not_assigned = await make_group(db_session, "Not assigned", [foreign_trainer])
    admin_client = await make_client(manager)

    listed = await admin_client.get("/api/v1/groups")
    assert listed.status_code == 200
    assert {g["id"] for g in listed.json()} == {not_assigned.id}

    created = await admin_client.post(
        "/api/v1/groups",
        json={
            "name": "Admin teaches",
            "default_duration_minutes": 120,
            "trainer_ids": [manager.id, trainer.id, second_manager.id],
            "schedule_slots": [
                {"weekday": 3, "start_time": "19:00", "duration_minutes": 120}
            ],
        },
    )
    assert created.status_code == 201
    body = created.json()
    expected_ids = sorted([manager.id, trainer.id, second_manager.id])
    assert [t["id"] for t in body["trainers"]] == expected_ids

    patched = await admin_client.patch(
        f"/api/v1/groups/{not_assigned.id}",
        json={
            "name": "Manager edited",
            "trainer_ids": [manager.id],
            "schedule_slots": [
                {"weekday": 5, "start_time": "20:00", "duration_minutes": 120}
            ],
        },
    )
    assert patched.status_code == 200
    assert patched.json()["name"] == "Manager edited"
    assert [t["id"] for t in patched.json()["trainers"]] == [manager.id]

    fetched = await admin_client.get(f"/api/v1/groups/{not_assigned.id}")
    assert fetched.status_code == 200
    assert fetched.json()["schedule_slots"] == [
        {"weekday": 5, "start_time": "20:00", "duration_minutes": 120}
    ]


async def test_manager_in_trainer_ids_must_be_active(
    db_session: AsyncSession, manager: User, make_client: ClientFactory
) -> None:
    inactive_manager = await add_user(
        db_session, "manager_inactive", role="manager", is_active=False
    )
    admin_client = await make_client(manager)

    response = await admin_client.post(
        "/api/v1/groups", json=group_payload(inactive_manager.id)
    )
    assert response.status_code == 400
    assert (await admin_client.get("/api/v1/groups")).json() == []


async def test_trainers_see_only_assigned_groups_shared_access(
    db_session: AsyncSession, trainer: User, make_client: ClientFactory
) -> None:
    manager = await add_user(db_session, "manager_lead", role="manager")
    second = await add_user(db_session, "trainer_second")
    third = await add_user(db_session, "trainer_third")
    shared = await make_group(db_session, "Shared", [trainer, second])
    own_second = await make_group(db_session, "Second only", [second])
    manager_group = await make_group(db_session, "Manager group", [manager])

    first_client = await make_client(trainer)
    second_client = await make_client(second)
    third_client = await make_client(third)

    first_list = (await first_client.get("/api/v1/groups")).json()
    assert [g["id"] for g in first_list] == [shared.id]

    second_list = (await second_client.get("/api/v1/groups")).json()
    assert {g["id"] for g in second_list} == {shared.id, own_second.id}

    third_list = (await third_client.get("/api/v1/groups")).json()
    assert third_list == []

    assert (await first_client.get(f"/api/v1/groups/{shared.id}")).status_code == 200
    assert (await second_client.get(f"/api/v1/groups/{shared.id}")).status_code == 200
    for hidden_id in (own_second.id, manager_group.id):
        response = await first_client.get(f"/api/v1/groups/{hidden_id}")
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "NOT_FOUND"
    assert (await first_client.get("/api/v1/groups/999999")).status_code == 404


async def test_trainer_can_update_only_own_slots(
    db_session: AsyncSession, trainer: User, make_client: ClientFactory
) -> None:
    group = await make_group(db_session, "Own group", [trainer])
    trainer_client = await make_client(trainer)
    new_slots = [
        {"weekday": 6, "start_time": "12:00", "duration_minutes": 120},
        {"weekday": 2, "start_time": "19:00", "duration_minutes": 60},
    ]

    response = await trainer_client.patch(
        f"/api/v1/groups/{group.id}", json={"schedule_slots": new_slots}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "Own group"
    assert body["default_duration_minutes"] == 60
    assert body["schedule_slots"] == sorted(
        new_slots, key=lambda s: (s["weekday"], s["start_time"])
    )

    fetched = await trainer_client.get(f"/api/v1/groups/{group.id}")
    assert fetched.json() == {**body, "client_count": 0, "clients": []}

    cleared = await trainer_client.patch(
        f"/api/v1/groups/{group.id}", json={"schedule_slots": []}
    )
    assert cleared.status_code == 200
    assert cleared.json()["schedule_slots"] == []


async def test_trainer_forbidden_post_foreign_patch_and_missing_patch(
    db_session: AsyncSession, trainer: User, make_client: ClientFactory
) -> None:
    other = await add_user(db_session, "trainer_other")
    foreign = await make_group(db_session, "Foreign", [other])
    trainer_client = await make_client(trainer)

    post_resp = await trainer_client.post(
        "/api/v1/groups", json=group_payload(trainer.id)
    )
    assert post_resp.status_code == 403
    assert post_resp.json()["error"]["code"] == "FORBIDDEN"

    foreign_patch = await trainer_client.patch(
        f"/api/v1/groups/{foreign.id}", json={"schedule_slots": []}
    )
    assert foreign_patch.status_code == 403
    assert foreign_patch.json()["error"]["code"] == "FORBIDDEN"

    missing_patch = await trainer_client.patch(
        "/api/v1/groups/999999", json={"schedule_slots": []}
    )
    assert missing_patch.status_code == 404
    assert missing_patch.json()["error"]["code"] == "NOT_FOUND"


@pytest.mark.parametrize(
    "extra_fields",
    [
        {"name": "New name"},
        {"default_duration_minutes": 120},
        {"trainer_ids": [1]},
        {
            "name": "New name",
            "schedule_slots": [
                {"weekday": 4, "start_time": "10:00", "duration_minutes": 60}
            ],
        },
    ],
)
async def test_trainer_cannot_patch_non_slot_fields_even_in_own_group(
    db_session: AsyncSession,
    trainer: User,
    make_client: ClientFactory,
    extra_fields: dict[str, object],
) -> None:
    group = await make_group(db_session, "Own group", [trainer])
    trainer_client = await make_client(trainer)
    before = (await trainer_client.get(f"/api/v1/groups/{group.id}")).json()

    payload = {"schedule_slots": [], **extra_fields}
    response = await trainer_client.patch(f"/api/v1/groups/{group.id}", json=payload)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"
    assert (await trainer_client.get(f"/api/v1/groups/{group.id}")).json() == before


async def test_trainer_invalid_slots_update_is_atomic(
    db_session: AsyncSession, trainer: User, make_client: ClientFactory
) -> None:
    group = await make_group(db_session, "Own group", [trainer])
    trainer_client = await make_client(trainer)
    before = (await trainer_client.get(f"/api/v1/groups/{group.id}")).json()

    response = await trainer_client.patch(
        f"/api/v1/groups/{group.id}",
        json={
            "schedule_slots": [
                {"weekday": 2, "start_time": "19:00", "duration_minutes": 60},
                {"weekday": 2, "start_time": "19:00", "duration_minutes": 120},
            ]
        },
    )
    assert response.status_code == 400
    assert (await trainer_client.get(f"/api/v1/groups/{group.id}")).json() == before
