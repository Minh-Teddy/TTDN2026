"""
Adapter KiotViet (Public API).

- Auth: OAuth2 client_credentials.
    POST https://id.kiotviet.vn/connect/token
      grant_type=client_credentials, client_id, client_secret, scopes=PublicApi.Access
  -> access_token (sống ~24h). Mọi request kèm header:
      Authorization: Bearer <token>
      Retailer: <ten_gian_hang>
- Base URL API: https://public.kiotapi.com
- Endpoint: GET /products (tồn = onHand theo chi nhánh trong product),
  tra đơn: GET /orders/code/{DH} hoặc /invoices/code/{HD} (SĐT trong khối delivery).

secret (giải mã) = JSON {"client_id": "...", "client_secret": "..."}
config = {"retailer": "<ten_gian_hang>"}

Field map (đã verify dữ liệu thật) nằm ở mapper.py.
"""

from __future__ import annotations

import json
import logging
import re
import time
import unicodedata
from datetime import datetime
from typing import AsyncIterator, NamedTuple

import httpx

from app.integrations.base import Capability, Connector, ConnectorError, OrderNotFound
from app.integrations.providers.kiotviet import mapper
from app.integrations.registry import register
from app.integrations.schemas import InventoryItem, OrderInfo, Product, ProductPage

logger = logging.getLogger(__name__)

TOKEN_URL = "https://id.kiotviet.vn/connect/token"
KIOT_SCOPES = "PublicApi.Access"

# Cache token theo client_id ở mức module: connector dựng MỚI mỗi request rồi aclose()
# ngay, nên cache tránh gọi token-endpoint mỗi tin nhắn (token KiotViet sống ~24h).
_TOKEN_CACHE: dict[str, tuple[str, float]] = {}
_TOKEN_SKEW = 60.0


class _OrderKind(NamedTuple):
    path: str            # endpoint tra theo mã
    include_param: str   # param kèm thông tin giao hàng
    delivery_key: str    # khối chứa SĐT + trạng thái giao
    details_key: str     # danh sách dòng hàng (đếm số mặt hàng)


_ORDER = _OrderKind("/orders/code", "includeOrderDelivery", "orderDelivery", "orderDetails")
_INVOICE = _OrderKind("/invoices/code", "includeInvoiceDelivery", "invoiceDelivery", "invoiceDetails")


