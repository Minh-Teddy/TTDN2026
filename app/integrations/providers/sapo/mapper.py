"""Map Sapo Admin API payloads to canonical integration schemas."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation

from app.integrations.schemas import InventoryItem, OrderInfo, Product


def map_product(raw: dict, *, variant: dict | None = None) -> Product:
    variant = variant or {}
    product_id = raw.get("id")
    variant_id = variant.get("id")
    sku = (
        variant.get("sku")
        or variant.get("code")
        or raw.get("code")
        or raw.get("sku")
        or variant_id
        or product_id
        or ""
    )
    name = raw.get("name") or raw.get("title") or ""
    variant_title = variant.get("title") or variant.get("name")
    if variant_title and str(variant_title).strip().casefold() not in {
        "default title",
        "mặc định",
    }:
        name = f"{name} - {variant_title}".strip(" -")

    return Product(
        sku=str(sku),
        name=name,
        description=raw.get("description") or raw.get("body_html"),
        price=to_decimal(variant.get("price", raw.get("price"))),
        currency=raw.get("currency") or "VND",
        category=(
            raw.get("product_type")
            or raw.get("category")
            or raw.get("collection")
        ),
        image_url=first_image(raw.get("images") or raw.get("image")),
        updated_at=parse_dt(
            variant.get("updated_at")
            or raw.get("updated_at")
            or raw.get("modified_on")
        ),
    )


def map_inventory(
    raw: dict, sku: str, *, product: dict | None = None
) -> InventoryItem:
    inventories = raw.get("inventories") or []
    if isinstance(inventories, list) and inventories:
        quantity = sum(
            max(0, to_int(item.get("on_hand", item.get("onHand", 0))))
            for item in inventories
            if isinstance(item, dict)
        )
        warehouse = (
            inventories[0].get("location_name")
            or inventories[0].get("branchName")
            if len(inventories) == 1
            else None
        )
    else:
        quantity = max(
            0,
            to_int(
                raw.get("inventory_quantity", raw.get("quantity", 0))
            ),
        )
        warehouse = raw.get("location_name") or raw.get("warehouse")
    return InventoryItem(
        sku=str(raw.get("sku") or sku),
        available=quantity > 0,
        quantity=quantity,
        warehouse=warehouse,
        updated_at=parse_dt(
            raw.get("updated_at")
            or (product or {}).get("updated_at")
        ),
    )


def map_order(raw: dict, order_code: str) -> OrderInfo:
    fulfillment = raw.get("fulfillment_status")
    financial = raw.get("financial_status")
    useful_fulfillment = (
        fulfillment
        if str(fulfillment or "").casefold()
        not in ("", "none", "unfulfilled", "not_fulfilled")
        else None
    )
    status_text = useful_fulfillment or financial or raw.get("status") or "unknown"
    return OrderInfo(
        order_code=str(
            raw.get("name")
            or raw.get("code")
            or raw.get("order_number")
            or order_code
        ),
        status=_status_slug(status_text),
        status_text=str(status_text),
        items_count=len(raw.get("line_items") or []) or None,
        total=to_decimal(raw.get("total_price", raw.get("total"))),
        currency=raw.get("currency") or "VND",
        auth_level="public",
    )


def order_phone(raw: dict) -> str:
    customer = raw.get("customer") or {}
    shipping = raw.get("shipping_address") or {}
    billing = raw.get("billing_address") or {}
    return str(
        customer.get("phone")
        or raw.get("phone")
        or shipping.get("phone")
        or billing.get("phone")
        or ""
    )


def phone_key(value: object) -> str:
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    return digits[-9:] if len(digits) >= 9 else digits


def first_image(images: object) -> str | None:
    if isinstance(images, dict):
        value = images.get("src") or images.get("url")
        return str(value) if value else None
    if isinstance(images, list) and images:
        first = images[0]
        if isinstance(first, dict):
            value = first.get("src") or first.get("url")
            return str(value) if value else None
        return str(first)
    return None


def _status_slug(value: object) -> str:
    text = str(value or "").casefold()
    if any(token in text for token in ("cancel", "hủy", "huỷ")):
        return "cancelled"
    if any(token in text for token in ("deliver", "complete", "success")):
        return "delivered"
    if any(token in text for token in ("ship", "fulfill")):
        return "shipping"
    if any(token in text for token in ("confirm", "paid")):
        return "confirmed"
    if any(token in text for token in ("pending", "open", "processing")):
        return "pending"
    return "unknown"


def to_int(value: object) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def to_decimal(value: object) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def parse_dt(value: object) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
