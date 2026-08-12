"""
MẪU ADAPTER — copy cả thư mục này thành app/integrations/providers/<key>/ rồi điền.

CÁC BƯỚC:
  1) Đổi `key`, `display_name`, `auth_type`, `capabilities`, `config_schema` cho đúng hệ thống.
  2) Cài đặt 5 method: test_connection / search_products / check_inventory /
     lookup_order / sync_products  (+ ensure_token nếu OAuth).
  3) Mọi dữ liệu phải MAP về canonical (Product/InventoryItem/OrderInfo) — xem mapper.py.
  4) Bật dòng `@register` khi `python -m app.integrations.devcheck <key>` chạy sạch.

KHÔNG sửa file ngoài thư mục của bạn. Cần đổi core (base/schemas) -> báo lead, đừng tự sửa.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import AsyncIterator

import httpx

from app.integrations.base import Capability, Connector, ConnectorError, OrderNotFound
# from app.integrations.registry import register   # ← BẬT khi adapter chạy được
from app.integrations.schemas import InventoryItem, OrderInfo, Product, ProductPage

logger = logging.getLogger(__name__)


# @register   # ← BỎ COMMENT khi devcheck PASS (lúc đó adapter mới xuất hiện trong catalog)
class TemplateConnector(Connector):
    key = "template"                    # TODO: vd "kiotviet" (PHẢI trùng tên thư mục)
    display_name = "Tên hiển thị"       # TODO: vd "KiotViet"
    auth_type = "api_key"               # api_key | oauth2
    capabilities = frozenset({Capability.PRODUCTS})  # TODO: thêm INVENTORY/ORDERS/REALTIME_STOCK
    config_schema = {
        "fields": [
            {"key": "base_url", "label": "URL hệ thống", "type": "url", "required": True},
            {"key": "api_key", "label": "API key", "type": "password", "required": True, "secret": True},
        ]
    }

    DEFAULT_TIMEOUT = 15.0

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        # self.secret = khoá đã giải mã (api_key hoặc JSON {access_token, refresh_token}).
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=self.DEFAULT_TIMEOUT,
            headers={"Authorization": f"Bearer {self.secret}"},  # TODO: chỉnh theo hệ thống
            limits=httpx.Limits(max_keepalive_connections=0),
            transport=self._transport,  # đừng xoá — để test inject MockTransport
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def ensure_token(self) -> None:
        # api_key: không cần. OAuth: refresh khi self.token_expires sắp hết (xem README).
        return None

    async def test_connection(self) -> bool:
        # TODO: gọi 1 endpoint nhẹ, trả True nếu 2xx.
        raise NotImplementedError("Cài đặt test_connection()")

    async def search_products(
        self,
        q: str = "",
        *,
        category: str | None = None,
        updated_after: datetime | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> ProductPage:
        # TODO: gọi API danh sách sản phẩm -> map mỗi item về Product (xem mapper.map_product).
        raise NotImplementedError("Cài đặt search_products()")

    async def check_inventory(self, sku: str) -> InventoryItem:
        # TODO: gọi API tồn kho theo sku -> map về InventoryItem.
        raise NotImplementedError("Cài đặt check_inventory()")

    async def lookup_order(self, order_code: str, phone: str) -> OrderInfo:
        # TODO: tra đơn; KHÔNG khớp -> raise OrderNotFound(...). Lỗi hệ thống -> ConnectorError.
        raise NotImplementedError("Cài đặt lookup_order()")

    async def sync_products(self, since: datetime | None = None) -> AsyncIterator[Product]:
        # TODO: phân trang search_products và `yield` từng Product (đây là async generator).
        raise NotImplementedError("Cài đặt sync_products()")
        yield  # giữ để Python coi đây là generator (xoá khi đã viết yield thật)

    # ---- helper gọi API có xử lý lỗi (dùng lại trong các method trên) ----
    async def _get_json(self, path: str, params: dict | None = None) -> dict:
        resp = await self._client.get(path, params=params or {})
        if resp.status_code >= 400:
            logger.warning("%s %s -> %s: %s", self.key, path, resp.status_code, resp.text[:300])
            raise ConnectorError(f"{self.key} lỗi {resp.status_code}", resp.status_code, resp.text[:500])
        try:
            return resp.json()
        except ValueError:
            return {}
