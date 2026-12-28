from collections.abc import AsyncGenerator

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from dance_crm.database import Base, get_session
from dance_crm.main import app
from dance_crm.models import User
from dance_crm.security import SESSION_COOKIE_NAME, create_session


@pytest_asyncio.fixture
async def db_engine(tmp_path):
    url = f"sqlite+aiosqlite:///{tmp_path}/test.db"
    engine = create_async_engine(url, echo=False)

    @event.listens_for(engine.sync_engine, "connect")
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    yield engine

    await engine.dispose()


@pytest_asyncio.fixture
async def db_session(db_engine) -> AsyncGenerator[AsyncSession, None]:
    maker = async_sessionmaker(db_engine, expire_on_commit=False)
    async with maker() as session:
        yield session


@pytest_asyncio.fixture
async def client(db_session) -> AsyncGenerator[AsyncClient, None]:
    async def override_get_session() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_session] = override_get_session

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac

    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def manager(db_session: AsyncSession) -> User:
    user = User(
        email="manager@gmail.com",
        username="manager_name",
        password_hash="hashed",
        full_name="Main Manager",
        role="manager",
        is_active=True,
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


@pytest_asyncio.fixture
async def trainer(db_session: AsyncSession) -> User:
    user = User(
        email="trainer@gmail.com",
        username="trainer_name",
        password_hash="hashed",
        full_name="Main Trainer",
        role="trainer",
        is_active=True,
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


@pytest_asyncio.fixture
async def manager_client(
    client: AsyncClient, db_session: AsyncSession, manager: User
) -> AsyncClient:
    token = await create_session(db_session, manager.id)
    client.cookies.set(SESSION_COOKIE_NAME, token)
    return client


@pytest_asyncio.fixture
async def trainer_client(
    client: AsyncClient, db_session: AsyncSession, trainer: User
) -> AsyncClient:
    token = await create_session(db_session, trainer.id)
    client.cookies.set(SESSION_COOKIE_NAME, token)
    return client
