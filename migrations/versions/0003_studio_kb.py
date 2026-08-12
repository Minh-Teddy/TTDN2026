"""studio_kb: KB-per-tenant + app-per-tenant (cột bots) + bảng knowledge_documents

Revision ID: 0003
Revises: 0002
Create Date: 2026-06-08

Thêm cho mỗi bot: mode (shared/dedicated), dify_app_id, dify_app_api_key_enc,
dify_dataset_id, template_id, provision_status, provision_error.
Cột app-* dành cho Đợt 2 (clone app) nhưng tạo sẵn trong cùng 1 migration.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: Union[str, None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("bots", sa.Column("bot_mode", sa.String(20), nullable=False, server_default="shared"))
    op.add_column("bots", sa.Column("dify_app_id", sa.String(64), nullable=True))
    op.add_column("bots", sa.Column("dify_app_api_key_enc", sa.Text(), nullable=True))
    op.add_column("bots", sa.Column("dify_dataset_id", sa.String(64), nullable=True))
    op.add_column("bots", sa.Column("template_id", sa.String(64), nullable=True))
    op.add_column(
        "bots",
        sa.Column("provision_status", sa.String(20), nullable=False, server_default="pending"),
    )
    op.add_column("bots", sa.Column("provision_error", sa.Text(), nullable=True))

    op.create_table(
        "knowledge_documents",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "bot_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("bots.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("dify_dataset_id", sa.String(64), nullable=True),
        sa.Column("dify_document_id", sa.String(64), nullable=True),
        sa.Column("batch", sa.String(64), nullable=True),
        sa.Column("source_type", sa.String(20), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("filename", sa.String(255), nullable=True),
        sa.Column("char_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(20), nullable=False, server_default="queued"),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_knowledge_documents_bot_id", "knowledge_documents", ["bot_id"])


def downgrade() -> None:
    op.drop_index("ix_knowledge_documents_bot_id", table_name="knowledge_documents")
    op.drop_table("knowledge_documents")
    for col in (
        "provision_error",
        "provision_status",
        "template_id",
        "dify_dataset_id",
        "dify_app_api_key_enc",
        "dify_app_id",
        "bot_mode",
    ):
        op.drop_column("bots", col)
