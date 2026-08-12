"""
Map dữ liệu THÔ của hệ thống nguồn -> canonical model (Product/InventoryItem/OrderInfo).

Tách riêng để dễ viết unit test (test mapper bằng JSON mẫu, không cần gọi mạng).
Quy ước:
- Tiền: số nguyên VND.
- Thời gian: datetime (parse ISO 8601).
- KHÔNG để rò field gốc của hệ thống ra ngoài — chỉ trả canonical.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation

from app.integrations.schemas import InventoryItem, OrderInfo, Product


def map_product(raw: dict) -> Product:
    # TODO: đổi các key dưới đây theo đúng JSON của hệ thống bạn.
    return Product(
        sku=str(raw.get("sku") or raw.get("code") or ""),
        name=raw.get("name") or "",
        description=raw.get("description"),
        usage=raw.get("usage"),
        price=to_decimal(raw.get("price")),
        currency=raw.get("currency", "VND"),
        category=raw.get("category"),
        image_url=raw.get("image_url"),
        updated_at=parse_dt(raw.get("updated_at") or raw.get("modifiedDate")),
    )


def map_inventory(raw: dict, sku: str) -> InventoryItem:
    qty = int(raw.get("quantity") or raw.get("onHand") or 0)
    return InventoryItem(
        sku=str(raw.get("sku") or sku),
        available=bool(raw.get("available", qty > 0)),
        quantity=qty,
        warehouse=raw.get("warehouse") or raw.get("branchName"),
        updated_at=parse_dt(raw.get("updated_at")),
    )


def map_order(raw: dict, order_code: str) -> OrderInfo:
    return OrderInfo(
        order_code=str(raw.get("order_code") or raw.get("code") or order_code),
        status=str(raw.get("status") or "unknown"),
        status_text=raw.get("status_text") or raw.get("statusValue"),
        eta=raw.get("eta"),
        items_count=raw.get("items_count"),
        total=to_decimal(raw.get("total")),
        currency=raw.get("currency", "VND"),
        auth_level="public",
    )


def to_decimal(v) -> Decimal | None:
    if v in (None, ""):
        return None
    try:
        return Decimal(str(v))
    except (InvalidOperation, ValueError):
        return None


def parse_dt(v) -> datetime | None:
    if not v:
        return None
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
