import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from dance_crm.models import Client, Group, User


async def make_group(
    session: AsyncSession, name: str, trainers: list[User] | None = None
) -> Group:
    group = Group(name=name, default_duration_minutes=60, trainers=trainers or [])
    session.add(group)
    await session.commit()
    return group


async def make_client(
    session: AsyncSession,
    name: str,
    groups: list[Group] | None = None,
    status: str = "active",
    phone: str | None = "+375290000001",
    contact_info: str | None = None,
) -> Client:
    client = Client(
        full_name=name,
        phone=phone,
        contact_info=contact_info,
        status=status,
        groups=groups or [],
    )
    session.add(client)
    await session.commit()
    return client


@pytest.mark.asyncio
async def test_list_clients_empty_and_item_fields(
    manager_client: AsyncClient, db_session: AsyncSession
) -> None:
    empty = await manager_client.get("/api/v1/clients")
    assert empty.status_code == 200
    assert empty.json() == {"items": [], "total": 0, "limit": 20, "offset": 0}

    created = await make_client(
        db_session, "Мария Иванова", phone="+375291112233", contact_info="мама"
    )
    body = (await manager_client.get("/api/v1/clients")).json()
    assert body["total"] == 1
    assert set(body["items"][0].keys()) == {
        "id",
        "full_name",
        "phone",
        "contact_info",
        "status",
        "balance_minutes",
        "groups",
    }
    assert body["items"][0]["contact_info"] == "мама"
    assert body["items"][0]["id"] == created.id


@pytest.mark.asyncio
async def test_list_clients_sorting_and_pagination(
    manager_client: AsyncClient, db_session: AsyncSession
) -> None:
    same_a = await make_client(db_session, "Анна Иванова")
    same_b = await make_client(db_session, "Анна Иванова")
    sorted_ids = sorted([same_a.id, same_b.id])
    await make_client(db_session, "Борис Петров")
    await make_client(db_session, "Яна Сидорова")
    alex = await make_client(db_session, "Алексей Смирнов")

    response = await manager_client.get(
        "/api/v1/clients", params={"limit": 2, "offset": 1}
    )
    body = response.json()
    assert (body["total"], body["limit"], body["offset"]) == (5, 2, 1)
    assert [i["id"] for i in body["items"]] == sorted_ids

    first_page = await manager_client.get(
        "/api/v1/clients", params={"limit": 1, "offset": 0}
    )
    assert [i["id"] for i in first_page.json()["items"]] == [alex.id]


@pytest.mark.asyncio
async def test_list_clients_search_prefix_cyrillic(
    manager_client: AsyncClient, db_session: AsyncSession
) -> None:
    maria = await make_client(db_session, "Мария Иванова")
    marina = await make_client(db_session, "Иванова Марина")
    await make_client(db_session, "Тамара Котова")
    hyphen = await make_client(db_session, "Петрова-Сидорова Ольга")

    by_part = await manager_client.get("/api/v1/clients", params={"query": "мар"})
    assert {i["id"] for i in by_part.json()["items"]} == {maria.id, marina.id}

    both_orders = await manager_client.get(
        "/api/v1/clients", params={"query": "ИВА МАР"}
    )
    assert {i["id"] for i in both_orders.json()["items"]} == {maria.id, marina.id}

    exact_words = await manager_client.get(
        "/api/v1/clients", params={"query": "ИВАНОВА МАРИЯ"}
    )
    assert [i["id"] for i in exact_words.json()["items"]] == [maria.id]

    by_hyphen = await manager_client.get("/api/v1/clients", params={"query": "сидор"})
    assert [i["id"] for i in by_hyphen.json()["items"]] == [hyphen.id]


@pytest.mark.asyncio
async def test_list_clients_search_ignores_phone_contacts_and_blank(
    manager_client: AsyncClient, db_session: AsyncSession
) -> None:
    await make_client(
        db_session,
        "Пётр Смирнов",
        phone="+375291112233",
        contact_info="Мама Мария +375299999999",
    )
    for query in ("29111", "9999999", "мама", "мария"):
        response = await manager_client.get("/api/v1/clients", params={"query": query})
        assert response.json()["total"] == 0

    blank = await manager_client.get("/api/v1/clients", params={"query": "   "})
    assert blank.json()["total"] == 1


@pytest.mark.asyncio
async def test_list_clients_search_pagination_total(
    manager_client: AsyncClient, db_session: AsyncSession
) -> None:
    await make_client(db_session, "Мария А")
    await make_client(db_session, "Тамара Б")
    await make_client(db_session, "Мария В")
    await make_client(db_session, "Мария Г")

    response = await manager_client.get(
        "/api/v1/clients", params={"query": "мария", "limit": 2, "offset": 1}
    )
    body = response.json()
    assert body["total"] == 3
    assert [item["full_name"] for item in body["items"]] == [
        "Мария В",
        "Мария Г",
    ]


