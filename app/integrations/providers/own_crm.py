"""
app/integrations/providers/own_crm.py

Adapter cho **CRM tự phát triển** (provider đầu tiên). Khớp ĐÚNG hợp đồng API ở
`docs/CRM_API_CONTRACT.md` — vì ta làm chủ CRM nên adapter gần như identity, không
cần field_mapping.

Auth: API key per-tenant qua header `Authorization: Bearer <key>` (secret = api_key).
"""

from __future__ import annotations

import logging
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import AsyncIterator

import httpx

from app.integrations.base import Capability, Connector, ConnectorError, OrderNotFound
from app.integrations.registry import register
from app.integrations.schemas import InventoryItem, OrderInfo, Product, ProductPage

logger = logging.getLogger(__name__)


@register
class OwnCrmConnector(Connector):
    key = "own_crm"
    display_name = "CRM nội bộ"
    auth_type = "api_key"
    capabilities = frozenset(
        {Capability.PRODUCTS, Capability.INVENTORY, Capability.ORDERS, Capability.REALTIME_STOCK}
    )
    config_schema = {
        "fields": [
            {"key": "base_url", "label": "URL CRM", "type": "url", "required": True,
             "placeholder": "https://crm.cuaban.vn"},
            {"key": "api_key", "label": "API key (Bearer)", "type": "password",
             "required": True, "secret": True},
        ]
    }

    DEFAULT_TIMEOUT = 15.0
    SYNC_PAGE_SIZE = 100

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        # max_keepalive_connections=0: tránh keep-alive bị NAT drop -> ReadTimeout treo
        # (cùng lý do với dify_dataset.py).
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=self.DEFAULT_TIMEOUT,
            headers={"Authorization": f"Bearer {self.secret}"},
            limits=httpx.Limits(max_keepalive_connections=0),
            transport=self._transport,  # None ở prod; MockTransport khi test
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    # ----- API ------------------------------------------------------------

    async def test_connection(self) -> bool:
        try:
            resp = await self._client.get(
                "/api/chatbot/products", params={"page": 1, "page_size": 1}
            )
        except httpx.HTTPError as exc:
            logger.warning("Own CRM test_connection lỗi mạng: %s", exc)
            return False
        return resp.status_code == 200

    async def search_products(
        self,
        q: str = "",
        *,
        category: str | None = None,
        updated_after: datetime | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> ProductPage:
        params: dict = {"page": page, "page_size": page_size}
        if q:
            params["q"] = q
        if category:
            params["category"] = category
        if updated_after:
            params["updated_after"] = updated_after.isoformat()

        data = await self._get_json("/api/chatbot/products", params)
        return ProductPage(
            items=[self._to_product(it) for it in data.get("items", [])],
            page=int(data.get("page", page)),
            page_size=int(data.get("page_size", page_size)),
            has_more=bool(data.get("has_more", False)),
        )

    async def check_inventory(self, sku: str) -> InventoryItem:
        d = await self._get_json("/api/chatbot/inventory", {"sku": sku})
        qty = int(d.get("quantity", 0) or 0)
        return InventoryItem(
            sku=d.get("sku", sku),
            available=bool(d.get("available", qty > 0)),
            quantity=qty,
            warehouse=d.get("warehouse"),
            updated_at=_parse_dt(d.get("updated_at")),
        )

    async def lookup_order(self, order_code: str, phone: str) -> OrderInfo:
        resp = await self._client.get(
            "/api/chatbot/orders/lookup",
            params={"order_code": order_code, "phone": phone},
        )
        if resp.status_code == 404:
            raise OrderNotFound("Không tìm thấy đơn khớp mã đơn + số điện thoại.")
        d = self._json_or_raise(resp)
        return OrderInfo(
            order_code=d.get("order_code", order_code),
            status=d.get("status", "unknown"),
            status_text=d.get("status_text"),
            eta=d.get("eta"),
            items_count=d.get("items_count"),
            total=_to_decimal(d.get("total")),
            currency=d.get("currency", "VND"),
            auth_level=d.get("auth_level", "public"),
        )

    async def sync_products(self, since: datetime | None = None) -> AsyncIterator[Product]:
        page = 1
        while True:
            result = await self.search_products(
                updated_after=since, page=page, page_size=self.SYNC_PAGE_SIZE
            )
            for product in result.items:
                yield product
            if not result.has_more or not result.items:
                break
            page += 1

    # ----- helpers --------------------------------------------------------

    async def _get_json(self, path: str, params: dict) -> dict:
        resp = await self._client.get(path, params=params)
        return self._json_or_raise(resp)

    @staticmethod
    def _json_or_raise(resp: httpx.Response) -> dict:
        if resp.status_code >= 400:
            logger.warning("Own CRM %s -> %s: %s", resp.request.url, resp.status_code, resp.text[:300])
            raise ConnectorError(
                f"Own CRM lỗi {resp.status_code}", resp.status_code, resp.text[:500]
            )
        try:
            return resp.json()
        except ValueError:
            return {}

    def _to_product(self, it: dict) -> Product:
        return Product(
            sku=it.get("sku", ""),
            name=it.get("name", ""),
            description=it.get("description"),
            usage=it.get("usage"),
            price=_to_decimal(it.get("price")),
            currency=it.get("currency", "VND"),
            category=it.get("category"),
            image_url=it.get("image_url"),
            updated_at=_parse_dt(it.get("updated_at")),
        )


def _to_decimal(value) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _parse_dt(value) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
