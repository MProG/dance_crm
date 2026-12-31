from collections.abc import AsyncGenerator, Awaitable, Callable

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from dance_crm.config import get_settings
from dance_crm.main import app
from dance_crm.models import Tariff, User
from dance_crm.security import SESSION_COOKIE_NAME, create_session

ClientFactory = Callable[[User], Awaitable[AsyncClient]]
URL = "/api/v1/tariffs"
PAYLOAD = {
    "name": "Новый тариф",
    "minutes": 240,
    "price_minor": 9000,
    "validity_days": 14,
}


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


async def seed_tariff(session: AsyncSession) -> Tariff:
    tariff = Tariff(
        name="Исходный",
        minutes=480,
        price_minor=12000,
        validity_days=28,
        description=None,
    )
    session.add(tariff)
    await session.commit()
    await session.refresh(tariff)
    return tariff


async def read_tariff(session: AsyncSession, tariff_id: int) -> Tariff | None:
    return await session.scalar(
        select(Tariff)
        .where(Tariff.id == tariff_id)
        .execution_options(populate_existing=True)
    )


async def test_guest_cannot_access_tariff_endpoints(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    tariff = await seed_tariff(db_session)
    responses = [
        await client.get(URL),
        await client.post(URL, json=PAYLOAD),
        await client.get(f"{URL}/{tariff.id}"),
        await client.patch(f"{URL}/{tariff.id}", json={"price_minor": 999}),
    ]
    for response in responses:
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "AUTH_REQUIRED"

    stored = await read_tariff(db_session, tariff.id)
    assert stored is not None and stored.price_minor == 12000


async def test_trainer_cannot_access_tariff_endpoints(
    trainer: User, make_client: ClientFactory, db_session: AsyncSession
) -> None:
    tariff = await seed_tariff(db_session)
    trainer_api = await make_client(trainer)
    responses = [
        await trainer_api.get(URL),
        await trainer_api.post(URL, json=PAYLOAD),
        await trainer_api.get(f"{URL}/{tariff.id}"),
        await trainer_api.patch(f"{URL}/{tariff.id}", json={"price_minor": 999}),
        await trainer_api.get(f"{URL}/999999"),
        await trainer_api.patch(f"{URL}/999999", json={"price_minor": 999}),
    ]
    for response in responses:
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "FORBIDDEN"

    stored = await read_tariff(db_session, tariff.id)
    assert stored is not None and stored.price_minor == 12000
    assert len((await db_session.scalars(select(Tariff))).all()) == 1


async def test_manager_retains_access_to_all_tariff_endpoints(
    manager: User, make_client: ClientFactory
) -> None:
    manager_api = await make_client(manager)
    empty_list = await manager_api.get(URL)
    assert empty_list.status_code == 200
    assert empty_list.json() == {"items": []}

    created = await manager_api.post(URL, json=PAYLOAD)
    assert created.status_code == 201
    body = created.json()
    assert body["currency"] == get_settings().currency

    fetched = await manager_api.get(f"{URL}/{body['id']}")
    assert fetched.status_code == 200
    assert fetched.json() == body

    updated = await manager_api.patch(
        f"{URL}/{body['id']}", json={"price_minor": 13500}
    )
    assert updated.status_code == 200
    assert updated.json()["price_minor"] == 13500
    assert (await manager_api.get(f"{URL}/{body['id']}")).json()["price_minor"] == 13500
