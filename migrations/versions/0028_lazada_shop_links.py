"""lazada_shop_links: connect bots to Lazada sellers for IM chat

Revision ID: 0028
Revises: 0027
Create Date: 2026-07-16

Stores encrypted Lazada OAuth tokens per seller/shop so webhook routing can map
seller_id -> bot and the token refresh service can keep IM chat API access alive.
Upgrade is idempotent to match the existing channel-link migrations.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0028"
down_revision: Union[str, None] = "0027"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    if "lazada_shop_links" not in insp.get_table_names():
        op.create_table(
            "lazada_shop_links",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column(
                "bot_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("bots.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("seller_id", sa.String(length=64), nullable=False),
            sa.Column("seller_name", sa.String(length=255), nullable=True),
            sa.Column("site_id", sa.String(length=32), nullable=True),
            sa.Column("access_token_enc", sa.Text(), nullable=True),
            sa.Column("refresh_token_enc", sa.Text(), nullable=True),
            sa.Column("token_expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column(
                "refresh_token_expires_at",
                sa.DateTime(timezone=True),
                nullable=True,
            ),
            sa.Column(
                "status",
                sa.String(length=20),
                nullable=False,
                server_default="connected",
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
            sa.UniqueConstraint(
                "seller_id", name="uq_lazada_shop_links_seller_id"
            ),
        )

    existing_indexes = {
        ix["name"] for ix in sa.inspect(bind).get_indexes("lazada_shop_links")
    }
    if "ix_lazada_shop_links_bot_id" not in existing_indexes:
        op.create_index(
            "ix_lazada_shop_links_bot_id", "lazada_shop_links", ["bot_id"]
        )
    if "ix_lazada_shop_links_seller_id" not in existing_indexes:
        op.create_index(
            "ix_lazada_shop_links_seller_id", "lazada_shop_links", ["seller_id"]
        )

    _widen_string_column(bind, "pending_replies", "sender_psid", 150, nullable=False)
    _widen_string_column(bind, "usage_logs", "fb_sender_id", 150, nullable=True)


def downgrade() -> None:
    bind = op.get_bind()
    if "lazada_shop_links" not in sa.inspect(bind).get_table_names():
        return
    existing_indexes = {
        ix["name"] for ix in sa.inspect(bind).get_indexes("lazada_shop_links")
    }
    if "ix_lazada_shop_links_seller_id" in existing_indexes:
        op.drop_index(
            "ix_lazada_shop_links_seller_id", table_name="lazada_shop_links"
        )
    if "ix_lazada_shop_links_bot_id" in existing_indexes:
        op.drop_index(
            "ix_lazada_shop_links_bot_id", table_name="lazada_shop_links"
        )
    op.drop_table("lazada_shop_links")


def _widen_string_column(
    bind,
    table_name: str,
    column_name: str,
    length: int,
    *,
    nullable: bool,
) -> None:
    insp = sa.inspect(bind)
    if table_name not in insp.get_table_names():
        return
    for column in insp.get_columns(table_name):
        if column["name"] != column_name:
            continue
        current_length = getattr(column["type"], "length", None)
        if current_length is None or current_length >= length:
            return
        op.alter_column(
            table_name,
            column_name,
            existing_type=sa.String(length=current_length),
            type_=sa.String(length=length),
            existing_nullable=nullable,
        )
        return
