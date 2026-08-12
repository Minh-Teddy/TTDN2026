"""Telegram multi-tenant: bot link and webhook scope metadata.

Revision ID: 0021
Revises: 0020
Create Date: 2026-07-01
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0021"
down_revision: Union[str, None] = "0020"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _column_names(inspector: sa.Inspector, table: str) -> set[str]:
    return {column["name"] for column in inspector.get_columns(table)}


def _index_names(inspector: sa.Inspector, table: str) -> set[str]:
    return {index["name"] for index in inspector.get_indexes(table)}


def _foreign_key_names(inspector: sa.Inspector, table: str) -> set[str]:
    return {
        foreign_key["name"]
        for foreign_key in inspector.get_foreign_keys(table)
        if foreign_key.get("name")
    }


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "telegram_bot_links" not in existing_tables:
        op.create_table(
            "telegram_bot_links",
            sa.Column(
                "id", postgresql.UUID(as_uuid=True), primary_key=True
            ),
            sa.Column(
                "bot_id", postgresql.UUID(as_uuid=True), nullable=False
            ),
            sa.Column("telegram_bot_id", sa.BigInteger(), nullable=False),
            sa.Column("bot_username", sa.String(255), nullable=True),
            sa.Column("bot_name", sa.String(255), nullable=True),
            sa.Column("bot_token_enc", sa.Text(), nullable=False),
            sa.Column("webhook_secret_hash", sa.String(64), nullable=False),
            sa.Column(
                "status",
                sa.String(20),
                nullable=False,
                server_default="pending",
            ),
            sa.Column("last_error", sa.Text(), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
            ),
            sa.ForeignKeyConstraint(
                ["bot_id"], ["bots.id"], ondelete="CASCADE"
            ),
            sa.UniqueConstraint(
                "bot_id", name="uq_telegram_bot_links_bot_id"
            ),
            sa.UniqueConstraint(
                "telegram_bot_id",
                name="uq_telegram_bot_links_telegram_bot_id",
            ),
        )
        op.create_index(
            "ix_telegram_bot_links_bot_id",
            "telegram_bot_links",
            ["bot_id"],
        )

    inspector = sa.inspect(bind)
    conversation_columns = _column_names(inspector, "conversation_mapping")
    if "bot_id" not in conversation_columns:
        op.add_column(
            "conversation_mapping",
            sa.Column("bot_id", postgresql.UUID(as_uuid=True), nullable=True),
        )
        op.create_foreign_key(
            "fk_conversation_mapping_bot_id_bots",
            "conversation_mapping",
            "bots",
            ["bot_id"],
            ["id"],
            ondelete="CASCADE",
        )
    if "channel_id" not in conversation_columns:
        op.add_column(
            "conversation_mapping",
            sa.Column("channel_id", sa.String(100), nullable=True),
        )
    if "platform_chat_id" not in conversation_columns:
        op.add_column(
            "conversation_mapping",
            sa.Column("platform_chat_id", sa.String(100), nullable=True),
        )

    inspector = sa.inspect(bind)
    if "ix_conversation_mapping_bot_id" not in _index_names(
        inspector, "conversation_mapping"
    ):
        op.create_index(
            "ix_conversation_mapping_bot_id",
            "conversation_mapping",
            ["bot_id"],
        )

    processed_columns = _column_names(inspector, "processed_messages")
    if "bot_id" not in processed_columns:
        op.add_column(
            "processed_messages",
            sa.Column("bot_id", postgresql.UUID(as_uuid=True), nullable=True),
        )
        op.create_foreign_key(
            "fk_processed_messages_bot_id_bots",
            "processed_messages",
            "bots",
            ["bot_id"],
            ["id"],
            ondelete="CASCADE",
        )
    if "channel_id" not in processed_columns:
        op.add_column(
            "processed_messages",
            sa.Column("channel_id", sa.String(100), nullable=True),
        )
    if "platform_chat_id" not in processed_columns:
        op.add_column(
            "processed_messages",
            sa.Column("platform_chat_id", sa.String(100), nullable=True),
        )

    inspector = sa.inspect(bind)
    if "ix_processed_messages_bot_id" not in _index_names(
        inspector, "processed_messages"
    ):
        op.create_index(
            "ix_processed_messages_bot_id",
            "processed_messages",
            ["bot_id"],
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "processed_messages" in existing_tables:
        columns = _column_names(inspector, "processed_messages")
        indexes = _index_names(inspector, "processed_messages")
        foreign_keys = _foreign_key_names(inspector, "processed_messages")
        if "ix_processed_messages_bot_id" in indexes:
            op.drop_index(
                "ix_processed_messages_bot_id",
                table_name="processed_messages",
            )
        if "fk_processed_messages_bot_id_bots" in foreign_keys:
            op.drop_constraint(
                "fk_processed_messages_bot_id_bots",
                "processed_messages",
                type_="foreignkey",
            )
        for column in ("platform_chat_id", "channel_id", "bot_id"):
            if column in columns:
                op.drop_column("processed_messages", column)

    inspector = sa.inspect(bind)
    if "conversation_mapping" in existing_tables:
        columns = _column_names(inspector, "conversation_mapping")
        indexes = _index_names(inspector, "conversation_mapping")
        foreign_keys = _foreign_key_names(inspector, "conversation_mapping")
        if "ix_conversation_mapping_bot_id" in indexes:
            op.drop_index(
                "ix_conversation_mapping_bot_id",
                table_name="conversation_mapping",
            )
        if "fk_conversation_mapping_bot_id_bots" in foreign_keys:
            op.drop_constraint(
                "fk_conversation_mapping_bot_id_bots",
                "conversation_mapping",
                type_="foreignkey",
            )
        for column in ("platform_chat_id", "channel_id", "bot_id"):
            if column in columns:
                op.drop_column("conversation_mapping", column)

    if "telegram_bot_links" in existing_tables:
        op.drop_index(
            "ix_telegram_bot_links_bot_id",
            table_name="telegram_bot_links",
        )
        op.drop_table("telegram_bot_links")
