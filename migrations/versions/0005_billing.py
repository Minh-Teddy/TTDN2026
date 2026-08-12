"""billing: pricing_plans + monthly_usage + monthly_invoices + cột billing trên customers

Revision ID: 0005
Revises: 0004
Create Date: 2026-06-08

Seed sẵn 4 gói mock (trial/starter/pro/business) — sửa trong UI "Gói dịch vụ" sau.
"""
import uuid
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: Union[str, None] = "0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ----- pricing_plans -----
    plans = op.create_table(
        "pricing_plans",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("code", sa.String(50), nullable=False, unique=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("price_monthly", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("included_tokens", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("overage_price_per_million", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("hard_cap_tokens", sa.BigInteger(), nullable=True),
        sa.Column("max_bots", sa.Integer(), nullable=True),
        sa.Column("max_fanpages", sa.Integer(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    # ----- cột billing trên customers -----
    op.add_column("customers", sa.Column("phone", sa.String(50), nullable=True))
    op.add_column("customers", sa.Column("company", sa.String(255), nullable=True))
    op.add_column("customers", sa.Column("notes", sa.Text(), nullable=True))
    op.add_column(
        "customers",
        sa.Column(
            "plan_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("pricing_plans.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column("customers", sa.Column("plan_started_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("customers", sa.Column("plan_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("customers", sa.Column("suspended_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("customers", sa.Column("suspended_reason", sa.Text(), nullable=True))
    op.add_column("customers", sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True))

    # ----- monthly_usage (đếm theo khách/tháng) -----
    op.create_table(
        "monthly_usage",
        sa.Column(
            "customer_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("customers.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("period", sa.String(7), primary_key=True),
        sa.Column("total_tokens", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("chat_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    # ----- monthly_invoices -----
    op.create_table(
        "monthly_invoices",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "customer_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("customers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("period", sa.String(7), nullable=False),
        sa.Column("plan_name", sa.String(255), nullable=True),
        sa.Column("plan_price", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("included_tokens", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("overage_price_per_million", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("used_tokens", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("overage_tokens", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("overage_amount", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("total_amount", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("currency", sa.String(8), nullable=False, server_default="VND"),
        sa.Column("status", sa.String(16), nullable=False, server_default="issued"),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("due_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("paid_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("customer_id", "period", name="uq_invoice_customer_period"),
    )
    op.create_index("ix_monthly_invoices_customer_id", "monthly_invoices", ["customer_id"])

    # ----- seed 4 gói mock -----
    op.bulk_insert(
        plans,
        [
            {"id": uuid.uuid4(), "code": "trial", "name": "Dùng thử", "description": "Gói dùng thử miễn phí",
             "price_monthly": 0, "included_tokens": 50_000, "overage_price_per_million": 0,
             "hard_cap_tokens": 50_000, "max_bots": 1, "max_fanpages": 1, "is_active": True, "sort_order": 0},
            {"id": uuid.uuid4(), "code": "starter", "name": "Khởi đầu", "description": "Gói cho shop nhỏ",
             "price_monthly": 199_000, "included_tokens": 1_000_000, "overage_price_per_million": 50_000,
             "hard_cap_tokens": 3_000_000, "max_bots": 2, "max_fanpages": 2, "is_active": True, "sort_order": 1},
            {"id": uuid.uuid4(), "code": "pro", "name": "Chuyên nghiệp", "description": "Gói cho shop đang lớn",
             "price_monthly": 499_000, "included_tokens": 5_000_000, "overage_price_per_million": 40_000,
             "hard_cap_tokens": 15_000_000, "max_bots": 10, "max_fanpages": 10, "is_active": True, "sort_order": 2},
            {"id": uuid.uuid4(), "code": "business", "name": "Doanh nghiệp", "description": "Gói không giới hạn",
             "price_monthly": 1_490_000, "included_tokens": 20_000_000, "overage_price_per_million": 30_000,
             "hard_cap_tokens": None, "max_bots": None, "max_fanpages": None, "is_active": True, "sort_order": 3},
        ],
    )


def downgrade() -> None:
    op.drop_index("ix_monthly_invoices_customer_id", table_name="monthly_invoices")
    op.drop_table("monthly_invoices")
    op.drop_table("monthly_usage")
    for col in (
        "last_login_at", "suspended_reason", "suspended_at",
        "plan_expires_at", "plan_started_at", "plan_id",
        "notes", "company", "phone",
    ):
        op.drop_column("customers", col)
    op.drop_table("pricing_plans")
