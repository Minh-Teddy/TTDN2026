"""pricing_plan_price_history: lịch sử giá niêm yết của gói theo thời gian

Bảng cấp-gói (khác snapshot cấp-hóa-đơn trong monthly_invoices). Ghi 1 dòng mỗi
lần tạo gói hoặc đổi giá để truy vết 'gói X hồi đó niêm yết bao nhiêu'. Chưa có UI.

Backfill: tạo 1 dòng 'create' cho mỗi gói hiện có với giá hiện tại làm mốc khởi
điểm (changed_by NULL) — để gói cũ vẫn có ít nhất 1 mốc lịch sử.

Idempotent: kiểm tra bảng tồn tại trước khi tạo (theo lệ repo, xem 0008/0011/0012).

Revision ID: 0016
Revises: 0015
Create Date: 2026-06-24
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0016"
down_revision: Union[str, None] = "0015"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    existing = set(insp.get_table_names())

    if "pricing_plan_price_history" not in existing:
        op.create_table(
            "pricing_plan_price_history",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("plan_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("price_monthly", sa.Numeric(12, 2), nullable=False, server_default=sa.text("0")),
            sa.Column("included_tokens", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
            sa.Column(
                "overage_price_per_million",
                sa.Numeric(12, 2),
                nullable=False,
                server_default=sa.text("0"),
            ),
            sa.Column("changed_by", postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column("change_type", sa.String(16), nullable=False, server_default="update"),
            sa.Column("changed_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.ForeignKeyConstraint(["plan_id"], ["pricing_plans.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["changed_by"], ["customers.id"], ondelete="SET NULL"),
        )
        op.create_index(
            "ix_pricing_plan_price_history_plan_id",
            "pricing_plan_price_history",
            ["plan_id"],
        )
        # Backfill: 1 mốc 'create' cho mỗi gói hiện có, dùng giá hiện tại.
        op.execute(
            """
            INSERT INTO pricing_plan_price_history
                (id, plan_id, price_monthly, included_tokens,
                 overage_price_per_million, changed_by, change_type, changed_at)
            SELECT gen_random_uuid(), id, price_monthly, included_tokens,
                   overage_price_per_million, NULL, 'create', now()
            FROM pricing_plans
            """
        )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "pricing_plan_price_history" in set(insp.get_table_names()):
        op.drop_index(
            "ix_pricing_plan_price_history_plan_id",
            table_name="pricing_plan_price_history",
        )
        op.drop_table("pricing_plan_price_history")
