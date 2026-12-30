"""create clients and client_groups

Revision ID: 891731bce606
Revises: 832ac5466e3f
Create Date: 2026-12-30 13:59:52.269473

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "891731bce606"
down_revision: str | Sequence[str] | None = "832ac5466e3f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "clients",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("full_name", sa.String(length=255), nullable=False),
        sa.Column("phone", sa.String(length=64), nullable=True),
        sa.Column("contact_info", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("balance_minutes", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("length(trim(full_name)) > 0", name="ck_clients_full_name"),
        sa.CheckConstraint(
            "status IN ('active', 'inactive')", name="ck_clients_status"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_clients_status_name_id",
        "clients",
        ["status", "full_name", "id"],
        unique=False,
    )
    op.create_table(
        "client_groups",
        sa.Column("group_id", sa.Integer(), nullable=False),
        sa.Column("client_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["group_id"], ["groups.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["client_id"], ["clients.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("group_id", "client_id"),
    )
    op.create_index(
        "ix_client_groups_client_group",
        "client_groups",
        ["client_id", "group_id"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_client_groups_client_group", table_name="client_groups")
    op.drop_table("client_groups")
    op.drop_index("ix_clients_status_name_id", table_name="clients")
    op.drop_table("clients")
