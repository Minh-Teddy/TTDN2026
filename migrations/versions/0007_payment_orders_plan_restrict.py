"""payment_orders.plan_id: đổi ondelete từ CASCADE sang RESTRICT

Tránh xoá lịch sử thanh toán khi admin xoá gói dịch vụ không còn khách dùng.

Revision ID: 0007
Revises: 0006
Create Date: 2026-06-11
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0007"
down_revision: Union[str, None] = "0006b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Xoá FK cũ (CASCADE) và tạo lại với RESTRICT
    op.drop_constraint(
        "payment_orders_plan_id_fkey",
        "payment_orders",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "payment_orders_plan_id_fkey",
        "payment_orders",
        "pricing_plans",
        ["plan_id"],
        ["id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    op.drop_constraint(
        "payment_orders_plan_id_fkey",
        "payment_orders",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "payment_orders_plan_id_fkey",
        "payment_orders",
        "pricing_plans",
        ["plan_id"],
        ["id"],
        ondelete="CASCADE",
    )