@register
class KiotVietConnector(Connector):
    key = "kiotviet"
    display_name = "KiotViet"
    auth_type = "oauth2"
    capabilities = frozenset(
        {Capability.PRODUCTS, Capability.INVENTORY, Capability.ORDERS, Capability.REALTIME_STOCK}
    )
    config_schema = {
        "fields": [
            {"key": "retailer", "label": "Tên gian hàng (Retailer)", "type": "text",
             "required": True, "placeholder": "phần trước .kiotviet.vn, vd: tqtoanshop"},
            {"key": "client_id", "label": "Client ID", "type": "text", "required": True, "secret": True},
            {"key": "client_secret", "label": "Client Secret", "type": "password",
             "required": True, "secret": True},
        ]
    }
    DEFAULT_TIMEOUT = 15.0
    BASE = "https://public.kiotapi.com"
    SYNC_PAGE_SIZE = 100

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._retailer = self.config.get("retailer", "")
        self._token: str | None = None
        self._client = httpx.AsyncClient(
            base_url=self.base_url or self.BASE,
            timeout=self.DEFAULT_TIMEOUT,
            limits=httpx.Limits(max_keepalive_connections=0),
            transport=self._transport,  # đừng xoá — để test inject MockTransport
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    # ----- OAuth ----------------------------------------------------------

    async def ensure_token(self) -> None:
        """Đảm bảo có access_token còn hạn (cache module-level theo client_id)."""
        try:
            creds = json.loads(self.secret)
        except (json.JSONDecodeError, TypeError):
            raise ConnectorError("secret KiotViet phải là JSON {client_id, client_secret}")
        client_id = creds.get("client_id", "")
        now = time.time()
        cached = _TOKEN_CACHE.get(client_id)
        if cached and cached[1] - _TOKEN_SKEW > now:
            self._token = cached[0]
            return
        self._token = await self._fetch_token(client_id, creds.get("client_secret", ""))

    async def _fetch_token(self, client_id: str, client_secret: str) -> str:
        try:
            resp = await self._client.post(
                TOKEN_URL,
                data={
                    "grant_type": "client_credentials",
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "scopes": KIOT_SCOPES,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
        except httpx.HTTPError as exc:
            raise ConnectorError(f"KiotViet không lấy được token: {exc}") from exc
        if resp.status_code >= 400:
            raise ConnectorError(
                f"KiotViet xác thực thất bại ({resp.status_code})", resp.status_code, resp.text[:500]
            )
        token = (resp.json() or {}).get("access_token")
        if not token:
            raise ConnectorError("KiotViet token rỗng trong phản hồi.")
        expires_in = float(resp.json().get("expires_in") or 3600)
        _TOKEN_CACHE[client_id] = (token, time.time() + expires_in)
        return token

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self._token}", "Retailer": self._retailer}

    # ----- API ------------------------------------------------------------

    async def test_connection(self) -> bool:
        try:
            await self.ensure_token()
            resp = await self._client.get(
                "/products", params={"pageSize": 1, "currentItem": 0}, headers=self._headers()
            )
        except (httpx.HTTPError, ConnectorError) as exc:
            logger.warning("KiotViet test_connection lỗi: %s", exc)
            return False
        return resp.status_code == 200

    async def search_products(
        self, q: str = "", *, category: str | None = None,
        updated_after: datetime | None = None, page: int = 1, page_size: int = 50,
    ) -> ProductPage:
        await self.ensure_token()
        current_item = max(0, page - 1) * page_size
        # KiotViet KHÔNG search theo tên ở server -> khi có q, kéo cửa sổ rộng rồi lọc client-side.
        fetch_size = max(page_size, 100) if q else page_size
        params: dict = {"pageSize": fetch_size, "currentItem": current_item, "includeInventory": "true"}
        if updated_after:
            params["lastModifiedFrom"] = updated_after.isoformat()

        data = await self._get_json("/products", params)
        items = [mapper.map_product(it) for it in (data.get("data") or [])]
        total = int(data.get("total", 0) or 0)
        if q:
            items = _filter_by_name(items, q)
            has_more = False
        else:
            has_more = current_item + page_size < total
        return ProductPage(items=items, page=page, page_size=page_size, has_more=has_more)

    async def check_inventory(self, sku: str) -> InventoryItem:
        await self.ensure_token()
        product = await self._get_json(f"/products/code/{sku}", {"includeInventory": "true"})
        return mapper.map_inventory(product, sku)

    async def lookup_order(self, order_code: str, phone: str) -> OrderInfo:
        """Tra đơn công khai: mã DH (/orders) hoặc HD (/invoices) + SĐT phải KHỚP (chống dò)."""
        await self.ensure_token()
        code = (order_code or "").strip()
        up = code.upper()
        if up.startswith("HD"):
            kinds: tuple[_OrderKind, ...] = (_INVOICE,)
        elif up.startswith("DH"):
            kinds = (_ORDER,)
        else:
            kinds = (_ORDER, _INVOICE)

        for kind in kinds:
            doc = await self._fetch_order_doc(kind, code)
            if doc is None:
                continue
            delivery = doc.get(kind.delivery_key) or {}
            if mapper.phone_key(phone) != mapper.phone_key(delivery.get("contactNumber")):
                raise OrderNotFound("Không tìm thấy đơn khớp mã đơn + số điện thoại.")
            items = doc.get(kind.details_key) or []
            return mapper.map_order(doc, code, delivery=delivery, items_count=len(items))
        raise OrderNotFound("Không tìm thấy đơn khớp mã đơn + số điện thoại.")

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

    async def _fetch_order_doc(self, kind: _OrderKind, code: str) -> dict | None:
        resp = await self._client.get(
            f"{kind.path}/{code}", params={kind.include_param: "true"}, headers=self._headers()
        )
        if resp.status_code == 404:
            return None
        return self._json_or_raise(resp)

    async def _get_json(self, path: str, params: dict | None = None) -> dict:
        resp = await self._client.get(path, params=params or {}, headers=self._headers())
        return self._json_or_raise(resp)

    def _json_or_raise(self, resp: httpx.Response) -> dict:
        if resp.status_code >= 400:
            logger.warning("kiotviet %s -> %s: %s", resp.request.url, resp.status_code, resp.text[:300])
            raise ConnectorError(f"KiotViet lỗi {resp.status_code}", resp.status_code, resp.text[:500])
        try:
            return resp.json()
        except ValueError:
            return {}


def _strip_accents(s: str) -> str:
    """Bỏ dấu tiếng Việt (NFD + lọc combining mark; đ/Đ xử lý riêng vì không decompose)."""
    s = s.replace("đ", "d").replace("Đ", "D")
    s = unicodedata.normalize("NFD", s)
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def _filter_by_name(items: list[Product], q: str) -> list[Product]:
    """Khớp theo TỪ (đếm token của q trong tên) — bền với từ thừa do bộ tách từ khoá để lại.

    Accent-fold cả 2 chiều (q lẫn tên sản phẩm) trước khi so khớp: khách gõ không dấu
    ("quan tay") vẫn phải khớp được tên có dấu trong KiotViet ("Quần tây") — nếu không,
    chỉ những từ vốn không dấu (vd "nam") khớp được, dễ chọn nhầm sản phẩm khác có cùng
    từ chung đó (xem case "quần tây nam màu đen" lẫn "áo sơ mi nam màu đỏ caro").

    Chỉ trả về sản phẩm có điểm khớp CAO NHẤT: nếu "Mũ lưỡi trai unisex" khớp 3/3 token
    còn "Giày lưỡi nam da bò" chỉ khớp 1/3, kết quả chỉ gồm sản phẩm đầu — tránh bot
    hỏi lại không cần thiết khi đã có winner rõ ràng. Khi nhiều SP cùng điểm tối đa, tất
    cả đều được trả về (đúng — lúc đó mới cần hỏi lại để xác nhận).
    """
    tokens = [t for t in re.split(r"\s+", _strip_accents(q.lower())) if len(t) >= 2]
    if not tokens:
        return items
    scored = [
        (sum(1 for t in tokens if t in _strip_accents((p.name or "").lower())), p)
        for p in items
    ]
    matched = [(score, p) for score, p in scored if score > 0]
    if not matched:
        return []
    max_score = max(score for score, _ in matched)
    return [p for score, p in sorted(matched, key=lambda x: -x[0]) if score == max_score]
