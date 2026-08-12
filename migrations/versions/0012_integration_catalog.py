"""integration catalog: providers + tenant connections (Connector Catalog)

Hai bảng mới cho module quản lý tích hợp (CRM/ERP/POS) — xem KE_HOACH_TICH_HOP_CRM.md:

  integration_providers  — catalog provider (dev seed, admin bật/tắt)
  crm_connections        — kết nối của tenant tới 1 provider; tối đa 1 active/tenant
                           (ép bằng partial unique index theo is_active)

Seed sẵn provider `own_crm` (CRM tự phát triển) — khớp adapter app/integrations/providers/own_crm.py.
Idempotent: kiểm tra bảng tồn tại trước khi tạo (theo lệ repo, xem 0006b/0008/0011).

Revision ID: 0012
Revises: 0011
Create Date: 2026-06-16
"""
import uuid
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0012"
down_revision: Union[str, None] = "0011"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    existing = set(insp.get_table_names())

    if "integration_providers" not in existing:
        op.create_table(
            "integration_providers",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("key", sa.String(50), nullable=False, unique=True),
            sa.Column("name", sa.String(255), nullable=False),
            sa.Column("logo_url", sa.String(500), nullable=True),
            sa.Column("auth_type", sa.String(20), nullable=False, server_default="api_key"),
            sa.Column("capabilities", postgresql.JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
            sa.Column("config_schema", postgresql.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
            sa.Column("platform_config", postgresql.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default=sa.text("0")),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        )
        op.create_index("ix_integration_providers_key", "integration_providers", ["key"])
        _seed_own_crm()

    if "crm_connections" not in existing:
        op.create_table(
            "crm_connections",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("customer_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("provider_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("base_url", sa.String(255), nullable=True),
            sa.Column("auth_secret_enc", sa.Text(), nullable=False),
            sa.Column("config", postgresql.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
            sa.Column("field_mapping", postgresql.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
            sa.Column("status", sa.String(20), nullable=False, server_default="not_connected"),
            sa.Column("last_error", sa.Text(), nullable=True),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("token_expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_sync_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.ForeignKeyConstraint(["customer_id"], ["customers.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["provider_id"], ["integration_providers.id"], ondelete="RESTRICT"),
        )
        op.create_index("ix_crm_connections_customer_id", "crm_connections", ["customer_id"])
        op.create_index("ix_crm_connections_provider_id", "crm_connections", ["provider_id"])
        # Tối đa 1 kết nối active / tenant.
        op.create_index(
            "uq_crm_connections_active",
            "crm_connections",
            ["customer_id"],
            unique=True,
            postgresql_where=sa.text("is_active"),
        )


def _seed_own_crm() -> None:
    providers = sa.table(
        "integration_providers",
        sa.column("id", postgresql.UUID(as_uuid=True)),
        sa.column("key", sa.String),
        sa.column("name", sa.String),
        sa.column("auth_type", sa.String),
        sa.column("capabilities", postgresql.JSONB),
        sa.column("config_schema", postgresql.JSONB),
        sa.column("enabled", sa.Boolean),
        sa.column("sort_order", sa.Integer),
    )
    op.bulk_insert(
        providers,
        [
            {
                "id": uuid.uuid4(),
                "key": "own_crm",
                "name": "CRM nội bộ",
                "auth_type": "api_key",
                "capabilities": ["products", "inventory", "orders", "realtime_stock"],
                "config_schema": {
                    "fields": [
                        {
                            "key": "base_url",
                            "label": "URL CRM",
                            "type": "url",
                            "required": True,
                            "placeholder": "https://crm.cuaban.vn",
                        },
                        {
                            "key": "api_key",
                            "label": "API key (Bearer)",
                            "type": "password",
                            "required": True,
                            "secret": True,
                        },
                    ]
                },
                "enabled": True,
                "sort_order": 0,
            }
        ],
    )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    existing = set(insp.get_table_names())

    if "crm_connections" in existing:
        op.drop_index("uq_crm_connections_active", table_name="crm_connections")
        op.drop_index("ix_crm_connections_provider_id", table_name="crm_connections")
        op.drop_index("ix_crm_connections_customer_id", table_name="crm_connections")
        op.drop_table("crm_connections")
    if "integration_providers" in existing:
        op.drop_index("ix_integration_providers_key", table_name="integration_providers")
        op.drop_table("integration_providers")
