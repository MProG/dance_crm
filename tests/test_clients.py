import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from dance_crm.models import Client, ClientGroup, Group

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PREV_MIGRATION_REV = "832ac5466e3f"


async def make_group(session: AsyncSession, name: str = "G1") -> Group:
    group = Group(name=name, default_duration_minutes=60)
    session.add(group)
    await session.commit()
    return group


def make_client(full_name: str = "Maria Ivanova", status: str = "active") -> Client:
    return Client(full_name=full_name, status=status)


async def test_client_defaults_and_negative_balance(
    db_session: AsyncSession,
) -> None:
    client = make_client()
    db_session.add(client)
    await db_session.commit()
    await db_session.refresh(client)

    assert client.status == "active"
    assert client.balance_minutes == 0
    assert client.phone is None
    assert client.contact_info is None
    assert client.groups == []
    assert client.created_at is not None
    assert client.updated_at is not None

    client.balance_minutes = -120
    await db_session.commit()
    assert client.balance_minutes == -120


async def test_client_group_m2m_links(db_session: AsyncSession) -> None:
    group_a = await make_group(db_session, "A")
    group_b = await make_group(db_session, "B")
    client = make_client()
    db_session.add(client)
    await db_session.flush()
    db_session.add_all(
        [
            ClientGroup(group_id=group_a.id, client_id=client.id),
            ClientGroup(group_id=group_b.id, client_id=client.id),
        ]
    )
    client_id = client.id
    await db_session.commit()

    loaded = (
        await db_session.execute(select(Client).where(Client.id == client_id))
    ).scalar_one()
    assert [g.name for g in loaded.groups] == ["A", "B"]


async def test_client_group_composite_pk_and_fks(
    db_session: AsyncSession,
) -> None:
    group = await make_group(db_session)
    client = make_client()
    db_session.add(client)
    await db_session.flush()
    group_id, client_id = group.id, client.id
    db_session.add(ClientGroup(group_id=group_id, client_id=client_id))
    await db_session.commit()

    db_session.add(ClientGroup(group_id=group_id, client_id=client_id))
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()

    for bad_group_id, bad_client_id in [
        (999999, client_id),
        (group_id, 999999),
    ]:
        db_session.add(ClientGroup(group_id=bad_group_id, client_id=bad_client_id))
        with pytest.raises(IntegrityError):
            await db_session.commit()
        await db_session.rollback()


@pytest.mark.parametrize("delete_target", ["group", "client"])
async def test_client_group_cascade_deletes_only_links(
    db_session: AsyncSession, delete_target: str
) -> None:
    group = await make_group(db_session)
    client = make_client()
    other_client = make_client("Other Client")
    db_session.add_all([client, other_client])
    await db_session.flush()
    db_session.add_all(
        [
            ClientGroup(group_id=group.id, client_id=client.id),
            ClientGroup(group_id=group.id, client_id=other_client.id),
        ]
    )
    await db_session.commit()
    group_id, client_id, other_client_id = (
        group.id,
        client.id,
        other_client.id,
    )

    if delete_target == "group":
        await db_session.execute(
            text("DELETE FROM groups WHERE id = :id"), {"id": group_id}
        )
    else:
        await db_session.execute(
            text("DELETE FROM clients WHERE id = :id"), {"id": client_id}
        )
    await db_session.commit()

    links = (
        await db_session.execute(text("SELECT client_id FROM client_groups"))
    ).all()
    if delete_target == "group":
        assert links == []
        assert await db_session.get(Client, client_id) is not None
        assert await db_session.get(Client, other_client_id) is not None
    else:
        assert links == [(other_client_id,)]
        assert await db_session.get(Client, other_client_id) is not None


@pytest.mark.parametrize(
    ("status", "full_name", "valid"),
    [
        ("deleted", "Maria Ivanova", False),
        ("", "Maria Ivanova", False),
        ("active", "", False),
        ("active", "   ", False),
        ("inactive", "  Maria  ", True),
    ],
)
async def test_client_check_constraints(
    db_session: AsyncSession, status: str, full_name: str, valid: bool
) -> None:
    db_session.add(make_client(full_name=full_name, status=status))

    if valid:
        await db_session.commit()
    else:
        with pytest.raises(IntegrityError):
            await db_session.commit()
        await db_session.rollback()


