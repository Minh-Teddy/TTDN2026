"""
Map JSON THÔ của Shopify -> canonical model (Product / InventoryItem / OrderInfo).

Quy ước: tiền số nguyên/thập phân -> Decimal; thời gian -> datetime.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation
import re

from app.integrations.schemas import InventoryItem, OrderInfo, Product


def _strip_html(html: str | None) -> str | None:
    if not html:
        return None
    return re.sub(r"<[^>]+>", " ", html).strip() or None


def _status_slug(order_raw: dict) -> str:
    """Suy trạng thái máy (canonical) từ Shopify order."""
    if order_raw.get("cancelled_at"):
        return "cancelled"
    
    fulfillment = order_raw.get("fulfillment_status")
    if fulfillment == "fulfilled":
        return "delivered"
    elif fulfillment == "partial":
        return "shipping"
        
    financial = order_raw.get("financial_status")
    if financial in ("paid", "partially_paid", "authorized"):
        return "confirmed"
    
    return "pending"


def _status_text(order_raw: dict) -> str:
    if order_raw.get("cancelled_at"):
        return "Đã huỷ"
    
    fulfillment = order_raw.get("fulfillment_status")
    if fulfillment == "fulfilled":
        return "Đã giao hàng"
    elif fulfillment == "partial":
        return "Đang giao hàng"
        
    financial = order_raw.get("financial_status")
    if financial == "paid":
        return "Đã thanh toán (chờ giao)"
    
    return "Chờ xử lý"


def map_products(raw_product: dict) -> list[Product]:
    """Một product Shopify có thể có nhiều variants. Map mỗi variant -> 1 Product."""
    products = []
    title = raw_product.get("title") or ""
    body_html = raw_product.get("body_html") or ""
    product_type = raw_product.get("product_type")
    
    images = raw_product.get("images") or []
    image_url = first_image(images)
    
    updated_at = parse_dt(raw_product.get("updated_at") or raw_product.get("created_at"))
    
    variants = raw_product.get("variants") or []
    if not variants:
        return []
        
    for var in variants:
        var_title = var.get("title")
        full_name = f"{title} - {var_title}" if var_title and var_title != "Default Title" else title
        
        sku = var.get("sku")
        if not sku:
            sku = str(var.get("id") or "")
            
        products.append(Product(
            sku=str(sku),
            name=full_name,
            description=_strip_html(body_html),
            price=to_decimal(var.get("price")),
            currency="VND",
            category=product_type,
            image_url=image_url,
            updated_at=updated_at,
        ))
        
    return products


def map_inventory(variant_raw: dict) -> InventoryItem:
    """Tồn kho Shopify."""
    sku = str(variant_raw.get("sku") or variant_raw.get("id") or "")
    qty = int(variant_raw.get("inventory_quantity") or 0)
    
    return InventoryItem(
        sku=sku,
        available=qty > 0,
        quantity=qty,
        warehouse=None,
        updated_at=parse_dt(variant_raw.get("updated_at"))
    )


def map_order(raw: dict) -> OrderInfo:
    order_code = str(raw.get("name") or raw.get("id") or "")
    items = raw.get("line_items") or []
    currency = raw.get("currency") or "VND"
    
    return OrderInfo(
        order_code=order_code,
        status=_status_slug(raw),
        status_text=_status_text(raw),
        items_count=len(items) if items else None,
        total=to_decimal(raw.get("current_total_price") or raw.get("total_price")),
        currency=currency,
        auth_level="public",
    )


def phone_key(value) -> str:
    """Chuẩn hoá SĐT để so khớp: lấy chữ số, dùng 9 số cuối (bỏ khác biệt 0 / +84 / space)."""
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    return digits[-9:] if len(digits) >= 9 else digits


def first_image(images) -> str | None:
    if isinstance(images, list) and images:
        img = images[0]
        if isinstance(img, dict) and img.get("src"):
            return img.get("src")
    return None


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
