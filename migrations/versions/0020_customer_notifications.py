"""customer_notifications: cảnh báo hạn mức tin nhắn (70/85/95%) hiển thị trên chuông admin-web

Revision ID: 0020
Revises: 0019
Create Date: 2026-07-03
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0020"
down_revision: Union[str, None] = "0019"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "customer_notifications",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "customer_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("customers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("type", sa.String(length=30), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("level", sa.String(length=10), nullable=False, server_default="info"),
        # threshold/period chỉ dùng cho type="usage_warning" — cùng nhau tạo khoá
        # chống gửi trùng (1 ngưỡng/1 khách/1 kỳ).
        sa.Column("threshold", sa.Integer(), nullable=True),
        sa.Column("period", sa.String(length=7), nullable=True),
        sa.Column("is_read", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "customer_id", "type", "threshold", "period",
            name="uq_customer_notifications_dedup",
        ),
    )
    op.create_index(
        "ix_customer_notifications_customer_id", "customer_notifications", ["customer_id"]
    )
    op.create_index(
        "ix_customer_notifications_customer_unread",
        "customer_notifications",
        ["customer_id", "is_read"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_customer_notifications_customer_unread", table_name="customer_notifications"
    )
    op.drop_index("ix_customer_notifications_customer_id", table_name="customer_notifications")
    op.drop_table("customer_notifications")
