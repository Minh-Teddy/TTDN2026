"""
Test mẫu cho adapter — chạy ĐƯỢC KHÔNG cần pytest:

    python app/integrations/providers/<key>/tests/test_adapter.py

(hoặc `pytest` nếu team đã cài). Khi copy sang thư mục của bạn, đổi `_template` -> `<key>`.

2 kiểu test:
  A. Test MAPPER bằng JSON mẫu (thuần, nhanh, nên có nhiều).
  B. Test CONNECTOR bằng httpx.MockTransport — KHÔNG gọi mạng thật.
"""

from __future__ import annotations

import asyncio

import httpx

from app.integrations.providers._template import connector as conn_mod
from app.integrations.providers._template import mapper


# ---- A. Test mapper (thuần) ----
def test_map_product():
    raw = {"sku": "SP001", "name": "Serum B5", "price": 250000, "description": "cấp ẩm"}
    p = mapper.map_product(raw)
    assert p.sku == "SP001"
    assert p.name == "Serum B5"
    assert int(p.price) == 250000


# ---- B. Test connector với MockTransport (không gọi mạng) ----
def _mock(handler):
    """Tạo connector trỏ vào MockTransport — chặn mọi request ra ngoài."""
    return conn_mod.TemplateConnector(  # TODO: đổi tên lớp theo adapter của bạn
        base_url="https://mock.test",
        secret="dummy",
        transport=httpx.MockTransport(handler),
    )


def test_check_inventory_mock():
    def handler(request: httpx.Request) -> httpx.Response:
        # Giả lập hệ thống trả về tồn kho
        return httpx.Response(200, json={"sku": "SP001", "quantity": 12, "available": True})

    async def run():
        c = _mock(handler)
        try:
            inv = await c.check_inventory("SP001")
            assert inv.quantity == 12 and inv.available is True
        finally:
            await c.aclose()

    asyncio.run(run())


if __name__ == "__main__":
    test_map_product()
    print("✓ test_map_product")
    try:
        test_check_inventory_mock()
        print("✓ test_check_inventory_mock")
    except NotImplementedError:
        print("… test_check_inventory_mock: chưa cài check_inventory() (bình thường khi mới bắt đầu)")
    print("Xong.")
