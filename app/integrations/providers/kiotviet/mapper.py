"""
Map JSON THÔ của KiotViet -> canonical model (Product / InventoryItem / OrderInfo).

Tách riêng để test bằng JSON mẫu (không gọi mạng). Field map theo dữ liệu THẬT đã probe:
- product:  code, name/fullName, basePrice, categoryName, description, images[], modifiedDate/createdDate
- inventory: product.inventories[] -> onHand theo chi nhánh (v1 trả TỔNG toàn shop)
- order:    /orders (DH) hoặc /invoices (HD); SĐT ở (order|invoice)Delivery.contactNumber;
            trạng thái ưu tiên trạng thái GIAO HÀNG (delivery.statusValue)

Quy ước: tiền số nguyên VND; thời gian -> datetime; không rò field gốc ra ngoài.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation

from app.integrations.schemas import InventoryItem, OrderInfo, Product

# Trạng thái đơn KiotViet (số) -> nhãn tiếng Việt (fallback khi không có statusValue).
# Mã số status KHÁC nghĩa giữa đơn đặt hàng và hoá đơn -> KHÔNG map số sang slug máy; thay
# vào đó suy slug từ chính nhãn `statusValue` (nguồn sự thật của KiotViet) ở _status_slug().
_ORDER_STATUS_TEXT: dict[int, str] = {
    1: "Phiếu tạm / chờ xử lý",
    2: "Đang giao hàng",
    3: "Hoàn thành",
    4: "Đã huỷ",
    5: "Đã xác nhận",
}


def _status_slug(status_text: str | None) -> str:
    """Suy trạng thái máy (canonical) từ nhãn tiếng Việt -> nhất quán với status_text."""
    t = (status_text or "").lower()
    if "hủy" in t or "huỷ" in t:
        return "cancelled"
    if "hoàn thành" in t or "đã giao" in t or "thành công" in t:
        return "delivered"
    if "đang giao" in t or "vận chuyển" in t:
        return "shipping"
    if "xác nhận" in t:
        return "confirmed"
    if "chờ" in t or "tạm" in t or "xử lý" in t or "mới" in t:
        return "pending"
    return "unknown"


def map_product(raw: dict) -> Product:
    return Product(
        sku=str(raw.get("code") or ""),
        name=raw.get("name") or raw.get("fullName") or "",
        description=raw.get("description"),
        price=to_decimal(raw.get("basePrice")),
        currency="VND",
        category=raw.get("categoryName"),
        image_url=first_image(raw.get("images")),
        image_urls=top_images(raw.get("images")),
        updated_at=parse_dt(raw.get("modifiedDate") or raw.get("createdDate")),
    )


def map_inventory(product_raw: dict, sku: str) -> InventoryItem:
    """Gộp tồn theo chi nhánh từ object product (KiotViet trả onHand trong inventories[])."""
    invs = product_raw.get("inventories") or []
    qty = sum(int(inv.get("onHand", 0) or 0) for inv in invs)
    # v1: tổng tồn toàn shop. Chỉ 1 chi nhánh -> ghi tên chi nhánh cho rõ.
    warehouse = invs[0].get("branchName") if len(invs) == 1 else None
    return InventoryItem(
        sku=str(product_raw.get("code") or sku),
        available=qty > 0,
        quantity=qty,
        warehouse=warehouse,
        updated_at=parse_dt(product_raw.get("modifiedDate") or product_raw.get("createdDate")),
    )


def map_order(raw: dict, order_code: str, *, delivery: dict | None, items_count: int) -> OrderInfo:
    delivery = delivery or {}
    # "Đơn tới đâu" -> ưu tiên trạng thái GIAO HÀNG; fallback trạng thái đơn/hoá đơn.
    status_text = (
        delivery.get("statusValue")
        or raw.get("statusValue")
        or _ORDER_STATUS_TEXT.get(to_int(raw.get("status")))
    )
    return OrderInfo(
        order_code=str(raw.get("code") or order_code),
        status=_status_slug(status_text),  # suy từ nhãn -> nhất quán với status_text
        status_text=status_text,
        items_count=items_count or None,
        total=to_decimal(raw.get("total")),
        currency="VND",
        auth_level="public",
    )


def phone_key(value) -> str:
    """Chuẩn hoá SĐT để so khớp: lấy chữ số, dùng 9 số cuối (bỏ khác biệt 0 / +84 / space)."""
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    return digits[-9:] if len(digits) >= 9 else digits


def first_image(images) -> str | None:
    if isinstance(images, list) and images:
        return str(images[0])
    return None


def top_images(images, limit: int = 3) -> list[str]:
    """KiotViet trả nhiều ảnh/sản phẩm (images[]) — lấy tối đa `limit` ảnh đầu."""
    if not isinstance(images, list):
        return []
    return [str(u) for u in images[:limit] if u]


def to_int(v) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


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
