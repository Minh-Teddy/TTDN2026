"""subscription_change_tracking: lịch sử đổi gói và hạ cấp có lịch

Thêm vào customers:
  - scheduled_plan_id        FK → pricing_plans (hạ cấp sẽ áp dụng kỳ sau)
  - scheduled_plan_starts_at TIMESTAMPTZ (thời điểm gói hạ cấp có hiệu lực)

Thêm vào payment_orders:
  - previous_plan_id  FK → pricing_plans (gói trước khi đổi)
  - change_type       VARCHAR(20) DEFAULT 'new'  (new | upgrade | renewal)
  - proration_credit  INTEGER DEFAULT 0          (VND đã trừ từ gói cũ còn lại)

Revision ID: 0008
Revises: 0007
Create Date: 2026-06-11
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008"
down_revision: Union[str, None] = "0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ── customers ──────────────────────────────────────────────────────────
    op.add_column(
        "customers",
        sa.Column(
            "scheduled_plan_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("pricing_plans.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "customers",
        sa.Column(
            "scheduled_plan_starts_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )

    # ── payment_orders ─────────────────────────────────────────────────────
    op.add_column(
        "payment_orders",
        sa.Column(
            "previous_plan_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("pricing_plans.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "payment_orders",
        sa.Column(
            "change_type",
            sa.String(20),
            nullable=False,
            server_default="new",
        ),
    )
    op.add_column(
        "payment_orders",
        sa.Column(
            "proration_credit",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )


def downgrade() -> None:
    # payment_orders
    op.drop_column("payment_orders", "proration_credit")
    op.drop_column("payment_orders", "change_type")
    op.drop_constraint(
        "payment_orders_previous_plan_id_fkey",
        "payment_orders",
        type_="foreignkey",
    )
    op.drop_column("payment_orders", "previous_plan_id")

    # customers
    op.drop_column("customers", "scheduled_plan_starts_at")
    op.drop_constraint(
        "customers_scheduled_plan_id_fkey",
        "customers",
        type_="foreignkey",
    )
    op.drop_column("customers", "scheduled_plan_id")
