"""switch group duration to minutes

Revision ID: 923545990cfd
Revises: cab00feeb6f6
Create Date: 2026-12-29 15:29:47.764713

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "923545990cfd"
down_revision: str | Sequence[str] | None = "cab00feeb6f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table("groups") as batch_op:
        batch_op.drop_constraint("ck_groups_duration", type_="check")
        batch_op.alter_column(
            "default_duration_hours",
            new_column_name="default_duration_minutes",
            existing_type=sa.Integer(),
            existing_nullable=False,
        )

    op.execute(
        "UPDATE groups SET default_duration_minutes = default_duration_minutes * 60"
    )

    with op.batch_alter_table("groups") as batch_op:
        batch_op.create_check_constraint(
            "ck_groups_duration", "default_duration_minutes IN (60, 120)"
        )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("groups") as batch_op:
        batch_op.drop_constraint("ck_groups_duration", type_="check")
        batch_op.alter_column(
            "default_duration_minutes",
            new_column_name="default_duration_hours",
            existing_type=sa.Integer(),
            existing_nullable=False,
        )

    op.execute("UPDATE groups SET default_duration_hours = default_duration_hours / 60")

    with op.batch_alter_table("groups") as batch_op:
        batch_op.create_check_constraint(
            "ck_groups_duration", "default_duration_hours IN (1, 2)"
        )
