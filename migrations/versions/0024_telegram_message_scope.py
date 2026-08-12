"""Add Telegram multi-tenant scope columns to legacy message tables.

Revision ID: 0024
Revises: 0023
Create Date: 2026-07-01
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0024"
down_revision: Union[str, None] = "0023"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


TABLES = ("conversation_mapping", "processed_messages")


def _columns(table: str) -> set[str]:
    return {
        column["name"]
        for column in sa.inspect(op.get_bind()).get_columns(table)
    }


def _indexes(table: str) -> set[str]:
    return {
        index["name"]
        for index in sa.inspect(op.get_bind()).get_indexes(table)
    }


def _foreign_keys(table: str) -> set[str]:
    return {
        foreign_key["name"]
        for foreign_key in sa.inspect(op.get_bind()).get_foreign_keys(table)
        if foreign_key.get("name")
    }


def upgrade() -> None:
    existing_tables = set(sa.inspect(op.get_bind()).get_table_names())

    for table in TABLES:
        if table not in existing_tables:
            continue

        columns = _columns(table)
        if "bot_id" not in columns:
            op.add_column(
                table,
                sa.Column(
                    "bot_id",
                    postgresql.UUID(as_uuid=True),
                    nullable=True,
                ),
            )
        if "channel_id" not in columns:
            op.add_column(
                table,
                sa.Column("channel_id", sa.String(100), nullable=True),
            )
        if "platform_chat_id" not in columns:
            op.add_column(
                table,
                sa.Column("platform_chat_id", sa.String(100), nullable=True),
            )

        foreign_key_name = f"fk_{table}_bot_id_bots"
        if foreign_key_name not in _foreign_keys(table):
            op.create_foreign_key(
                foreign_key_name,
                table,
                "bots",
                ["bot_id"],
                ["id"],
                ondelete="CASCADE",
            )

        index_name = f"ix_{table}_bot_id"
        if index_name not in _indexes(table):
            op.create_index(index_name, table, ["bot_id"])


def downgrade() -> None:
    existing_tables = set(sa.inspect(op.get_bind()).get_table_names())

    for table in reversed(TABLES):
        if table not in existing_tables:
            continue

        index_name = f"ix_{table}_bot_id"
        if index_name in _indexes(table):
            op.drop_index(index_name, table_name=table)

        foreign_key_name = f"fk_{table}_bot_id_bots"
        if foreign_key_name in _foreign_keys(table):
            op.drop_constraint(foreign_key_name, table, type_="foreignkey")

        columns = _columns(table)
        for column in ("platform_chat_id", "channel_id", "bot_id"):
            if column in columns:
                op.drop_column(table, column)
