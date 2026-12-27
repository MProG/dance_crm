import asyncio
import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from typer.testing import CliRunner

from dance_crm.cli import app
from dance_crm.database import Base
from dance_crm.models import User
from dance_crm.security import verify_password

runner = CliRunner()


@pytest.fixture
def maker(tmp_path, monkeypatch) -> async_sessionmaker[AsyncSession]:
    url = f"sqlite+aiosqlite:///{tmp_path}/cli_test.db"
    engine = create_async_engine(url, poolclass=NullPool)

    @event.listens_for(engine.sync_engine, "connect")
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async def init_schema() -> None:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        await engine.dispose()

    asyncio.run(init_schema())
    session_maker = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr("dance_crm.cli.async_session_maker", session_maker)
    return session_maker


async def _fetch_user(
    maker: async_sessionmaker[AsyncSession], username: str
) -> User | None:
    async with maker() as session:
        return await session.scalar(select(User).where(User.username == username))


async def _count_users(maker: async_sessionmaker[AsyncSession]) -> int:
    async with maker() as session:
        total = await session.scalar(select(func.count()).select_from(User))
        assert total is not None
        return total


def fetch_user(maker: async_sessionmaker[AsyncSession], username: str) -> User:
    user = asyncio.run(_fetch_user(maker, username))
    assert user is not None
    return user


def count_users(maker: async_sessionmaker[AsyncSession]) -> int:
    return asyncio.run(_count_users(maker))


@pytest.mark.parametrize("role", ["manager", "trainer"])
def test_create_user_role(maker: async_sessionmaker[AsyncSession], role: str) -> None:
    result = runner.invoke(
        app,
        [
            "create-user",
            "-u",
            f"{role}_1",
            "-p",
            "s3cret-pass",
            "--full-name",
            "Ivan Petrov",
            "-r",
            role,
        ],
        input="\n",
    )

    assert result.exit_code == 0, result.output
    user = fetch_user(maker, f"{role}_1")
    assert user.role == role
    assert user.full_name == "Ivan Petrov"
    assert user.email is None
    assert user.is_active is True
    assert user.password_hash != "s3cret-pass"
    assert verify_password("s3cret-pass", user.password_hash)


def test_create_user_with_email(maker: async_sessionmaker[AsyncSession]) -> None:
    result = runner.invoke(
        app,
        [
            "create-user",
            "--username",
            "manager_1",
            "--password",
            "pass123",
            "--full-name",
            "Anna Ivanova",
            "--role",
            "manager",
            "--email",
            "anna@example.com",
        ],
    )

    assert result.exit_code == 0, result.output
    user = fetch_user(maker, "manager_1")
    assert user.email == "anna@example.com"


def test_duplicate_username_keeps_existing_user(
    maker: async_sessionmaker[AsyncSession],
) -> None:
    first = runner.invoke(
        app,
        [
            "create-user",
            "-u",
            "ivan",
            "-p",
            "first-pass",
            "--full-name",
            "Ivan First",
            "-r",
            "manager",
            "-e",
            "first@example.com",
        ],
    )
    assert first.exit_code == 0, first.output

    duplicate = runner.invoke(
        app,
        [
            "create-user",
            "-u",
            "ivan",
            "-p",
            "other-pass",
            "--full-name",
            "Other Person",
            "-r",
            "trainer",
            "-e",
            "other@example.com",
        ],
    )

    assert duplicate.exit_code != 0
    assert "ivan" in duplicate.output
    assert count_users(maker) == 1
    user = fetch_user(maker, "ivan")
    assert user.full_name == "Ivan First"
    assert user.email == "first@example.com"
    assert user.role == "manager"
    assert verify_password("first-pass", user.password_hash)


def test_duplicate_email_keeps_existing_user(
    maker: async_sessionmaker[AsyncSession],
) -> None:
    first = runner.invoke(
        app,
        [
            "create-user",
            "-u",
            "user_a",
            "-p",
            "pass-a",
            "--full-name",
            "User A",
            "-r",
            "trainer",
            "-e",
            "shared@example.com",
        ],
    )
    assert first.exit_code == 0, first.output

    duplicate = runner.invoke(
        app,
        [
            "create-user",
            "-u",
            "user_b",
            "-p",
            "pass-b",
            "--full-name",
            "User B",
            "-r",
            "manager",
            "-e",
            "shared@example.com",
        ],
    )

    assert duplicate.exit_code != 0
    assert "shared@example.com" in duplicate.output
    assert count_users(maker) == 1
    assert asyncio.run(_fetch_user(maker, "user_b")) is None


