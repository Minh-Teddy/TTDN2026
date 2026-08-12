"""
app/integrations/base.py

Interface `Connector` mà MỌI adapter provider (CRM/ERP/POS) phải tuân theo, cùng các
hằng capability và lỗi chuẩn. Tool live & worker đồng bộ chỉ gọi qua interface này →
không phụ thuộc provider cụ thể. Xem KE_HOACH_TICH_HOP_CRM.md §3.2.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from typing import AsyncIterator

from app.integrations.schemas import InventoryItem, OrderInfo, ProductPage


class Capability:
    """Khả năng một provider có thể khai báo (khớp `IntegrationProvider.capabilities`)."""

    PRODUCTS = "products"
    INVENTORY = "inventory"
    ORDERS = "orders"
    REALTIME_STOCK = "realtime_stock"


class ConnectorError(RuntimeError):
    """Lỗi khi gọi provider — kèm status_code + body để log / map ra thông báo."""

    def __init__(self, message: str, status_code: int | None = None, body: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.body = body


class ProviderNotSupported(ConnectorError):
    """Chưa có adapter cho provider key này trong registry."""


class CapabilityNotSupported(ConnectorError):
    """Provider không hỗ trợ khả năng được yêu cầu (vd không có tồn kho realtime)."""


class OrderNotFound(ConnectorError):
    """Không tìm thấy đơn khớp mã + SĐT (KHÔNG phân biệt với 'không khớp' để tránh dò)."""


class Connector(ABC):
    """Adapter cho một provider. Một instance được bind credential của 1 `CrmConnection`.

    Lifecycle: tạo qua factory (`app.integrations.service.build_connector`) → dùng →
    `await aclose()`. Adapter có HTTP client riêng nên nhớ đóng.
    """

    key: str = ""                       # khớp IntegrationProvider.key, vd "own_crm"
    capabilities: frozenset[str] = frozenset()

    # Metadata catalog — dùng để seed `integration_providers` tự động khi khởi động
    # (thêm adapter mới = tự xuất hiện trong catalog admin). KHÔNG mutate các giá trị này.
    display_name: str = ""
    auth_type: str = "api_key"          # api_key | oauth2
    config_schema: dict = {}            # field tenant phải nhập khi connect (render form)

    def __init__(
        self,
        *,
        base_url: str | None,
        secret: str,
        config: dict | None = None,
        field_mapping: dict | None = None,
        transport=None,
    ):
        self.base_url = (base_url or "").rstrip("/")
        self.secret = secret                    # đã giải mã (api_key, hoặc JSON token)
        self.config = config or {}
        self.field_mapping = field_mapping or {}
        # transport: chỉ dùng trong test (httpx.MockTransport) để chặn gọi mạng thật.
        # Production luôn = None. Adapter truyền vào httpx.AsyncClient(transport=self._transport).
        self._transport = transport

    def supports(self, capability: str) -> bool:
        return capability in self.capabilities

    async def ensure_token(self) -> None:
        """Refresh OAuth token nếu sắp hết hạn. Mặc định no-op (api_key)."""
        return None

    async def aclose(self) -> None:
        """Đóng tài nguyên (HTTP client). Mặc định no-op."""
        return None

    @abstractmethod
    async def test_connection(self) -> bool:
        """Validate credential — gọi thử 1 endpoint nhẹ. True nếu kết nối OK."""

    @abstractmethod
    async def search_products(
        self,
        q: str = "",
        *,
        category: str | None = None,
        updated_after: datetime | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> ProductPage:
        ...

    @abstractmethod
    async def check_inventory(self, sku: str) -> InventoryItem:
        ...

    @abstractmethod
    async def lookup_order(self, order_code: str, phone: str) -> OrderInfo:
        """Tra đơn công khai — mã đơn + SĐT phải KHỚP. Không khớp -> OrderNotFound."""

    @abstractmethod
    def sync_products(self, since: datetime | None = None) -> AsyncIterator:
        """Async generator phát lần lượt từng `Product` thay đổi từ `since` (phân trang)."""
