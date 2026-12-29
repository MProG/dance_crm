import os
import sqlite3
import subprocess
import sys
from datetime import time
from pathlib import Path

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from dance_crm.models import Group, GroupScheduleSlot

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MINUTES_MIGRATION_REV = "923545990cfd"
LEGACY_HEAD_REV = "cab00feeb6f6"


async def make_group(session: AsyncSession, name: str = "G1") -> Group:
    group = Group(name=name, default_duration_minutes=120)
    session.add(group)
    await session.commit()
    return group


def make_slot(
    group_id: int,
    weekday: int = 1,
    start: time = time(19, 0),
    duration: int = 60,
) -> GroupScheduleSlot:
    return GroupScheduleSlot(
        group_id=group_id,
        weekday=weekday,
        start_time=start,
        duration_minutes=duration,
    )


@pytest.mark.parametrize(
    ("weekday", "valid"), [(1, True), (7, True), (0, False), (8, False)]
)
async def test_slot_weekday_check(
    db_session: AsyncSession, weekday: int, valid: bool
) -> None:
    group = await make_group(db_session)
    db_session.add(make_slot(group.id, weekday=weekday))

    if valid:
        await db_session.commit()
    else:
        with pytest.raises(IntegrityError):
            await db_session.commit()
        await db_session.rollback()


@pytest.mark.parametrize(
    ("duration", "valid"),
    [(60, True), (120, True), (90, False), (30, False), (0, False)],
)
async def test_slot_duration_check(
    db_session: AsyncSession, duration: int, valid: bool
) -> None:
    group = await make_group(db_session)
    db_session.add(make_slot(group.id, duration=duration))

    if valid:
        await db_session.commit()
    else:
        with pytest.raises(IntegrityError):
            await db_session.commit()
        await db_session.rollback()


async def test_slot_unique_and_allowed_variations(db_session: AsyncSession) -> None:
    group_a = await make_group(db_session, "A")
    group_b = await make_group(db_session, "B")
    group_a_id, group_b_id = group_a.id, group_b.id
    db_session.add(make_slot(group_a_id, weekday=1, start=time(19, 0), duration=60))
    await db_session.commit()

    db_session.add(make_slot(group_a_id, weekday=1, start=time(19, 0), duration=120))
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()

    db_session.add_all(
        [
            make_slot(group_b_id, weekday=1, start=time(19, 0), duration=60),
            make_slot(group_a_id, weekday=2, start=time(19, 0), duration=60),
            make_slot(group_a_id, weekday=1, start=time(20, 0), duration=120),
        ]
    )
    await db_session.commit()

    count = await db_session.scalar(select(func.count(GroupScheduleSlot.id)))
    assert count == 4


async def test_slot_foreign_key_rejects_unknown_group(db_session: AsyncSession) -> None:
    db_session.add(make_slot(999999))

    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


async def test_slot_database_cascade_on_group_delete(db_session: AsyncSession) -> None:
    group_a = await make_group(db_session, "A")
    group_b = await make_group(db_session, "B")
    db_session.add_all(
        [
            make_slot(group_a.id, weekday=1),
            make_slot(group_a.id, weekday=2),
            make_slot(group_b.id, weekday=1),
        ]
    )
    await db_session.commit()

    await db_session.execute(
        text("DELETE FROM groups WHERE id = :gid"), {"gid": group_a.id}
    )
    await db_session.commit()

    remaining_groups = list(
        (await db_session.execute(select(GroupScheduleSlot.group_id))).scalars().all()
    )
    assert remaining_groups == [group_b.id]


