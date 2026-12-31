from typing import Any

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from dance_crm.config import get_settings
from dance_crm.models import Tariff

URL = "/api/v1/tariffs"


def tariff_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "name": "Стандартный 8 часов",
        "minutes": 480,
        "price_minor": 12000,
        "validity_days": 28,
        "description": "Базовый тариф",
    }
    payload.update(overrides)
    return payload


async def create_tariff(client: AsyncClient, **overrides: Any) -> dict[str, Any]:
    response = await client.post(URL, json=tariff_payload(**overrides))
    assert response.status_code == 201
    return response.json()


async def count_tariffs(session: AsyncSession) -> int:
    return await session.scalar(select(func.count()).select_from(Tariff)) or 0


def assert_validation_error(response: Response) -> None:
    assert response.status_code == 400
    body = response.json()["error"]
    assert body["code"] == "VALIDATION_ERROR"
    assert body["details"]["errors"]


async def test_create_tariff_returns_201_with_settings_currency(
    manager_client: AsyncClient, db_session: AsyncSession
) -> None:
    body = await create_tariff(
        manager_client, price_minor=12000, description="Скидка", currency="USD"
    )
    assert set(body) == {
        "id",
        "name",
        "minutes",
        "price_minor",
        "currency",
        "validity_days",
        "description",
    }
    assert body["price_minor"] == 12000
    assert type(body["price_minor"]) is int
    assert type(body["minutes"]) is int
    assert type(body["validity_days"]) is int
    assert body["currency"] == get_settings().currency
    assert body["description"] == "Скидка"
    assert await count_tariffs(db_session) == 1


@pytest.mark.parametrize(
    ("description_value", "expected"),
    [("omit", None), (None, None), ("Промо", "Промо")],
)
async def test_create_tariff_nullable_description(
    manager_client: AsyncClient, description_value: object, expected: str | None
) -> None:
    payload = tariff_payload()
    if description_value == "omit":
        payload.pop("description")
    else:
        payload["description"] = description_value
    response = await manager_client.post(URL, json=payload)
    assert response.status_code == 201
    assert response.json()["description"] == expected


@pytest.mark.parametrize(
    ("minutes", "price_minor", "validity_days"),
    [(60, 0, 1), (60000, 1_000_000_000, 3650)],
)
async def test_create_tariff_accepts_boundaries(
    manager_client: AsyncClient,
    minutes: int,
    price_minor: int,
    validity_days: int,
) -> None:
    body = await create_tariff(
        manager_client,
        minutes=minutes,
        price_minor=price_minor,
        validity_days=validity_days,
    )
    assert (body["minutes"], body["price_minor"], body["validity_days"]) == (
        minutes,
        price_minor,
        validity_days,
    )


async def test_list_tariffs_empty_and_sorted(manager_client: AsyncClient) -> None:
    empty = await manager_client.get(URL)
    assert empty.status_code == 200
    assert empty.json() == {"items": []}

    ids: dict[str, int] = {}
    duplicates: list[int] = []
    for name in ("Базовый", "Базовый", "Абонемент", "Zumba", "Alpha"):
        created = await create_tariff(manager_client, name=name)
        if name == "Базовый":
            duplicates.append(created["id"])
        ids[name] = created["id"]

    response = await manager_client.get(URL)
    assert response.status_code == 200
    pairs = [(t["name"], t["id"]) for t in response.json()["items"]]
    assert pairs == [
        ("Alpha", ids["Alpha"]),
        ("Zumba", ids["Zumba"]),
        ("Абонемент", ids["Абонемент"]),
        ("Базовый", duplicates[0]),
        ("Базовый", duplicates[1]),
    ]


@pytest.mark.parametrize(
    "overrides",
    [
        {"minutes": 0},
        {"minutes": 59},
        {"minutes": 60001},
        {"price_minor": -1},
        {"price_minor": 1_000_000_001},
        {"validity_days": 0},
        {"validity_days": -1},
        {"validity_days": 3651},
        {"name": ""},
        {"name": "   "},
        {"name": "\t\n"},
        {"name": "x" * 256},
        {"price_minor": 100.5},
        {"minutes": "abc"},
    ],
)
async def test_create_tariff_rejects_invalid_values(
    manager_client: AsyncClient,
    db_session: AsyncSession,
    overrides: dict[str, Any],
) -> None:
    response = await manager_client.post(URL, json=tariff_payload(**overrides))
    assert_validation_error(response)
    assert await count_tariffs(db_session) == 0


