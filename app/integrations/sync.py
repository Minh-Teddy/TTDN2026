from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.models import Bot, CrmConnection, IntegrationProvider, KnowledgeDocument
from app.core.native_rag import index_document
from app.integrations.schemas import Product
from app.integrations.service import build_connector

CRM_PRODUCT_SOURCE = "crm_product"


def render_product(product: Product) -> str:
    lines = [f"Sản phẩm: {product.name}".strip()]
    if product.sku:
        lines.append(f"Mã sản phẩm: {product.sku}")
    if product.category:
        lines.append(f"Danh mục: {product.category}")
    if product.price is not None:
        lines.append(f"Giá: {int(product.price):,} {product.currency}".replace(",", "."))
    if product.description:
        lines.append(f"Mô tả: {product.description}")
    if product.usage:
        lines.append(f"Công dụng / cách dùng: {product.usage}")
    return "\n".join(lines)


async def resync_products_to_kb(
    session: AsyncSession,
    bot: Bot,
    dataset_id: str | None,
    connection: CrmConnection,
    provider: IntegrationProvider,
) -> dict:
    """Synchronize CRM products into the native pgvector knowledge base."""
    old_docs = list((await session.execute(
        select(KnowledgeDocument).where(
            KnowledgeDocument.bot_id == bot.id,
            KnowledgeDocument.source_type == CRM_PRODUCT_SOURCE,
        )
    )).scalars().all())

    connector = build_connector(connection, provider)
    created = 0
    try:
        async for product in connector.sync_products():
            text = render_product(product)
            document = KnowledgeDocument(
                bot_id=bot.id,
                source_type=CRM_PRODUCT_SOURCE,
                title=(product.name or product.sku or "Sản phẩm")[:255],
                content=text,
                char_count=len(text),
                status="indexing",
            )
            session.add(document)
            await session.flush()
            await index_document(session, document, text)
            created += 1
    finally:
        await connector.aclose()

    deleted = 0
    if created:
        for document in old_docs:
            await session.delete(document)
            deleted += 1
    connection.last_sync_at = datetime.now(timezone.utc)
    connection.sync_started_at = None
    await session.commit()
    return {"synced": created, "deleted": deleted, "backend": "native"}