async def test_group_schedule_slots_order_and_delete_orphan(
    db_session: AsyncSession,
) -> None:
    group = Group(
        name="Ordered",
        default_duration_minutes=120,
        schedule_slots=[
            make_slot(0, weekday=5, start=time(19, 0), duration=120),
            make_slot(0, weekday=2, start=time(19, 0), duration=60),
            make_slot(0, weekday=2, start=time(18, 0), duration=120),
        ],
    )
    db_session.add(group)
    await db_session.commit()

    group_id = group.id
    db_session.expire_all()
    fresh = await db_session.get(Group, group_id)
    assert fresh is not None
    assert [
        (s.weekday, s.start_time, s.duration_minutes) for s in fresh.schedule_slots
    ] == [
        (2, time(18, 0), 120),
        (2, time(19, 0), 60),
        (5, time(19, 0), 120),
    ]

    kept = fresh.schedule_slots[0]
    fresh.schedule_slots = [kept]
    await db_session.commit()

    rows = (await db_session.execute(select(GroupScheduleSlot))).scalars().all()
    assert [(s.weekday, s.start_time) for s in rows] == [(2, time(18, 0))]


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


def insert_raw_slot(
    conn: sqlite3.Connection,
    group_id: int,
    weekday: int = 1,
    start_time: str = "19:00:00",
    duration_minutes: int = 60,
) -> None:
    conn.execute(
        "INSERT INTO group_schedule_slots "
        "(group_id, weekday, start_time, duration_minutes, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, '2026-01-01 00:00:00', '2026-01-01 00:00:00')",
        (group_id, weekday, start_time, duration_minutes),
    )


def table_names(conn: sqlite3.Connection) -> set[str]:
    return {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }


def test_group_schedule_slots_migration_upgrade_downgrade(tmp_path: Path) -> None:
    db_path = tmp_path / "migration.db"
    run_alembic(db_path, "upgrade", LEGACY_HEAD_REV)

    with sqlite3.connect(db_path) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute(
            "INSERT INTO groups "
            "(name, default_duration_hours, created_at, updated_at) "
            "VALUES ('Legacy', 2, '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
        )
        group_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.execute(
            "INSERT INTO users "
            "(username, password_hash, full_name, role, is_active, created_at, updated_at) "
            "VALUES ('tr', 'hash', 'Trainer', 'trainer', 1, "
            "'2026-01-01 00:00:00', '2026-01-01 00:00:00')"
        )
        trainer_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.execute(
            "INSERT INTO group_trainers (group_id, trainer_id, created_at) "
            "VALUES (?, ?, '2026-01-01 00:00:00')",
            (group_id, trainer_id),
        )
        conn.commit()

    run_alembic(db_path, "upgrade", "head")

    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        assert conn.execute(
            "SELECT default_duration_minutes FROM groups WHERE id = ?", (group_id,)
        ).fetchone() == (120,)
        assert conn.execute(
            "SELECT trainer_id FROM group_trainers WHERE group_id = ?", (group_id,)
        ).fetchall() == [(trainer_id,)]

        fk_rows = conn.execute(
            "PRAGMA foreign_key_list(group_schedule_slots)"
        ).fetchall()
        assert [(r[2], r[6]) for r in fk_rows] == [("groups", "CASCADE")]

        insert_raw_slot(conn, group_id, weekday=1, duration_minutes=60)
        conn.commit()

        invalid_cases = [
            (group_id, 0, "19:00:00", 60),
            (group_id, 8, "19:00:00", 60),
            (group_id, 1, "21:00:00", 90),
            (group_id, 1, "19:00:00", 120),
            (999999, 1, "22:00:00", 60),
        ]
        for gid, weekday, start, duration in invalid_cases:
            with pytest.raises(sqlite3.IntegrityError):
                insert_raw_slot(conn, gid, weekday, start, duration)
            conn.rollback()

        insert_raw_slot(
            conn, group_id, weekday=1, start_time="20:00:00", duration_minutes=120
        )
        conn.commit()
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()

    run_alembic(db_path, "downgrade", MINUTES_MIGRATION_REV)
    with sqlite3.connect(db_path) as conn:
        assert "group_schedule_slots" not in table_names(conn)
        assert conn.execute("SELECT COUNT(*) FROM groups").fetchone() == (1,)
        assert conn.execute("SELECT COUNT(*) FROM group_trainers").fetchone() == (1,)

    run_alembic(db_path, "upgrade", "head")
    with sqlite3.connect(db_path) as conn:
        assert "group_schedule_slots" in table_names(conn)
