"""zalo_user_accounts: nối bot với tài khoản Zalo CÁ NHÂN (non-official)

Revision ID: 0027
Revises: 0026
Create Date: 2026-07-13

Zalo cá nhân không có OAuth/token: đăng nhập bằng QUÉT QR -> lưu credential phiên
(cookie/imei/secretKey/userAgent) ĐÃ MÃ HOÁ. Định tuyến webhook theo `account_id`.
Upgrade idempotent (bỏ qua nếu bảng/index đã tồn tại) — đồng bộ style 0018.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0027"
down_revision: Union[str, None] = "0026"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    if "zalo_user_accounts" not in insp.get_table_names():
        op.create_table(
            "zalo_user_accounts",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column(
                "bot_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("bots.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("account_id", sa.String(length=64), nullable=False),
            sa.Column("display_name", sa.String(length=255), nullable=True),
            sa.Column("phone", sa.String(length=32), nullable=True),
            sa.Column("credential_enc", sa.Text(), nullable=True),
            sa.Column(
                "status",
                sa.String(length=20),
                nullable=False,
                server_default="pending",
            ),
            sa.Column("last_active_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
            ),
            sa.UniqueConstraint(
                "account_id", name="uq_zalo_user_accounts_account_id"
            ),
        )

    existing_indexes = {
        ix["name"] for ix in sa.inspect(bind).get_indexes("zalo_user_accounts")
    }
    if "ix_zalo_user_accounts_bot_id" not in existing_indexes:
        op.create_index(
            "ix_zalo_user_accounts_bot_id", "zalo_user_accounts", ["bot_id"]
        )
    if "ix_zalo_user_accounts_account_id" not in existing_indexes:
        op.create_index(
            "ix_zalo_user_accounts_account_id", "zalo_user_accounts", ["account_id"]
        )


def downgrade() -> None:
    bind = op.get_bind()
    if "zalo_user_accounts" not in sa.inspect(bind).get_table_names():
        return
    existing_indexes = {
        ix["name"] for ix in sa.inspect(bind).get_indexes("zalo_user_accounts")
    }
    if "ix_zalo_user_accounts_account_id" in existing_indexes:
        op.drop_index(
            "ix_zalo_user_accounts_account_id", table_name="zalo_user_accounts"
        )
    if "ix_zalo_user_accounts_bot_id" in existing_indexes:
        op.drop_index(
            "ix_zalo_user_accounts_bot_id", table_name="zalo_user_accounts"
        )
    op.drop_table("zalo_user_accounts")
