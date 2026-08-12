"""replace_old_plans: chuyển mọi tham chiếu từ 4 gói cũ sang 3 gói mới rồi xoá hẳn gói cũ

Map theo thứ tự, bỏ gói doanh nghiệp (business dồn về gói cao nhất mới):
trial -> free, starter -> basic, pro -> advanced, business -> advanced.

Remap toàn bộ FK còn trỏ về gói cũ trước khi xoá:
- customers.plan_id, customers.scheduled_plan_id
- payment_orders.plan_id (RESTRICT — không remap thì không xoá được), previous_plan_id
pricing_plan_price_history của gói cũ tự xoá theo FK CASCADE.
monthly_invoices chỉ snapshot text/số, không có FK -> sổ cũ không đổi.

Revision ID: 0019
Revises: 0018
Create Date: 2026-07-02
"""
import uuid
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0019"
down_revision: Union[str, None] = "0018"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# gói cũ -> gói mới (map theo thứ tự; business không có gói tương đương -> advanced)
_MAPPING = {
    "trial": "free",
    "starter": "basic",
    "pro": "advanced",
    "business": "advanced",
}

_plans = sa.table(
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
    sa.column("is_active", sa.Boolean),
    sa.column("sort_order", sa.Integer),
)

_customers = sa.table(
    "customers",
    sa.column("id", postgresql.UUID(as_uuid=True)),
    sa.column("plan_id", postgresql.UUID(as_uuid=True)),
    sa.column("scheduled_plan_id", postgresql.UUID(as_uuid=True)),
)

_orders = sa.table(
    "payment_orders",
    sa.column("plan_id", postgresql.UUID(as_uuid=True)),
    sa.column("previous_plan_id", postgresql.UUID(as_uuid=True)),
)


def upgrade() -> None:
    bind = op.get_bind()
    codes = set(_MAPPING) | set(_MAPPING.values())
    ids: dict[str, uuid.UUID] = dict(
        bind.execute(
            sa.select(_plans.c.code, _plans.c.id).where(_plans.c.code.in_(codes))
        ).all()
    )

    for old_code, new_code in _MAPPING.items():
        old_id = ids.get(old_code)
        if old_id is None:  # đã xoá từ trước -> idempotent, bỏ qua
            continue
        new_id = ids.get(new_code)
        if new_id is None:
            raise RuntimeError(
                f"Thiếu gói mới '{new_code}' — cần chạy migration 0017 trước khi remap"
            )
        bind.execute(
            _customers.update().where(_customers.c.plan_id == old_id).values(plan_id=new_id)
        )
        bind.execute(
            _customers.update()
            .where(_customers.c.scheduled_plan_id == old_id)
            .values(scheduled_plan_id=new_id)
        )
        bind.execute(
            _orders.update().where(_orders.c.plan_id == old_id).values(plan_id=new_id)
        )
        bind.execute(
            _orders.update()
            .where(_orders.c.previous_plan_id == old_id)
            .values(previous_plan_id=new_id)
        )

    # Sau remap có thể sinh lịch hạ cấp về CHÍNH gói đang dùng -> vô nghĩa, gỡ lịch.
    bind.execute(
        _customers.update()
        .where(_customers.c.scheduled_plan_id == _customers.c.plan_id)
        .values(scheduled_plan_id=None)
    )

    bind.execute(_plans.delete().where(_plans.c.code.in_(list(_MAPPING))))


def downgrade() -> None:
    """Best-effort: tạo lại 4 gói cũ (ẩn) với giá seed gốc từ 0005.

    KHÔNG khôi phục được khách/đơn đã remap sang gói mới — dữ liệu đó đã đổi vĩnh viễn.
    """
    op.bulk_insert(
        _plans,
        [
            {"id": uuid.uuid4(), "code": "trial", "name": "Dùng thử",
             "description": "Gói dùng thử miễn phí", "price_monthly": 0,
             "included_tokens": 50_000, "overage_price_per_million": 0,
             "hard_cap_tokens": 50_000, "max_bots": 1, "max_fanpages": 1,
             "is_active": False, "sort_order": 0},
            {"id": uuid.uuid4(), "code": "starter", "name": "Khởi đầu",
             "description": "Gói cho shop nhỏ", "price_monthly": 199_000,
             "included_tokens": 1_000_000, "overage_price_per_million": 50_000,
             "hard_cap_tokens": 3_000_000, "max_bots": 2, "max_fanpages": 2,
             "is_active": False, "sort_order": 1},
            {"id": uuid.uuid4(), "code": "pro", "name": "Chuyên nghiệp",
             "description": "Gói cho shop đang lớn", "price_monthly": 499_000,
             "included_tokens": 5_000_000, "overage_price_per_million": 40_000,
             "hard_cap_tokens": 15_000_000, "max_bots": 10, "max_fanpages": 10,
             "is_active": False, "sort_order": 2},
            {"id": uuid.uuid4(), "code": "business", "name": "Doanh nghiệp",
             "description": "Gói không giới hạn", "price_monthly": 1_490_000,
             "included_tokens": 20_000_000, "overage_price_per_million": 30_000,
             "hard_cap_tokens": None, "max_bots": None, "max_fanpages": None,
             "is_active": False, "sort_order": 3},
        ],
    )
