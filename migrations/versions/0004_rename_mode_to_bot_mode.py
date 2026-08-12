"""Rename column bots.mode -> bots.bot_mode to avoid PostgreSQL reserved word conflict.

Revision ID: 0004
Revises: 0003
Create Date: 2026-06-08

PostgreSQL 15 has `mode()` as an ordered-set aggregate function. The column name
`mode` causes asyncpg to fail with "WITHIN GROUP is required for ordered-set
aggregate mode" when preparing SELECT statements. Use raw SQL with quoted identifier.
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0004"
down_revision: Union[str, None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Migration SỬA CHỮA + idempotent. Xử lý mọi trạng thái DB lệch nhau:
    #   - DB cũ còn cột `mode`            -> rename thành `bot_mode`.
    #   - DB bị mất các cột của 0003       -> thêm lại (ADD COLUMN IF NOT EXISTS).
    #   - DB đã đủ/đúng (fresh deploy)     -> mọi bước no-op.

    # 1) Nếu còn cột `mode` cũ -> đổi tên thành bot_mode (chỉ khi chưa có bot_mode).
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name = 'bots' AND column_name = 'mode'
            ) AND NOT EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name = 'bots' AND column_name = 'bot_mode'
            ) THEN
                ALTER TABLE bots RENAME COLUMN "mode" TO bot_mode;
            END IF;
        END $$;
        """
    )

    # 2) Đảm bảo đủ 7 cột Studio+KB trên `bots` (phòng khi 0003 bị áp dụng dở / bị drop tay).
    op.execute("ALTER TABLE bots ADD COLUMN IF NOT EXISTS bot_mode varchar(20) NOT NULL DEFAULT 'shared'")
    op.execute("ALTER TABLE bots ADD COLUMN IF NOT EXISTS dify_app_id varchar(64)")
    op.execute("ALTER TABLE bots ADD COLUMN IF NOT EXISTS dify_app_api_key_enc text")
    op.execute("ALTER TABLE bots ADD COLUMN IF NOT EXISTS dify_dataset_id varchar(64)")
    op.execute("ALTER TABLE bots ADD COLUMN IF NOT EXISTS template_id varchar(64)")
    op.execute("ALTER TABLE bots ADD COLUMN IF NOT EXISTS provision_status varchar(20) NOT NULL DEFAULT 'pending'")
    op.execute("ALTER TABLE bots ADD COLUMN IF NOT EXISTS provision_error text")


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name = 'bots' AND column_name = 'bot_mode'
            ) AND NOT EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name = 'bots' AND column_name = 'mode'
            ) THEN
                ALTER TABLE bots RENAME COLUMN bot_mode TO "mode";
            END IF;
        END $$;
        """
    )
