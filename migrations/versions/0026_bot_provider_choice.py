"""bot_provider_choice: khách tự chọn nhà cung cấp AI (Gemini/Groq) cho bot dedicated

Revision ID: 0026
Revises: 0025
Create Date: 2026-07-07

- bots.llm_provider / llm_model: nhà cung cấp khách đã chọn cho bot (NULL = dùng
  mặc định của gói). Chỉ có ý nghĩa với bot_mode="dedicated".
- pricing_plans.allowed_providers: danh sách catalog key khách thuộc gói được TỰ
  chọn (JSONB list, [] = không tự đổi được).
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0026"
down_revision: Union[str, None] = "0025"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    bot_cols = _columns("bots")
    if "llm_provider" not in bot_cols:
        op.add_column("bots", sa.Column("llm_provider", sa.String(50), nullable=True))
    if "llm_model" not in bot_cols:
        op.add_column("bots", sa.Column("llm_model", sa.String(100), nullable=True))

    plan_cols = _columns("pricing_plans")
    if "allowed_providers" not in plan_cols:
        op.add_column(
            "pricing_plans",
            sa.Column(
                "allowed_providers",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default="[]",
            ),
        )
        # Bỏ server_default sau khi backfill xong — cột vẫn NOT NULL, giá trị mặc
        # định do code (model default=list) đảm nhiệm cho các insert sau này.
        op.alter_column("pricing_plans", "allowed_providers", server_default=None)


def downgrade() -> None:
    plan_cols = _columns("pricing_plans")
    if "allowed_providers" in plan_cols:
        op.drop_column("pricing_plans", "allowed_providers")

    bot_cols = _columns("bots")
    if "llm_model" in bot_cols:
        op.drop_column("bots", "llm_model")
    if "llm_provider" in bot_cols:
        op.drop_column("bots", "llm_provider")
