"""
app/integrations/schemas.py

Canonical model — hợp đồng dữ liệu NỘI BỘ mà phần AI (tool/worker) làm việc. Mọi
adapter map dữ liệu provider (CRM/ERP/POS) về các model này → AI không biết schema
riêng của từng hệ thống. Xem KE_HOACH_TICH_HOP_CRM.md §6.4.

Pydantic v2.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel


class Product(BaseModel):
    sku: str
    name: str
    description: str | None = None
    usage: str | None = None            # công dụng / cách dùng
    price: Decimal | None = None
    currency: str = "VND"
    category: str | None = None
    image_url: str | None = None
    image_urls: list[str] = []  # tối đa 3 ảnh (hiện chỉ KiotViet map field này; provider khác giữ image_url đơn)
    updated_at: datetime | None = None


class ProductPage(BaseModel):
    """Một trang kết quả sản phẩm (phân trang để sync/search)."""

    items: list[Product] = []
    page: int = 1
    page_size: int = 50
    has_more: bool = False


class InventoryItem(BaseModel):
    sku: str
    available: bool
    quantity: int = 0
    warehouse: str | None = None
    updated_at: datetime | None = None


class OrderInfo(BaseModel):
    order_code: str
    status: str                         # pending | confirmed | shipping | delivered | cancelled…
    status_text: str | None = None      # nhãn hiển thị tiếng Việt
    eta: str | None = None
    items_count: int | None = None
    total: Decimal | None = None
    currency: str = "VND"
    # public  = tra cứu công khai (mã đơn + SĐT khớp)
    # verified = đã xác thực OTP -> được trả thêm field cá nhân (giai đoạn 2)
    auth_level: str = "public"
