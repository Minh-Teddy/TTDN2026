"""Add the Telegram bot display name to existing link tables.

Revision ID: 0022
Revises: 0021
Create Date: 2026-07-01
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0022"
down_revision: Union[str, None] = "0021"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "telegram_bot_links" not in inspector.get_table_names():
        return

    columns = {column["name"] for column in inspector.get_columns("telegram_bot_links")}
    if "bot_name" not in columns:
        op.add_column(
            "telegram_bot_links",
            sa.Column("bot_name", sa.String(255), nullable=True),
        )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "telegram_bot_links" not in inspector.get_table_names():
        return

    columns = {column["name"] for column in inspector.get_columns("telegram_bot_links")}
    if "bot_name" in columns:
        op.drop_column("telegram_bot_links", "bot_name")
