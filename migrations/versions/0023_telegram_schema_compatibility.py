"""Bridge the legacy Telegram link schema to the multi-tenant schema.

Revision ID: 0023
Revises: 0022
Create Date: 2026-07-01
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0023"
down_revision: Union[str, None] = "0022"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _columns() -> dict[str, dict]:
    inspector = sa.inspect(op.get_bind())
    if "telegram_bot_links" not in inspector.get_table_names():
        return {}
    return {
        column["name"]: column
        for column in inspector.get_columns("telegram_bot_links")
    }


def upgrade() -> None:
    columns = _columns()
    if not columns:
        return

    # Legacy rows stored the webhook secret encrypted. New webhook handling only
    # stores its hash; an existing link can refresh it through /reconnect.
    if "webhook_secret_hash" not in columns:
        op.add_column(
            "telegram_bot_links",
            sa.Column(
                "webhook_secret_hash",
                sa.String(64),
                nullable=False,
                server_default="",
            ),
        )

    if "status" not in columns:
        op.add_column(
            "telegram_bot_links",
            sa.Column(
                "status",
                sa.String(20),
                nullable=False,
                server_default="pending",
            ),
        )
        if "is_active" in columns:
            op.execute(
                sa.text(
                    "UPDATE telegram_bot_links "
                    "SET status = CASE WHEN is_active THEN 'connected' "
                    "ELSE 'disconnected' END"
                )
            )

    # Keep legacy columns for compatibility, but new links no longer populate
    # them. Nullable values allow both schemas to coexist safely.
    if "public_id" in columns and not columns["public_id"]["nullable"]:
        op.alter_column(
            "telegram_bot_links",
            "public_id",
            existing_type=columns["public_id"]["type"],
            nullable=True,
        )
    if (
        "webhook_secret_enc" in columns
        and not columns["webhook_secret_enc"]["nullable"]
    ):
        op.alter_column(
            "telegram_bot_links",
            "webhook_secret_enc",
            existing_type=columns["webhook_secret_enc"]["type"],
            nullable=True,
        )


def downgrade() -> None:
    columns = _columns()
    if "status" in columns:
        op.drop_column("telegram_bot_links", "status")
    if "webhook_secret_hash" in columns:
        op.drop_column("telegram_bot_links", "webhook_secret_hash")

