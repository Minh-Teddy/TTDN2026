"""zalo_oa_links: nối bot với Zalo OA (multi-tenant) + token per-OA

Revision ID: 0018
Revises: 0017
Create Date: 2026-06-29

Lịch sử: migration này từng được đánh số 0017 và đã deploy lên server test (tạo
bảng + đóng dấu alembic_version='0017'). Sau khi gộp nhánh, nó bị đổi số thành
0018 (message_quota chiếm 0017). Vì vậy upgrade phải idempotent: bỏ qua tạo
bảng/index nếu đã tồn tại.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0018"
down_revision: Union[str, None] = "0017"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    if "zalo_oa_links" not in insp.get_table_names():
        op.create_table(
            "zalo_oa_links",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column(
                "bot_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("bots.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("oa_id", sa.String(length=64), nullable=False),
            sa.Column("oa_name", sa.String(length=255), nullable=True),
            sa.Column("access_token_enc", sa.Text(), nullable=True),
            sa.Column("refresh_token_enc", sa.Text(), nullable=True),
            sa.Column("token_expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
            ),
            sa.UniqueConstraint("oa_id", name="uq_zalo_oa_links_oa_id"),
        )

    existing_indexes = {ix["name"] for ix in sa.inspect(bind).get_indexes("zalo_oa_links")}
    if "ix_zalo_oa_links_bot_id" not in existing_indexes:
        op.create_index("ix_zalo_oa_links_bot_id", "zalo_oa_links", ["bot_id"])
    if "ix_zalo_oa_links_oa_id" not in existing_indexes:
        op.create_index("ix_zalo_oa_links_oa_id", "zalo_oa_links", ["oa_id"])


def downgrade() -> None:
    bind = op.get_bind()
    if "zalo_oa_links" not in sa.inspect(bind).get_table_names():
        return
    existing_indexes = {ix["name"] for ix in sa.inspect(bind).get_indexes("zalo_oa_links")}
    if "ix_zalo_oa_links_oa_id" in existing_indexes:
        op.drop_index("ix_zalo_oa_links_oa_id", table_name="zalo_oa_links")
    if "ix_zalo_oa_links_bot_id" in existing_indexes:
        op.drop_index("ix_zalo_oa_links_bot_id", table_name="zalo_oa_links")
    op.drop_table("zalo_oa_links")
