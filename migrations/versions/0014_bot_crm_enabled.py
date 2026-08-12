"""bots.crm_enabled — bật/tắt trả lời live CRM (tồn kho/tra đơn) theo từng bot

CrmConnection nối theo customer (1 tenant = 1 connection active), nên trước đây mọi bot
của customer đều bị try_crm_answer trả lời live nếu khớp từ khoá tồn kho/đơn — không phân
biệt bot nào đang hỏi. Cờ này cho khách tắt CRM ở bot không liên quan.

Idempotent: kiểm tra cột tồn tại trước khi tạo (theo lệ repo, xem 0013).

Revision ID: 0014
Revises: 0013
Create Date: 2026-06-23
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: Union[str, None] = "0013"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    bot_cols = {c["name"] for c in insp.get_columns("bots")}
    if "crm_enabled" not in bot_cols:
        op.add_column(
            "bots",
            sa.Column(
                "crm_enabled",
                sa.Boolean(),
                nullable=False,
                server_default=sa.true(),
            ),
        )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    bot_cols = {c["name"] for c in insp.get_columns("bots")}
    if "crm_enabled" in bot_cols:
        op.drop_column("bots", "crm_enabled")
