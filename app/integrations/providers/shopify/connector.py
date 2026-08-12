"""
Adapter Shopify (Admin API).

- Auth: API Key (X-Shopify-Access-Token)
- Endpoint: Admin REST API
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import AsyncIterator
from urllib.parse import parse_qs, urlparse

import httpx

from app.integrations.base import Capability, Connector, ConnectorError, OrderNotFound
from app.integrations.providers.shopify import mapper
from app.integrations.registry import register
from app.integrations.schemas import InventoryItem, OrderInfo, Product, ProductPage

logger = logging.getLogger(__name__)

API_VERSION = "2024-04"


def _norm(s: str) -> str:
    """Chuẩn hoá tên để so khớp: viết thường + gộp khoảng trắng."""
    return " ".join((s or "").lower().split())


def _match_by_name(items: list[Product], q: str) -> list[Product]:
    """Lọc biến thể khớp tên đầy đủ `q`. Ưu tiên khớp CHÍNH XÁC tên; nếu không có mới
    khớp chứa. Trả list (thường 1) để cô lập đúng biến thể cần gửi ảnh."""
    nq = _norm(q)
    exact = [it for it in items if _norm(it.name) == nq]
    if exact:
        return exact
    return [it for it in items if nq in _norm(it.name) or _norm(it.name) in nq]


@register
class ShopifyConnector(Connector):
    key = "shopify"
    display_name = "Shopify"
    auth_type = "api_key"
    capabilities = frozenset(
        {Capability.PRODUCTS, Capability.INVENTORY, Capability.ORDERS}
    )
    config_schema = {
        "fields": [
            {
                "key": "shop_domain",
                "label": "Shop Domain",
                "type": "text",
                "required": True,
                "secret": False,
                "placeholder": "Ví dụ: mystore.myshopify.com"
            },
            {
                "key": "access_token",
                "label": "Admin API Access Token",
                "type": "password",
                "required": True,
                "secret": True,
                "placeholder": "shpat_..."
            },
        ]
    }
    DEFAULT_TIMEOUT = 15.0
    SYNC_PAGE_SIZE = 50

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        domain = self.config.get("shop_domain", "").strip("/")
        if not domain.startswith("http"):
            domain = f"https://{domain}"
        self._base_url = self.base_url or domain
        self._client = httpx.AsyncClient(
            base_url=self._base_url,
            timeout=self.DEFAULT_TIMEOUT,
            limits=httpx.Limits(max_keepalive_connections=0),
            transport=self._transport,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    def _headers(self) -> dict:
        return {
            "X-Shopify-Access-Token": self.secret,
            "Content-Type": "application/json",
        }

    def _api_path(self, path: str) -> str:
        path = path.lstrip("/")
        return f"/admin/api/{API_VERSION}/{path}"

    async def test_connection(self) -> bool:
        try:
            resp = await self._client.get(
                self._api_path("shop.json"), headers=self._headers()
            )
            return resp.status_code == 200
        except httpx.HTTPError as exc:
            logger.warning("Shopify test_connection lỗi: %s", exc)
            return False

    async def search_products(
        self, q: str = "", *, category: str | None = None,
        updated_after: datetime | None = None, page: int = 1, page_size: int = 50,
    ) -> ProductPage:
        # Shopify REST lọc theo `title` = tên CHÍNH XÁC của PRODUCT (không tính tên biến
        # thể). Vd "The Complete Snowboard" khớp cả 5 biến thể, nhưng tên đầy đủ kèm biến
        # thể "The Complete Snowboard - Dawn" lại khớp 0 (Shopify không có product tên đó).
        items, next_link = await self._fetch_products(q, category, updated_after, page_size)

        # Fallback biến thể: khớp exact hụt + query có dạng "Sản phẩm - Biến thể" -> tách
        # phần gốc, tìm theo product, rồi lọc client-side đúng biến thể để cô lập 1 SP (gửi ảnh).
        # Thuần bổ sung: chỉ chạy khi kết quả rỗng nên KHÔNG đổi hành vi các query đang khớp.
        if not items and q and " - " in q:
            base = q.rsplit(" - ", 1)[0].strip()
            if base:
                base_items, next_link = await self._fetch_products(
                    base, category, updated_after, page_size
                )
                matched = _match_by_name(base_items, q)
                if matched:
                    items = matched

        # Lưu ý: Đồng bộ toàn bộ KB phải dùng sync_products (hỗ trợ next_link đầy đủ).
        # search_products phục vụ lookup chat, hỗ trợ has_more tương đối qua next_link.
        return ProductPage(items=items, page=page, page_size=page_size, has_more=bool(next_link))

    async def _fetch_products(
        self, q: str, category: str | None, updated_after: datetime | None, page_size: int
    ) -> tuple[list[Product], str | None]:
        """Gọi products.json với filter title/product_type. Trả (items, next_link)."""
        params: dict = {"limit": min(page_size, 250)}
        if q:
            params["title"] = q
        if updated_after:
            params["updated_at_min"] = updated_after.isoformat()
        if category:
            params["product_type"] = category

        data, next_link = await self._get_json_with_link(self._api_path("products.json"), params)
        raw_products = data.get("products") or []
        items: list[Product] = []
        for raw in raw_products:
            items.extend(mapper.map_products(raw))
        return items, next_link

    async def check_inventory(self, sku: str) -> InventoryItem:
        # Sử dụng REST API thay vì GraphQL để không đòi thêm scope `read_inventory`
        resp = await self._client.get(
            self._api_path("variants.json"),
            params={"sku": sku},
            headers=self._headers()
        )
        if resp.status_code >= 400:
             logger.warning("Shopify check_inventory lỗi: %s", resp.text[:300])
             return InventoryItem(sku=sku, available=False, quantity=0)
             
        variants = resp.json().get("variants") or []
        if not variants:
             return InventoryItem(sku=sku, available=False, quantity=0)
             
        var = variants[0]
        return mapper.map_inventory(var)

    async def lookup_order(self, order_code: str, phone: str) -> OrderInfo:
        # Search đơn hàng theo name (ví dụ: #1001)
        params = {"name": order_code, "status": "any"}
        data, _ = await self._get_json_with_link(self._api_path("orders.json"), params)
        
        orders = data.get("orders") or []
        for doc in orders:
            # Đối chiếu email trước (thường bắt buộc trên Shopify)
            order_email = (doc.get("email") or "").lower().strip()
            
            # Trích xuất số điện thoại (fallback)
            cust_phone = ""
            customer = doc.get("customer")
            if customer:
                cust_phone = customer.get("phone") or customer.get("default_address", {}).get("phone")
                
            billing_address = doc.get("billing_address")
            if not cust_phone and billing_address:
                cust_phone = billing_address.get("phone")
                
            shipping_address = doc.get("shipping_address")
            if not cust_phone and shipping_address:
                cust_phone = shipping_address.get("phone")
                
            input_clean = phone.strip().lower()
            
            matched = (
                (input_clean and "@" in input_clean and input_clean == order_email)
                or (input_clean and "@" not in input_clean and mapper.phone_key(input_clean) == mapper.phone_key(cust_phone))
            )
            
            if matched:
                return mapper.map_order(doc)
                
        raise OrderNotFound("Không tìm thấy đơn khớp mã đơn + email/sđt trên Shopify.")

    async def sync_products(self, since: datetime | None = None) -> AsyncIterator[Product]:
        params: dict = {"limit": self.SYNC_PAGE_SIZE}
        if since:
            params["updated_at_min"] = since.isoformat()
            
        path = self._api_path("products.json")
        while True:
            data, next_link = await self._get_json_with_link(path, params)
            raw_products = data.get("products") or []
            
            for raw in raw_products:
                for prod in mapper.map_products(raw):
                    yield prod
                    
            if not next_link:
                break
                
            # Đổi sang sử dụng page_info để fetch tiếp
            parsed_link = urlparse(next_link)
            qs = parse_qs(parsed_link.query)
            params = {"page_info": qs.get("page_info", [""])[0], "limit": self.SYNC_PAGE_SIZE}
            path = self._api_path("products.json")

    async def _get_json_with_link(self, path: str, params: dict | None = None) -> tuple[dict, str | None]:
        resp = await self._client.get(path, params=params or {}, headers=self._headers())
        if resp.status_code >= 400:
            logger.warning("shopify %s -> %s: %s", resp.request.url, resp.status_code, resp.text[:300])
            raise ConnectorError(f"Shopify lỗi {resp.status_code}", resp.status_code, resp.text[:500])
            
        data = resp.json()
        
        # Lấy link header để phân trang
        link_header = resp.headers.get("Link")
        next_link = None
        if link_header:
            links = link_header.split(",")
            for link in links:
                if 'rel="next"' in link:
                    next_link = link[link.find("<")+1:link.find(">")]
                    break
                    
        return data, next_link
