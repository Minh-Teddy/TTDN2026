"""
app/integrations/seed.py — đảm bảo catalog `integration_providers` khớp các adapter đã
đăng ký. Gọi best-effort lúc admin khởi động (giống intake_store.ensure_seeded) để
own_crm (và adapter mới sau này) luôn xuất hiện, bất kể migration hay create_all.
"""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import app.integrations.providers  # noqa: F401 — đảm bảo adapter đã @register
from app.core.models import IntegrationProvider
from app.integrations.registry import all_connectors

logger = logging.getLogger(__name__)


async def ensure_providers_seeded(session: AsyncSession) -> None:
    """Thêm bản ghi catalog cho mỗi adapter chưa có (theo `key`), VÀ đồng bộ lại
    metadata (name/auth_type/capabilities/config_schema) cho row đã tồn tại theo
    đúng code hiện tại của adapter — adapter đổi config_schema (vd thêm/đổi field)
    mà không re-sync thì DB lưu schema cũ, form connect sẽ hiển thị/đóng gói sai
    (gặp thật với KiotViet: DB còn field "api_key" cũ trong khi code đã đổi thành
    "client_id"+"client_secret"). `enabled`/`sort_order`/`platform_config` do admin
    quản lý -> KHÔNG đụng tới khi đồng bộ."""
    rows = {
        row.key: row
        for row in (await session.execute(select(IntegrationProvider))).scalars().all()
    }
    added = updated = 0
    for key, cls in all_connectors().items():
        name = cls.display_name or key
        auth_type = cls.auth_type
        capabilities = sorted(cls.capabilities)
        config_schema = cls.config_schema or {}
        row = rows.get(key)
        if row is None:
            session.add(
                IntegrationProvider(
                    key=key,
                    name=name,
                    auth_type=auth_type,
                    capabilities=capabilities,
                    config_schema=config_schema,
                    enabled=True,
                )
            )
            added += 1
            continue
        if (row.name, row.auth_type, row.capabilities, row.config_schema) != (
            name, auth_type, capabilities, config_schema,
        ):
            row.name = name
            row.auth_type = auth_type
            row.capabilities = capabilities
            row.config_schema = config_schema
            updated += 1
    if added or updated:
        await session.commit()
        logger.info("Seeded %d, đồng bộ lại %d integration provider(s)", added, updated)