def test_module_cli_end_to_end(tmp_path: Path) -> None:
    db_path = tmp_path / "cli_e2e.db"
    database_url = f"sqlite+aiosqlite:///{db_path}"

    async def init_schema() -> None:
        engine = create_async_engine(database_url)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        await engine.dispose()

    asyncio.run(init_schema())

    env = {**os.environ, "DATABASE_URL": database_url}
    base_cmd = [
        sys.executable,
        "-m",
        "dance_crm.cli",
        "create-user",
        "-p",
        "module-pass",
        "--full-name",
        "Module Admin",
        "-r",
        "manager",
    ]

    created = subprocess.run(
        [*base_cmd, "-u", "module_admin", "-e", "module@example.com"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert created.returncode == 0, created.stderr
    assert "module_admin" in created.stdout

    no_email = subprocess.run(
        [*base_cmd, "-u", "no_email_user"],
        input="\n",
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert no_email.returncode == 0, no_email.stderr

    duplicate = subprocess.run(
        [*base_cmd, "-u", "module_admin"],
        input="\n",
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert duplicate.returncode != 0
    assert "module_admin" in (duplicate.stderr + duplicate.stdout)


def test_create_user_interactive_prompts_without_email(
    maker: async_sessionmaker[AsyncSession],
) -> None:
    result = runner.invoke(
        app,
        ["create-user"],
        input="alice\nsecret-pass\nsecret-pass\nAlice Smith\ntrainer\n\n",
    )

    assert result.exit_code == 0, result.output
    user = fetch_user(maker, "alice")
    assert user.full_name == "Alice Smith"
    assert user.role == "trainer"
    assert user.email is None
    assert verify_password("secret-pass", user.password_hash)


def test_deactivate_user_sets_is_active_false(
    maker: async_sessionmaker[AsyncSession],
) -> None:
    created = runner.invoke(
        app,
        [
            "create-user",
            "-u",
            "deact_me",
            "-p",
            "keep-pass",
            "--full-name",
            "Deactivate Me",
            "-r",
            "trainer",
            "-e",
            "deact@example.com",
        ],
    )
    assert created.exit_code == 0, created.output

    result = runner.invoke(app, ["deactivate-user", "-e", "deact@example.com"])

    assert result.exit_code == 0, result.output
    assert count_users(maker) == 1
    user = fetch_user(maker, "deact_me")
    assert user.is_active is False
    assert user.email == "deact@example.com"
    assert user.full_name == "Deactivate Me"
    assert verify_password("keep-pass", user.password_hash)


def test_deactivate_user_unknown_email_keeps_users(
    maker: async_sessionmaker[AsyncSession],
) -> None:
    created = runner.invoke(
        app,
        [
            "create-user",
            "-u",
            "still_active",
            "-p",
            "keep-pass",
            "--full-name",
            "Still Active",
            "-r",
            "manager",
            "-e",
            "active@example.com",
        ],
    )
    assert created.exit_code == 0, created.output

    result = runner.invoke(app, ["deactivate-user", "-e", "missing@example.com"])

    assert result.exit_code != 0
    assert "missing@example.com" in result.output
    assert count_users(maker) == 1
    assert fetch_user(maker, "still_active").is_active is True


def test_deactivate_user_interactive_prompt(
    maker: async_sessionmaker[AsyncSession],
) -> None:
    created = runner.invoke(
        app,
        [
            "create-user",
            "-u",
            "prompt_deact",
            "-p",
            "pass123",
            "--full-name",
            "Prompt User",
            "-r",
            "manager",
            "-e",
            "prompt@example.com",
        ],
    )
    assert created.exit_code == 0, created.output

    result = runner.invoke(app, ["deactivate-user"], input="prompt@example.com\n")

    assert result.exit_code == 0, result.output
    assert fetch_user(maker, "prompt_deact").is_active is False
