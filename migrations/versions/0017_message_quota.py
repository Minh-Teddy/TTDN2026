"""message_quota: giới hạn số tin nhắn/tháng theo gói + thay 3 gói bán mới

Thêm pricing_plans.max_messages_per_month (NULL = không giới hạn). Gói cũ
(trial/starter/pro/business) chỉ ẩn khỏi bán (is_active=False), KHÔNG xoá, vì
khách đang gán plan_id cũ vẫn cần giữ FK + lịch sử hoá đơn. 3 gói mới bán ra:
free/basic/advanced, giới hạn theo SỐ TIN NHẮN thay vì token (included_tokens=0,
hard_cap_tokens=NULL -> không chặn theo token, chỉ chặn theo max_messages_per_month).

Revision ID: 0017
Revises: 0016
Create Date: 2026-07-01
"""
import uuid
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0017"
down_revision: Union[str, None] = "0016"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_OLD_CODES = ("trial", "starter", "pro", "business")

_NEW_PLANS = [
    {
        "code": "free", "name": "Gói miễn phí", "description": "Dùng thử miễn phí",
        "price_monthly": 0, "max_bots": 1, "max_fanpages": 1, "max_messages_per_month": 2_000,
        "sort_order": 0,
    },
    {
        "code": "basic", "name": "Gói cơ bản", "description": "Phù hợp shop nhỏ mới bắt đầu",
        "price_monthly": 499_000, "max_bots": 3, "max_fanpages": 3, "max_messages_per_month": 7_000,
        "sort_order": 1,
    },
    {
        "code": "advanced", "name": "Gói nâng cao", "description": "Phù hợp shop đang tăng trưởng",
        "price_monthly": 999_000, "max_bots": 5, "max_fanpages": 5, "max_messages_per_month": 20_000,
        "sort_order": 2,
    },
]


def _existing_columns(table: str) -> set[str]:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    return {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    if "max_messages_per_month" not in _existing_columns("pricing_plans"):
        op.add_column(
            "pricing_plans", sa.Column("max_messages_per_month", sa.Integer(), nullable=True)
        )

    plans = sa.table(
        "pricing_plans",
        sa.column("id", postgresql.UUID(as_uuid=True)),
        sa.column("code", sa.String),
        sa.column("name", sa.String),
        sa.column("description", sa.Text),
        sa.column("price_monthly", sa.Numeric),
        sa.column("included_tokens", sa.BigInteger),
        sa.column("overage_price_per_million", sa.Numeric),
        sa.column("hard_cap_tokens", sa.BigInteger),
        sa.column("max_bots", sa.Integer),
        sa.column("max_fanpages", sa.Integer),
        sa.column("max_messages_per_month", sa.Integer),
        sa.column("is_active", sa.Boolean),
        sa.column("sort_order", sa.Integer),
    )

    # Ẩn 4 gói cũ khỏi danh sách bán (giữ lại cho khách đang dùng + lịch sử hoá đơn).
    op.execute(
        plans.update()
        .where(plans.c.code.in_(_OLD_CODES))
        .values(is_active=False)
    )

    bind = op.get_bind()
    for row in _NEW_PLANS:
        exists = bind.execute(
            sa.select(plans.c.id).where(plans.c.code == row["code"])
        ).scalar_one_or_none()
        if exists:
            continue
        bind.execute(
            plans.insert().values(
                id=uuid.uuid4(),
                code=row["code"],
                name=row["name"],
                description=row["description"],
                price_monthly=row["price_monthly"],
                included_tokens=0,
                overage_price_per_million=0,
                hard_cap_tokens=None,
                max_bots=row["max_bots"],
                max_fanpages=row["max_fanpages"],
                max_messages_per_month=row["max_messages_per_month"],
                is_active=True,
                sort_order=row["sort_order"],
            )
        )


def downgrade() -> None:
    bind = op.get_bind()
    plans = sa.table(
        "pricing_plans",
        sa.column("code", sa.String),
        sa.column("is_active", sa.Boolean),
    )
    bind.execute(plans.delete().where(plans.c.code.in_(["free", "basic", "advanced"])))
    bind.execute(plans.update().where(plans.c.code.in_(_OLD_CODES)).values(is_active=True))
    if "max_messages_per_month" in _existing_columns("pricing_plans"):
        op.drop_column("pricing_plans", "max_messages_per_month")
