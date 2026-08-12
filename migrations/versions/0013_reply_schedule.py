"""reply schedule (giờ hoạt động bot) + human takeover + pending replies

Hỗ trợ tính năng "Giờ hoạt động bot + trả lời dự phòng sau N phút khi QTV im"
— xem KE_HOACH_GIO_HOAT_DONG_BOT.md:

  bots.reply_schedule (JSONB)  — lịch giờ-hoạt-động per-bot ({} = tắt)
  human_takeover               — mốc người-trực + buffer transcript (Hybrid nạp context)
  pending_replies              — hàng đợi trả lời hẹn-giờ (poller xử lý), debounce 1 job/hội thoại

Idempotent: kiểm tra cột/bảng tồn tại trước khi tạo (theo lệ repo, xem 0006b/0008/0011/0012).

Revision ID: 0013
Revises: 0012
Create Date: 2026-06-22
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0013"
down_revision: Union[str, None] = "0012"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    existing = set(insp.get_table_names())

    # 1) Cột lịch trên bots
    bot_cols = {c["name"] for c in insp.get_columns("bots")} if "bots" in existing else set()
    if "reply_schedule" not in bot_cols:
        op.add_column(
            "bots",
            sa.Column(
                "reply_schedule",
                postgresql.JSONB,
                nullable=False,
                server_default=sa.text("'{}'::jsonb"),
            ),
        )

    # 2) human_takeover — mốc người-trực + buffer transcript
    if "human_takeover" not in existing:
        op.create_table(
            "human_takeover",
            sa.Column("platform", sa.String(20), primary_key=True),
            sa.Column("conversation_key", sa.String(150), primary_key=True),
            sa.Column("human_last_reply_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column(
                "recent_turns",
                postgresql.JSONB,
                nullable=False,
                server_default=sa.text("'[]'::jsonb"),
            ),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        )

    # 3) pending_replies — hàng đợi trả lời hẹn-giờ
    if "pending_replies" not in existing:
        op.create_table(
            "pending_replies",
            sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column("platform", sa.String(20), nullable=False),
            sa.Column("conversation_key", sa.String(150), nullable=False),
            sa.Column("page_id", sa.String(64), nullable=False),
            sa.Column("sender_psid", sa.String(64), nullable=False),
            sa.Column("trigger_text", sa.Text(), nullable=False),
            sa.Column("customer_msg_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
            sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
            sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        )
        # 1 job ĐANG CHỜ / hội thoại (debounce) — chỉ ràng buộc status='pending'.
        op.create_index(
            "uq_pending_live",
            "pending_replies",
            ["platform", "conversation_key"],
            unique=True,
            postgresql_where=sa.text("status = 'pending'"),
        )
        op.create_index("ix_pending_due", "pending_replies", ["status", "due_at"])


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    existing = set(insp.get_table_names())

    if "pending_replies" in existing:
        op.drop_index("ix_pending_due", table_name="pending_replies")
        op.drop_index("uq_pending_live", table_name="pending_replies")
        op.drop_table("pending_replies")
    if "human_takeover" in existing:
        op.drop_table("human_takeover")
    bot_cols = {c["name"] for c in insp.get_columns("bots")} if "bots" in existing else set()
    if "reply_schedule" in bot_cols:
        op.drop_column("bots", "reply_schedule")