async def test_client_indexes_exist(db_session: AsyncSession) -> None:
    conn = await db_session.connection()
    rows = (await conn.exec_driver_sql("PRAGMA index_list('clients')")).all()
    index_names = {row[1] for row in rows}
    assert "ix_clients_status_name_id" in index_names

    link_rows = (await conn.exec_driver_sql("PRAGMA index_list('client_groups')")).all()
    link_indexes = {row[1] for row in link_rows}
    assert "ix_client_groups_client_group" in link_indexes


def run_alembic(db_path: Path, *args: str) -> None:
    env = {**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db_path}"}
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        check=False,
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if result.returncode != 0:
        raise AssertionError(
            f"alembic {args} failed:\n{result.stdout}\n{result.stderr}"
        )


def table_names(conn: sqlite3.Connection) -> set[str]:
    return {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }


def insert_raw_client(
    conn: sqlite3.Connection, status: str = "active", full_name: str = "Maria"
) -> int:
    conn.execute(
        "INSERT INTO clients "
        "(full_name, status, balance_minutes, created_at, updated_at) "
        "VALUES (?, ?, 0, '2026-01-01 00:00:00', '2026-01-01 00:00:00')",
        (full_name, status),
    )
    row = conn.execute("SELECT last_insert_rowid()").fetchone()
    assert row is not None
    return row[0]


def test_clients_migration_upgrade_downgrade(tmp_path: Path) -> None:
    db_path = tmp_path / "migration.db"
    run_alembic(db_path, "upgrade", "head")

    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute(
            "INSERT INTO groups "
            "(name, default_duration_minutes, created_at, updated_at) "
            "VALUES ('G1', 60, '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
        )
        group_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        client_id = insert_raw_client(conn)
        conn.commit()

        columns = {r[1] for r in conn.execute("PRAGMA table_info(clients)").fetchall()}
        assert "main_group_id" not in columns

        fk_rows = conn.execute("PRAGMA foreign_key_list(client_groups)").fetchall()
        assert {(r[2], r[6]) for r in fk_rows} == {
            ("groups", "CASCADE"),
            ("clients", "CASCADE"),
        }

        conn.execute(
            "INSERT INTO client_groups (group_id, client_id, created_at) "
            "VALUES (?, ?, '2026-01-01 00:00:00')",
            (group_id, client_id),
        )
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO client_groups (group_id, client_id, created_at) "
                "VALUES (?, ?, '2026-01-01 00:00:00')",
                (group_id, client_id),
            )
        conn.rollback()

        conn.execute("DELETE FROM groups WHERE id = ?", (group_id,))
        conn.commit()
        assert conn.execute("SELECT COUNT(*) FROM client_groups").fetchone() == (0,)
        assert conn.execute("SELECT COUNT(*) FROM clients").fetchone() == (1,)

        for bad_status, bad_name in [
            ("deleted", "Maria"),
            ("active", "   "),
        ]:
            with pytest.raises(sqlite3.IntegrityError):
                insert_raw_client(conn, bad_status, bad_name)
            conn.rollback()

        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()

    run_alembic(db_path, "downgrade", PREV_MIGRATION_REV)
    with sqlite3.connect(db_path) as conn:
        names = table_names(conn)
        assert "clients" not in names
        assert "client_groups" not in names
        assert conn.execute("SELECT COUNT(*) FROM groups").fetchone() == (0,)

        conn.execute(
            "INSERT INTO groups "
            "(name, default_duration_minutes, created_at, updated_at) "
            "VALUES ('G2', 60, '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
        )
        conn.commit()

    run_alembic(db_path, "upgrade", "head")
    with sqlite3.connect(db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM groups").fetchone() == (1,)
        names = table_names(conn)
        assert "clients" in names
        assert "client_groups" in names
