from collections.abc import AsyncGenerator, Awaitable, Callable

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from dance_crm.main import app
from dance_crm.models import Client, ClientGroup, Group, User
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
    groups: list[Group] | None = None,
    status: str = "active",
    balance: int = 0,
) -> Client:
    client = Client(
        full_name=full_name,
        groups=groups or [],
        status=status,
        balance_minutes=balance,
    )
    session.add(client)
    await session.commit()
    return client


async def count_links(session: AsyncSession) -> int:
    return (await session.scalar(select(func.count()).select_from(ClientGroup))) or 0


@pytest.mark.asyncio
@pytest.mark.parametrize("client_kind", ["two_groups", "groupless", "inactive"])
async def test_manager_gets_any_client_card(
    db_session: AsyncSession,
    manager: User,
    make_client: ClientFactory,
    client_kind: str,
) -> None:
    first = await make_group(db_session, "Alpha")
    second = await make_group(db_session, "Beta")
    groups = [] if client_kind == "groupless" else [second, first]
    status_value = "inactive" if client_kind == "inactive" else "active"
    client_row = await make_client_row(
        db_session, "Мария Иванова", groups, status=status_value, balance=360
    )
    ac = await make_client(manager)

    response = await ac.get(f"/api/v1/clients/{client_row.id}")
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {
        "id",
        "full_name",
        "phone",
        "contact_info",
        "status",
        "balance_minutes",
        "groups",
        "active_subscription",
        "recent_attendances",
    }
    assert body["id"] == client_row.id
    assert body["full_name"] == "Мария Иванова"
    assert body["status"] == status_value
    assert body["balance_minutes"] == 360
    assert body["groups"] == [
        {"id": group.id, "name": group.name}
        for group in sorted(groups, key=lambda g: g.id)
    ]
    assert body["active_subscription"] is None
    assert body["recent_attendances"] == []


@pytest.mark.asyncio
async def test_trainer_gets_student_of_own_group_with_all_groups(
    db_session: AsyncSession,
    trainer: User,
    make_client: ClientFactory,
) -> None:
    own = await make_group(db_session, "Own", [trainer])
    other = await make_group(db_session, "Other")
    student = await make_client_row(
        db_session, "Общий Ученик", [other, own], status="inactive"
    )
    ac = await make_client(trainer)

    response = await ac.get(f"/api/v1/clients/{student.id}")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "inactive"
    assert body["groups"] == [
        {"id": g.id, "name": g.name} for g in sorted([own, other], key=lambda g: g.id)
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("client_kind", ["foreign_only", "groupless"])
async def test_trainer_gets_403_for_foreign_or_groupless_client(
    db_session: AsyncSession,
    trainer: User,
    make_client: ClientFactory,
    client_kind: str,
) -> None:
    foreign_group = await make_group(db_session, "Foreign")
    groups = [foreign_group] if client_kind == "foreign_only" else []
    client_row = await make_client_row(db_session, "Чужой", groups)
    ac = await make_client(trainer)

    response = await ac.get(f"/api/v1/clients/{client_row.id}")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"


@pytest.mark.asyncio
async def test_get_client_not_found_invalid_id_and_guest(
    client: AsyncClient,
    db_session: AsyncSession,
    manager: User,
    trainer: User,
    make_client: ClientFactory,
) -> None:
    manager_ac = await make_client(manager)
    trainer_ac = await make_client(trainer)

    for ac in (manager_ac, trainer_ac):
        missing = await ac.get("/api/v1/clients/999999")
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "NOT_FOUND"

    bad_id = await manager_ac.get("/api/v1/clients/0")
    assert bad_id.status_code == 400
    assert bad_id.json()["error"]["code"] == "VALIDATION_ERROR"

    guest = await client.get("/api/v1/clients/1")
    assert guest.status_code == 401
    assert guest.json()["error"]["code"] == "AUTH_REQUIRED"


@pytest.mark.asyncio
async def test_manager_unlinks_from_one_group_only(
    db_session: AsyncSession, manager: User, make_client: ClientFactory
) -> None:
    first = await make_group(db_session, "First")
    second = await make_group(db_session, "Second")
    client_row = await make_client_row(
        db_session, "Две группы", [first, second], balance=120
    )
    ac = await make_client(manager)

    response = await ac.delete(f"/api/v1/groups/{first.id}/clients/{client_row.id}")
    assert response.status_code == 204
    assert response.content == b""

    await db_session.refresh(client_row, attribute_names=["groups"])
    assert [g.id for g in client_row.groups] == [second.id]
    assert client_row.balance_minutes == 120
    assert await count_links(db_session) == 1

    card = await ac.get(f"/api/v1/clients/{client_row.id}")
    assert card.status_code == 200
    assert card.json()["groups"] == [{"id": second.id, "name": "Second"}]


@pytest.mark.asyncio
async def test_unlink_last_group_keeps_client_and_second_delete_is_404(
    db_session: AsyncSession, manager: User, make_client: ClientFactory
) -> None:
    group = await make_group(db_session, "Only")
    client_row = await make_client_row(db_session, "Последняя связь", [group])
    ac = await make_client(manager)

    response = await ac.delete(f"/api/v1/groups/{group.id}/clients/{client_row.id}")
    assert response.status_code == 204
    assert await db_session.get(Client, client_row.id) is not None
    assert await count_links(db_session) == 0

    card = await ac.get(f"/api/v1/clients/{client_row.id}")
    assert card.status_code == 200
    assert card.json()["groups"] == []
    assert card.json()["status"] == "active"

    repeated = await ac.delete(f"/api/v1/groups/{group.id}/clients/{client_row.id}")
    assert repeated.status_code == 404
    assert repeated.json()["error"]["code"] == "NOT_FOUND"
    assert await db_session.get(Client, client_row.id) is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("missing", ["group", "client"])
async def test_manager_delete_missing_group_or_client_returns_404(
    db_session: AsyncSession,
    manager: User,
    make_client: ClientFactory,
    missing: str,
) -> None:
    group = await make_group(db_session, "Existing")
    client_row = await make_client_row(db_session, "Связанный", [group])
    group_id = 999999 if missing == "group" else group.id
    client_id = 999999 if missing == "client" else client_row.id
    ac = await make_client(manager)

    response = await ac.delete(f"/api/v1/groups/{group_id}/clients/{client_id}")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"
    assert await count_links(db_session) == 1


@pytest.mark.asyncio
async def test_trainer_cannot_delete_link_even_in_own_group(
    db_session: AsyncSession, trainer: User, make_client: ClientFactory
) -> None:
    own_group = await make_group(db_session, "Own", [trainer])
    client_row = await make_client_row(db_session, "Свой ученик", [own_group])
    ac = await make_client(trainer)

    for group_id, client_id in [
        (own_group.id, client_row.id),
        (999999, client_row.id),
        (own_group.id, 999999),
    ]:
        response = await ac.delete(f"/api/v1/groups/{group_id}/clients/{client_id}")
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "FORBIDDEN"

    assert await count_links(db_session) == 1
    assert await db_session.get(Client, client_row.id) is not None


@pytest.mark.asyncio
async def test_guest_cannot_delete_link(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    group = await make_group(db_session, "Group")
    client_row = await make_client_row(db_session, "Клиент", [group])

    response = await client.delete(f"/api/v1/groups/{group.id}/clients/{client_row.id}")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTH_REQUIRED"
    assert await count_links(db_session) == 1
