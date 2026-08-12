"""kb doc: thêm content (văn bản gốc) + enabled (bật/tắt) cho quản lý KB

Thêm vào knowledge_documents:
  - content  TEXT NULL         văn bản gốc (text/qa/generated) để xem/sửa trong app
  - enabled  BOOLEAN NOT NULL DEFAULT true   bật/tắt tài liệu (ẩn khỏi trả lời)

Idempotent: kiểm tra cột tồn tại trước khi add (theo lệ repo — 0006b/0008/0009).

Revision ID: 0010
Revises: 0009
Create Date: 2026-06-15
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: Union[str, None] = "0009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _columns(bind) -> set[str]:
    insp = sa.inspect(bind)
    return {c["name"] for c in insp.get_columns("knowledge_documents")}


def upgrade() -> None:
    bind = op.get_bind()
    cols = _columns(bind)
    if "content" not in cols:
        op.add_column("knowledge_documents", sa.Column("content", sa.Text(), nullable=True))
    if "enabled" not in cols:
        op.add_column(
            "knowledge_documents",
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        )


def downgrade() -> None:
    bind = op.get_bind()
    cols = _columns(bind)
    if "enabled" in cols:
        op.drop_column("knowledge_documents", "enabled")
    if "content" in cols:
        op.drop_column("knowledge_documents", "content")
