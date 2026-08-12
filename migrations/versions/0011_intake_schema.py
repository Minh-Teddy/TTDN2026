"""intake_schema: bộ câu hỏi phỏng vấn admin quản lý (khối chung + khối ngành)

Bảng mới `intake_schema` (1 hàng/ngành; hàng "_common" = khối chung):
  - industry_key VARCHAR(50) UNIQUE   ("_common" = khối chung)
  - label        VARCHAR(255)
  - version      INTEGER DEFAULT 1
  - sections     JSONB DEFAULT '[]'   (sections→questions; "_common" có placement)
  - is_active    BOOLEAN DEFAULT true
  - sort_order   INTEGER DEFAULT 0
  - created_at/updated_at TIMESTAMPTZ

id do ORM cấp (default=uuid.uuid4). Seed bằng code (ensure_seeded), KHÔNG seed ở đây.
Idempotent: kiểm tra bảng tồn tại trước khi tạo (theo lệ repo).

Revision ID: 0011
Revises: 0010
Create Date: 2026-06-15
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011"
down_revision: Union[str, None] = "0010"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "intake_schema" in insp.get_table_names():
        return  # idempotent

    op.create_table(
        "intake_schema",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("industry_key", sa.String(50), nullable=False, unique=True),
        sa.Column("label", sa.String(255), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("sections", postgresql.JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_intake_schema_industry_key", "intake_schema", ["industry_key"])


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "intake_schema" not in insp.get_table_names():
        return
    op.drop_index("ix_intake_schema_industry_key", table_name="intake_schema")
    op.drop_table("intake_schema")
