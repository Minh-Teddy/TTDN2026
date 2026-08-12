"""Repair schema objects skipped by legacy Alembic revision collisions.

Some databases were stamped past revisions 0017 and 0020 after the old Zalo
migration had already used revision id 0017.  Alembic therefore reports the
database at head even though the message-quota column and notifications table
are absent.  Keep this repair idempotent so it is also safe on databases where
the original migrations ran normally.

Revision ID: 0025
Revises: 0024
Create Date: 2026-07-06
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0025"
down_revision: Union[str, None] = "0024"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _table_names() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _column_names(table_name: str) -> set[str]:
    return {
        column["name"]
        for column in sa.inspect(op.get_bind()).get_columns(table_name)
    }


def _index_names(table_name: str) -> set[str]:
    return {
        index["name"]
        for index in sa.inspect(op.get_bind()).get_indexes(table_name)
        if index.get("name")
    }


def upgrade() -> None:
    tables = _table_names()

    if (
        "pricing_plans" in tables
        and "max_messages_per_month" not in _column_names("pricing_plans")
    ):
        op.add_column(
            "pricing_plans",
            sa.Column("max_messages_per_month", sa.Integer(), nullable=True),
        )

    # Restore the default quotas only where the skipped migration left them
    # empty.  Existing administrator customisations are preserved.
    if "pricing_plans" in tables:
        op.execute(
            sa.text(
                """
                UPDATE pricing_plans
                SET max_messages_per_month = CASE code
                    WHEN 'free' THEN 2000
                    WHEN 'basic' THEN 7000
                    WHEN 'advanced' THEN 20000
                END
                WHERE code IN ('free', 'basic', 'advanced')
                  AND max_messages_per_month IS NULL
                """
            )
        )

    if "customer_notifications" not in tables:
        op.create_table(
            "customer_notifications",
            sa.Column(
                "id", postgresql.UUID(as_uuid=True), primary_key=True
            ),
            sa.Column(
                "customer_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("customers.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("type", sa.String(length=30), nullable=False),
            sa.Column("title", sa.String(length=255), nullable=False),
            sa.Column("body", sa.Text(), nullable=False),
            sa.Column(
                "level",
                sa.String(length=10),
                nullable=False,
                server_default="info",
            ),
            sa.Column("threshold", sa.Integer(), nullable=True),
            sa.Column("period", sa.String(length=7), nullable=True),
            sa.Column(
                "is_read",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            ),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
            ),
            sa.UniqueConstraint(
                "customer_id",
                "type",
                "threshold",
                "period",
                name="uq_customer_notifications_dedup",
            ),
        )

    indexes = _index_names("customer_notifications")
    if "ix_customer_notifications_customer_id" not in indexes:
        op.create_index(
            "ix_customer_notifications_customer_id",
            "customer_notifications",
            ["customer_id"],
        )
    if "ix_customer_notifications_customer_unread" not in indexes:
        op.create_index(
            "ix_customer_notifications_customer_unread",
            "customer_notifications",
            ["customer_id", "is_read"],
        )


def downgrade() -> None:
    # These objects belong logically to revisions 0017/0020.  Removing them
    # here would also damage databases where those revisions ran correctly.
    pass
