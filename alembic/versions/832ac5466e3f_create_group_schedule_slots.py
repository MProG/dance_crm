"""create group_schedule_slots

Revision ID: 832ac5466e3f
Revises: 923545990cfd
Create Date: 2026-12-29 16:57:59.639764

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "832ac5466e3f"
down_revision: str | Sequence[str] | None = "923545990cfd"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "group_schedule_slots",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("group_id", sa.Integer(), nullable=False),
        sa.Column("weekday", sa.Integer(), nullable=False),
        sa.Column("start_time", sa.Time(), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "duration_minutes IN (60, 120)", name="ck_schedule_slots_duration"
        ),
        sa.CheckConstraint("weekday BETWEEN 1 AND 7", name="ck_schedule_slots_weekday"),
        sa.ForeignKeyConstraint(["group_id"], ["groups.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "group_id",
            "weekday",
            "start_time",
            name="uq_schedule_slots_group_weekday_time",
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("group_schedule_slots")