@pytest.mark.parametrize("field", ["name", "minutes", "price_minor", "validity_days"])
@pytest.mark.parametrize("mode", ["missing", "null"])
async def test_create_tariff_rejects_missing_or_null_required(
    manager_client: AsyncClient,
    db_session: AsyncSession,
    field: str,
    mode: str,
) -> None:
    payload = tariff_payload()
    if mode == "missing":
        payload.pop(field)
    else:
        payload[field] = None
    response = await manager_client.post(URL, json=payload)
    assert_validation_error(response)
    assert await count_tariffs(db_session) == 0


async def test_get_tariff_by_id(manager_client: AsyncClient) -> None:
    created = await create_tariff(manager_client)
    response = await manager_client.get(f"{URL}/{created['id']}")
    assert response.status_code == 200
    assert response.json() == created

    missing = await manager_client.get(f"{URL}/999999")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "NOT_FOUND"
    assert_validation_error(await manager_client.get(f"{URL}/0"))


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("name", "Новое название"),
        ("minutes", 600),
        ("price_minor", 15000),
        ("validity_days", 30),
        ("price_minor", 0),
        ("minutes", 60),
    ],
)
async def test_patch_tariff_updates_single_field(
    manager_client: AsyncClient, field: str, value: object
) -> None:
    created = await create_tariff(manager_client)
    url = f"{URL}/{created['id']}"
    response = await manager_client.patch(url, json={field: value})
    assert response.status_code == 200
    expected = {**created, field: value}
    assert response.json() == expected
    assert (await manager_client.get(url)).json() == expected


async def test_patch_tariff_description_null(manager_client: AsyncClient) -> None:
    created = await create_tariff(manager_client)
    url = f"{URL}/{created['id']}"
    response = await manager_client.patch(url, json={"description": None})
    assert response.status_code == 200
    assert response.json()["description"] is None
    assert (await manager_client.get(url)).json()["description"] is None

    restored = await manager_client.patch(url, json={"description": "Новый текст"})
    assert restored.status_code == 200
    assert restored.json()["description"] == "Новый текст"


@pytest.mark.parametrize(
    ("patch", "code"),
    [
        ({}, "BAD_REQUEST"),
        ({"unknown": 1}, "BAD_REQUEST"),
        ({"name": None}, "VALIDATION_ERROR"),
        ({"minutes": None}, "VALIDATION_ERROR"),
        ({"price_minor": None}, "VALIDATION_ERROR"),
        ({"validity_days": None}, "VALIDATION_ERROR"),
    ],
)
async def test_patch_tariff_rejects_empty_and_null_fields(
    manager_client: AsyncClient, patch: dict[str, Any], code: str
) -> None:
    created = await create_tariff(manager_client)
    url = f"{URL}/{created['id']}"
    response = await manager_client.patch(url, json=patch)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == code
    assert (await manager_client.get(url)).json() == created


@pytest.mark.parametrize(
    "patch",
    [
        {"minutes": 0},
        {"price_minor": -1},
        {"validity_days": 3651},
        {"name": "  "},
        {"name": "Другое имя", "price_minor": -1},
    ],
)
async def test_patch_tariff_invalid_values_are_atomic(
    manager_client: AsyncClient, patch: dict[str, Any]
) -> None:
    created = await create_tariff(manager_client)
    url = f"{URL}/{created['id']}"
    response = await manager_client.patch(url, json=patch)
    assert_validation_error(response)
    assert (await manager_client.get(url)).json() == created


async def test_patch_tariff_not_found(manager_client: AsyncClient) -> None:
    response = await manager_client.patch(f"{URL}/999999", json={"name": "Новое"})
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"
    empty = await manager_client.patch(f"{URL}/999999", json={})
    assert empty.status_code == 404


async def test_delete_tariff_is_not_allowed(manager_client: AsyncClient) -> None:
    created = await create_tariff(manager_client)
    response = await manager_client.delete(f"{URL}/{created['id']}")
    assert response.status_code == 405
    assert response.json()["error"]["code"] == "METHOD_NOT_ALLOWED"
    collection = await manager_client.delete(URL)
    assert collection.status_code == 405
    assert (await manager_client.get(f"{URL}/{created['id']}")).json() == created
