"""create tariffs

Revision ID: 1f7071b661e1
Revises: 891731bce606
Create Date: 2026-12-31 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "1f7071b661e1"
down_revision: str | Sequence[str] | None = "891731bce606"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "tariffs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("minutes", sa.Integer(), nullable=False),
        sa.Column("price_minor", sa.Integer(), nullable=False),
        sa.Column("validity_days", sa.Integer(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("length(trim(name)) > 0", name="ck_tariffs_name"),
        sa.CheckConstraint("minutes BETWEEN 60 AND 60000", name="ck_tariffs_minutes"),
        sa.CheckConstraint(
            "price_minor BETWEEN 0 AND 1000000000", name="ck_tariffs_price"
        ),
        sa.CheckConstraint(
            "validity_days BETWEEN 1 AND 3650", name="ck_tariffs_validity"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_tariffs_name_id", "tariffs", ["name", "id"], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_tariffs_name_id", table_name="tariffs")
    op.drop_table("tariffs")
