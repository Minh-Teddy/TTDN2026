"""init: multi-tenant (customers, bots, fanpage_links, usage_logs) + webhook infra

Revision ID: 0001
Revises:
Create Date: 2026-06-05

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ===== customers =====
    op.create_table(
        "customers",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("name", sa.String(255)),
        sa.Column("is_admin", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_customers_email", "customers", ["email"], unique=True)

    # ===== bots =====
    op.create_table(
        "bots",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "customer_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("customers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("industry", sa.String(255)),
        sa.Column("tone", sa.String(50), nullable=False, server_default=sa.text("'than_thien'")),
        sa.Column("shop_info", postgresql.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("qa_pairs", postgresql.JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("dify_inputs", postgresql.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("status", sa.String(20), nullable=False, server_default=sa.text("'draft'")),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_bots_customer_id", "bots", ["customer_id"])

    # ===== fanpage_links =====
    op.create_table(
        "fanpage_links",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "bot_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("bots.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("fb_page_id", sa.String(64), nullable=False),
        sa.Column("fb_page_name", sa.String(255)),
        sa.Column("page_access_token_enc", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_fanpage_links_bot_id", "fanpage_links", ["bot_id"])
    op.create_index(
        "ix_fanpage_links_fb_page_id", "fanpage_links", ["fb_page_id"], unique=True
    )

    # ===== usage_logs =====
    op.create_table(
        "usage_logs",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "bot_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("bots.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("message_id", sa.String(64)),
        sa.Column("fb_sender_id", sa.String(64)),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("completion_tokens", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("total_tokens", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("dify_total_price", sa.Numeric(12, 7)),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("message_id", name="uq_usage_message_id"),
    )
    op.create_index("ix_usage_bot_time", "usage_logs", ["bot_id", "created_at"])

    # ===== webhook infra (legacy) =====
    op.create_table(
        "conversation_mapping",
        sa.Column("platform", sa.String(20), primary_key=True),
        sa.Column("platform_user_id", sa.String(100), primary_key=True),
        sa.Column("dify_conversation_id", sa.String(100)),
        sa.Column("created_at", sa.DateTime()),
        sa.Column("updated_at", sa.DateTime()),
    )
    op.create_table(
        "oa_tokens",
        sa.Column("platform", sa.String(20), primary_key=True),
        sa.Column("access_token", sa.String(2000)),
        sa.Column("refresh_token", sa.String(2000)),
        sa.Column("expires_at", sa.DateTime()),
        sa.Column("updated_at", sa.DateTime()),
    )
    op.create_table(
        "processed_messages",
        sa.Column("platform", sa.String(20), primary_key=True),
        sa.Column("message_id", sa.String(200), primary_key=True),
        sa.Column("processed_at", sa.DateTime()),
    )


def downgrade() -> None:
    op.drop_table("processed_messages")
    op.drop_table("oa_tokens")
    op.drop_table("conversation_mapping")
    op.drop_index("ix_usage_bot_time", table_name="usage_logs")
    op.drop_table("usage_logs")
    op.drop_index("ix_fanpage_links_fb_page_id", table_name="fanpage_links")
    op.drop_index("ix_fanpage_links_bot_id", table_name="fanpage_links")
    op.drop_table("fanpage_links")
    op.drop_index("ix_bots_customer_id", table_name="bots")
    op.drop_table("bots")
    op.drop_index("ix_customers_email", table_name="customers")
    op.drop_table("customers")
