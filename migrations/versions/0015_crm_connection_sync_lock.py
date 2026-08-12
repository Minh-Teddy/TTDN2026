"""crm_connections.sync_started_at — chống chạy chồng khi đồng bộ sản phẩm

resync_products_to_kb trước đây không có gì ngăn 2 lượt sync (vd bấm tay 2 lần, hoặc
tay trùng auto-sync) chạy đồng thời cho cùng 1 connection -> tạo trùng lặp sản phẩm
trong KB. Cột này dùng làm cờ claim: NULL = rảnh, có giá trị = đang có lượt sync chạy
(kèm thời điểm bắt đầu để tự nhận lại nếu lượt trước bị kẹt quá lâu).

Idempotent: kiểm tra cột tồn tại trước khi tạo (theo lệ repo, xem 0013/0014).

Revision ID: 0015
Revises: 0014
Create Date: 2026-06-23
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0015"
down_revision: Union[str, None] = "0014"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    cols = {c["name"] for c in insp.get_columns("crm_connections")}
    if "sync_started_at" not in cols:
        op.add_column(
            "crm_connections",
            sa.Column("sync_started_at", sa.DateTime(timezone=True), nullable=True),
        )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    cols = {c["name"] for c in insp.get_columns("crm_connections")}
    if "sync_started_at" in cols:
        op.drop_column("crm_connections", "sync_started_at")