@pytest.mark.asyncio
async def test_list_clients_status_filter(
    manager_client: AsyncClient, db_session: AsyncSession
) -> None:
    await make_client(db_session, "Активный", status="active")
    inactive = await make_client(db_session, "Неактивный", status="inactive")

    assert (await manager_client.get("/api/v1/clients")).json()["total"] == 2
    inactive_res = await manager_client.get(
        "/api/v1/clients", params={"status": "inactive"}
    )
    assert [i["id"] for i in inactive_res.json()["items"]] == [inactive.id]


@pytest.mark.asyncio
async def test_list_clients_group_filter_and_all_groups(
    manager_client: AsyncClient, db_session: AsyncSession
) -> None:
    first = await make_group(db_session, "G1")
    second = await make_group(db_session, "G2")
    both = await make_client(db_session, "В двух группах", groups=[second, first])
    await make_client(db_session, "Только G2", groups=[second])
    await make_client(db_session, "Без групп")

    response = await manager_client.get(
        "/api/v1/clients", params={"group_id": first.id}
    )
    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["id"] == both.id
    assert [g["id"] for g in body["items"][0]["groups"]] == [first.id, second.id]

    missing = await manager_client.get("/api/v1/clients", params={"group_id": 999999})
    assert missing.status_code == 200
    assert missing.json()["items"] == [] and missing.json()["total"] == 0


@pytest.mark.asyncio
async def test_list_clients_combined_filters(
    manager_client: AsyncClient, db_session: AsyncSession
) -> None:
    group = await make_group(db_session, "G1")
    other = await make_group(db_session, "G2")
    target = await make_client(
        db_session, "Мария Иванова", groups=[group], status="active"
    )
    await make_client(db_session, "Мария Иванова", groups=[group], status="inactive")
    await make_client(db_session, "Мария Иванова", groups=[other], status="active")

    response = await manager_client.get(
        "/api/v1/clients",
        params={"query": "мар", "status": "active", "group_id": group.id},
    )
    assert [i["id"] for i in response.json()["items"]] == [target.id]


@pytest.mark.asyncio
async def test_list_clients_trainer_scope(
    trainer_client: AsyncClient, db_session: AsyncSession, trainer: User
) -> None:
    g1 = await make_group(db_session, "G1", trainers=[trainer])
    g2 = await make_group(db_session, "G2", trainers=[trainer])
    foreign = await make_group(db_session, "Foreign")
    s1 = await make_client(db_session, "Свой Первый", groups=[g1])
    s2 = await make_client(db_session, "Свой Второй", groups=[g2, foreign])
    await make_client(db_session, "Чужой Ученик", groups=[foreign])
    await make_client(db_session, "Без Группы")

    body = (await trainer_client.get("/api/v1/clients")).json()
    assert body["total"] == 2
    assert {i["id"] for i in body["items"]} == {s1.id, s2.id}
    item_s2 = next(i for i in body["items"] if i["id"] == s2.id)
    assert [g["id"] for g in item_s2["groups"]] == sorted([g2.id, foreign.id])


@pytest.mark.asyncio
async def test_list_clients_trainer_group_filter_permissions(
    trainer_client: AsyncClient, db_session: AsyncSession, trainer: User
) -> None:
    own = await make_group(db_session, "Own", trainers=[trainer])
    foreign = await make_group(db_session, "Foreign")
    own_client = await make_client(db_session, "Свой", groups=[own])
    shared = await make_client(db_session, "Общий", groups=[own, foreign])

    ok = await trainer_client.get("/api/v1/clients", params={"group_id": own.id})
    assert ok.status_code == 200
    assert {i["id"] for i in ok.json()["items"]} == {own_client.id, shared.id}

    for bad_id in (foreign.id, 999999):
        denied = await trainer_client.get(
            "/api/v1/clients", params={"group_id": bad_id}
        )
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "FORBIDDEN"


@pytest.mark.asyncio
async def test_list_clients_trainer_search_and_status_in_scope(
    trainer_client: AsyncClient, db_session: AsyncSession, trainer: User
) -> None:
    own = await make_group(db_session, "Own", trainers=[trainer])
    foreign = await make_group(db_session, "Foreign")
    active_own = await make_client(db_session, "Мария Своя", groups=[own])
    inactive_own = await make_client(
        db_session, "Мария Неактивная", groups=[own], status="inactive"
    )
    await make_client(db_session, "Мария Чужая", groups=[foreign])

    found = await trainer_client.get("/api/v1/clients", params={"query": "мар"})
    assert found.json()["total"] == 2
    assert {i["id"] for i in found.json()["items"]} == {
        active_own.id,
        inactive_own.id,
    }

    inactive = await trainer_client.get(
        "/api/v1/clients", params={"status": "inactive"}
    )
    assert [i["id"] for i in inactive.json()["items"]] == [inactive_own.id]


@pytest.mark.asyncio
async def test_list_clients_guest_unauthorized(client: AsyncClient) -> None:
    response = await client.get("/api/v1/clients")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTH_REQUIRED"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "params",
    [
        {"status": "deleted"},
        {"limit": 0},
        {"limit": 101},
        {"offset": -1},
        {"group_id": 0},
    ],
)
async def test_list_clients_invalid_params(
    manager_client: AsyncClient, params: dict[str, object]
) -> None:
    response = await manager_client.get("/api/v1/clients", params=params)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
