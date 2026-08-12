"""kb_intake: bộ câu trả lời khảo sát của bot (nguồn để AI sinh KB)

Bảng mới `kb_intake` (1 bot = 1 bản, bot_id unique):
  - industry_key   VARCHAR(50)  ngành (khớp tên file schema JSON)
  - schema_version INTEGER       DEFAULT 1
  - answers        JSONB         DEFAULT '{}'  ({question_id: value})
  - status         VARCHAR(20)   DEFAULT 'draft'  (draft|completed|generating|generated|error)
  - generate_error TEXT
  - generated_at   TIMESTAMPTZ
  - created_at/updated_at TIMESTAMPTZ

id do ORM cấp (default=uuid.uuid4) -> không server_default, đúng lệ các bảng cũ.
Idempotent: kiểm tra bảng tồn tại trước khi tạo (theo lệ repo — 0006b/0008).

Revision ID: 0009
Revises: 0008
Create Date: 2026-06-14
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009"
down_revision: Union[str, None] = "0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "kb_intake" in insp.get_table_names():
        return  # idempotent

    op.create_table(
        "kb_intake",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "bot_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("bots.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("industry_key", sa.String(50), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("answers", postgresql.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("status", sa.String(20), nullable=False, server_default=sa.text("'draft'")),
        sa.Column("generate_error", sa.Text(), nullable=True),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_kb_intake_bot_id", "kb_intake", ["bot_id"])


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "kb_intake" not in insp.get_table_names():
        return
    op.drop_index("ix_kb_intake_bot_id", table_name="kb_intake")
    op.drop_table("kb_intake")
