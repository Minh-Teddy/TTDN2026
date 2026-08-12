"""plan_model: gán model LLM theo gói (pricing_plans.llm_provider/llm_model)

Revision ID: 0006b
Revises: 0006
Create Date: 2026-06-09

Model gán theo gói (NULL = dùng default trong .env). Embedding KHÔNG per-gói.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0006b"
down_revision: Union[str, None] = "0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _existing_columns(table: str) -> set[str]:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    return {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    # Idempotent: trên DB từng deploy nhánh cũ (plan_model mang revision "0006"),
    # 2 cột này có thể đã tồn tại trước khi merge đổi số thành "0006b".
    cols = _existing_columns("pricing_plans")
    if "llm_provider" not in cols:
        op.add_column("pricing_plans", sa.Column("llm_provider", sa.String(100), nullable=True))
    if "llm_model" not in cols:
        op.add_column("pricing_plans", sa.Column("llm_model", sa.String(100), nullable=True))


def downgrade() -> None:
    cols = _existing_columns("pricing_plans")
    if "llm_model" in cols:
        op.drop_column("pricing_plans", "llm_model")
    if "llm_provider" in cols:
        op.drop_column("pricing_plans", "llm_provider")
