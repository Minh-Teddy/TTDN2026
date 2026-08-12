"""Sapo Admin API adapter."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
import unicodedata
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import AsyncIterator
from urllib.parse import urlparse

import httpx

from app.integrations.base import Capability, Connector, ConnectorError, OrderNotFound
from app.integrations.providers.sapo import mapper
from app.integrations.registry import register
from app.integrations.schemas import InventoryItem, OrderInfo, Product, ProductPage

logger = logging.getLogger(__name__)


@register
class SapoConnector(Connector):
    key = "sapo"
    display_name = "Sapo"
    auth_type = "api_key"
    capabilities = frozenset(
        {
            Capability.PRODUCTS,
            Capability.INVENTORY,
            Capability.ORDERS,
            Capability.REALTIME_STOCK,
        }
    )
    config_schema = {
        "fields": [
            {
                "key": "base_url",
                "label": "URL cửa hàng (https://<store>.mysapo.net)",
                "type": "url",
                "required": True,
            },
            {
                "key": "api_key",
                "label": "API key",
                "type": "text",
                "required": True,
                "secret": True,
            },
            {
                "key": "secret",
                "label": "API secret",
                "type": "password",
                "required": True,
                "secret": True,
            },
        ]
    }

    DEFAULT_TIMEOUT = 15.0
    PAGE_SIZE = 100
    MAX_SCAN_PAGES = 50
    MAX_RETRIES = 3
    RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._credential_error: str | None = None
        try:
            self.base_url = normalize_base_url(self.base_url)
        except ConnectorError as exc:
            self._credential_error = str(exc)
        auth_header = self._build_auth_header()
        self._client = httpx.AsyncClient(
            base_url=self.base_url or "https://invalid.mysapo.net",
            timeout=self.DEFAULT_TIMEOUT,
            headers={"Authorization": auth_header} if auth_header else {},
            limits=httpx.Limits(max_keepalive_connections=0),
            transport=self._transport,
        )

    def _build_auth_header(self) -> str | None:
        if self._credential_error:
            return None
        try:
            creds = json.loads(self.secret)
        except (json.JSONDecodeError, TypeError):
            self._credential_error = "Credential Sapo phải là JSON {api_key, secret}."
            return None
        api_key = str(creds.get("api_key") or "").strip()
        api_secret = str(
            creds.get("secret") or creds.get("api_secret") or ""
        ).strip()
        if not api_key:
            self._credential_error = "Thiếu API key của Sapo."
            return None
        if not api_secret:
            self._credential_error = "Thiếu API secret của Sapo."
            return None
        token = base64.b64encode(f"{api_key}:{api_secret}".encode()).decode()
        return f"Basic {token}"

    def _validate_credentials(self) -> None:
        if self._credential_error:
            raise ConnectorError(self._credential_error)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def test_connection(self) -> bool:
        try:
            await self._get_json(
                "/admin/products.json", {"limit": 1, "page": 1}
            )
            return True
        except ConnectorError as exc:
            logger.warning("Sapo test_connection lỗi: %s", exc)
            return False

    async def search_products(
        self,
        q: str = "",
        *,
        category: str | None = None,
        updated_after: datetime | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> ProductPage:
        page = max(1, page)
        page_size = max(1, min(page_size, self.PAGE_SIZE))

        if not q and not category:
            raw_products = await self._fetch_products_page(
                page, page_size, updated_after
            )
            items = self._map_products(raw_products)
            return ProductPage(
                items=items,
                page=page,
                page_size=page_size,
                has_more=len(raw_products) >= page_size,
            )

        matches: dict[str, tuple[int, Product]] = {}
        current_page = page
        scanned = 0
        while scanned < self.MAX_SCAN_PAGES:
            raw_products = await self._fetch_products_page(
                current_page, self.PAGE_SIZE, updated_after
            )
            if not raw_products:
                break
            for product in self._map_products(raw_products):
                score = _product_score(product, q, category)
                if score is not None:
                    key = _product_key(product)
                    previous = matches.get(key)
                    if previous is None or score > previous[0]:
                        matches[key] = (score, product)
            if len(raw_products) < self.PAGE_SIZE:
                break
            current_page += 1
            scanned += 1

        ranked = sorted(
            matches.values(), key=lambda item: (-item[0], item[1].name.lower())
        )
        items = [product for _, product in ranked[:page_size]]
        return ProductPage(
            items=items, page=page, page_size=page_size, has_more=False
        )

    async def check_inventory(self, sku: str) -> InventoryItem:
        wanted = (sku or "").strip().casefold()
        if not wanted:
            raise ConnectorError("Thiếu SKU sản phẩm Sapo.")

        for page in range(1, self.MAX_SCAN_PAGES + 1):
            raw_products = await self._fetch_products_page(page, self.PAGE_SIZE)
            for product in raw_products:
                for variant in product.get("variants") or []:
                    if str(variant.get("sku") or "").strip().casefold() == wanted:
                        return mapper.map_inventory(
                            variant, sku, product=product
                        )
            if len(raw_products) < self.PAGE_SIZE:
                break
        raise ConnectorError(f"Sapo không tìm thấy SKU {sku}")

    async def lookup_order(self, order_code: str, phone: str) -> OrderInfo:
        code = (order_code or "").strip()
        if not code or len(mapper.phone_key(phone)) < 9:
            raise OrderNotFound(
                "Không tìm thấy đơn hàng phù hợp với thông tin đã cung cấp."
            )

        names = [code]
        if code.startswith("#"):
            names.append(code[1:])
        else:
            names.append(f"#{code}")

        seen: set[str] = set()
        for name in names:
            if name in seen:
                continue
            seen.add(name)
            data = await self._get_json(
                "/admin/orders.json", {"name": name, "limit": 50}
            )
            for order in data.get("orders") or []:
                if not _order_code_matches(order, code):
                    continue
                if mapper.phone_key(phone) != mapper.phone_key(
                    mapper.order_phone(order)
                ):
                    raise OrderNotFound(
                        "Không tìm thấy đơn hàng phù hợp với thông tin đã cung cấp."
                    )
                return mapper.map_order(order, code)

        raise OrderNotFound(
            "Không tìm thấy đơn hàng phù hợp với thông tin đã cung cấp."
        )

    async def sync_products(
        self, since: datetime | None = None
    ) -> AsyncIterator[Product]:
        seen: set[str] = set()
        for page in range(1, self.MAX_SCAN_PAGES + 1):
            raw_products = await self._fetch_products_page(
                page, self.PAGE_SIZE, since
            )
            if not raw_products:
                break
            for product in self._map_products(raw_products):
                key = _product_key(product)
                if product.sku and key not in seen:
                    seen.add(key)
                    yield product
            if len(raw_products) < self.PAGE_SIZE:
                break
        else:
            raise ConnectorError(
                "Sapo vượt giới hạn phân trang khi đồng bộ sản phẩm."
            )

    async def _fetch_products_page(
        self,
        page: int,
        limit: int,
        updated_after: datetime | None = None,
    ) -> list[dict]:
        params: dict[str, str | int] = {"page": page, "limit": limit}
        if updated_after:
            params["updated_at_min"] = updated_after.isoformat()
        data = await self._get_json("/admin/products.json", params)
        products = data.get("products") or []
        if not isinstance(products, list):
            raise ConnectorError("Sapo trả về danh sách sản phẩm không hợp lệ.")
        return products

    @staticmethod
    def _map_products(raw_products: list[dict]) -> list[Product]:
        items: list[Product] = []
        for raw in raw_products:
            variants = raw.get("variants") or []
            if variants:
                items.extend(
                    mapper.map_product(raw, variant=variant)
                    for variant in variants
                )
            else:
                items.append(mapper.map_product(raw))
        return items

    async def _get_json(
        self, path: str, params: dict | None = None
    ) -> dict:
        self._validate_credentials()
        response: httpx.Response | None = None
        for attempt in range(self.MAX_RETRIES + 1):
            try:
                response = await self._client.get(path, params=params or {})
            except httpx.HTTPError as exc:
                if attempt >= self.MAX_RETRIES:
                    raise ConnectorError(
                        f"Sapo không gọi được API: {exc}"
                    ) from exc
                await asyncio.sleep(0.25 * (2**attempt))
                continue

            if response.status_code not in self.RETRY_STATUSES:
                break
            if attempt >= self.MAX_RETRIES:
                break
            await asyncio.sleep(_retry_delay(response, attempt))

        assert response is not None
        if response.status_code >= 400:
            logger.warning(
                "sapo %s -> %s",
                response.request.url.path,
                response.status_code,
            )
            raise ConnectorError(
                f"Sapo lỗi {response.status_code}",
                response.status_code,
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise ConnectorError(
                "Sapo trả về dữ liệu không phải JSON."
            ) from exc
        if not isinstance(data, dict):
            raise ConnectorError("Sapo trả về JSON không hợp lệ.")
        return data


def normalize_base_url(value: str | None) -> str:
    raw = (value or "").strip()
    if not raw:
        raise ConnectorError("Thiếu URL cửa hàng Sapo.")
    if "://" not in raw:
        raw = f"https://{raw}"
    parsed = urlparse(raw)
    host = (parsed.hostname or "").casefold()
    if parsed.scheme != "https" or not re.fullmatch(
        r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.mysapo\.net", host
    ):
        raise ConnectorError(
            "URL cửa hàng Sapo phải có dạng https://<store>.mysapo.net."
        )
    if parsed.username or parsed.password or parsed.port not in (None, 443):
        raise ConnectorError("URL cửa hàng Sapo không hợp lệ.")
    path = parsed.path.rstrip("/")
    if path not in ("", "/admin"):
        raise ConnectorError("URL cửa hàng Sapo không được chứa đường dẫn khác.")
    return f"https://{host}"


def normalize_text(value: object) -> str:
    text = " ".join(str(value or "").casefold().split())
    text = unicodedata.normalize("NFD", text)
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    return re.sub(r"[^\w\s-]", " ", text).strip()


def _product_score(
    product: Product, query: str, category: str | None
) -> int | None:
    if category and normalize_text(product.category) != normalize_text(category):
        return None
    q = normalize_text(query)
    if not q:
        return 1
    sku = normalize_text(product.sku)
    name = normalize_text(product.name)
    if q == sku:
        return 400
    if q == name:
        return 300
    if name.startswith(q):
        return 250
    if q in name:
        return 200
    tokens = [token for token in q.split() if len(token) > 1]
    matched = sum(token in name for token in tokens)
    return 100 + matched if matched else None


def _product_key(product: Product) -> str:
    return normalize_text(product.sku) or normalize_text(product.name)


def _order_code_matches(order: dict, code: str) -> bool:
    wanted = code.lstrip("#").casefold()
    candidates = (
        order.get("name"),
        order.get("code"),
        order.get("order_number"),
        order.get("id"),
    )
    return any(
        str(value or "").lstrip("#").casefold() == wanted
        for value in candidates
    )


def _retry_delay(response: httpx.Response, attempt: int) -> float:
    retry_after = response.headers.get("Retry-After")
    if retry_after:
        try:
            return max(0.0, min(float(retry_after), 30.0))
        except ValueError:
            try:
                target = parsedate_to_datetime(retry_after)
                now = datetime.now(target.tzinfo)
                return max(0.0, min((target - now).total_seconds(), 30.0))
            except (TypeError, ValueError, OverflowError):
                pass
    return min(0.25 * (2**attempt), 2.0)
