"""
Unit test adapter KiotViet — mapper (JSON mẫu thật) + connector (httpx.MockTransport,
không gọi mạng). Response mẫu dựng theo field THẬT đã probe.

Chạy: python app/integrations/providers/kiotviet/tests/test_adapter.py
(hoặc pytest). Viết kiểu sync (bọc asyncio.run) nên không cần pytest-asyncio.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys

import httpx

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "..", "..")))

from app.integrations.base import OrderNotFound  # noqa: E402
from app.integrations.providers.kiotviet import connector as conn_mod  # noqa: E402
from app.integrations.providers.kiotviet import mapper  # noqa: E402

RETAILER = "tqtoanshop"
SECRET = json.dumps({"client_id": "cid-123", "client_secret": "sec-xyz"})

PRODUCT_SAMPLE = {
    "code": "SP000001", "name": "Quần tuyết xanh", "fullName": "Quần tuyết xanh",
    "basePrice": 200000.0, "categoryName": "quần áo", "description": "Mô tả",
    "createdDate": "2026-06-17T10:00:00", "images": ["https://img/sp1.jpg"],
    "inventories": [{"branchId": 1, "branchName": "Chi nhánh trung tâm", "onHand": 2000}],
}


def _build(handler):
    conn_mod._TOKEN_CACHE.clear()
    return conn_mod.KiotVietConnector(
        base_url=None, secret=SECRET, config={"retailer": RETAILER},
        transport=httpx.MockTransport(handler),
    )


def _token(counter: list) -> httpx.Response:
    counter.append(1)
    return httpx.Response(200, json={"access_token": "tok-abc", "expires_in": 86400})


# ===== mapper (JSON mẫu) =====

def test_mapper_product():
    p = mapper.map_product(PRODUCT_SAMPLE)
    assert p.sku == "SP000001" and p.name == "Quần tuyết xanh"
    assert str(p.price) == "200000.0" and p.category == "quần áo"
    assert p.image_url == "https://img/sp1.jpg" and p.updated_at is not None


def test_mapper_inventory_single_and_multi():
    inv = mapper.map_inventory(PRODUCT_SAMPLE, "SP000001")
    assert inv.quantity == 2000 and inv.available and inv.warehouse == "Chi nhánh trung tâm"
    multi = dict(PRODUCT_SAMPLE, inventories=[{"branchName": "CN1", "onHand": 3}, {"branchName": "CN2", "onHand": 5}])
    inv2 = mapper.map_inventory(multi, "SP000001")
    assert inv2.quantity == 8 and inv2.warehouse is None


def test_mapper_phone_key_normalization():
    assert mapper.phone_key("+84909123456") == mapper.phone_key("0909123456")
    assert mapper.phone_key("0214324324") == "214324324"


def test_mapper_order_status_slug_consistent():
    # status (slug máy) suy từ nhãn thật, không lệch với status_text (vd hoá đơn đã huỷ).
    o = mapper.map_order({"code": "HD1", "status": 2, "total": 200000}, "HD1",
                         delivery={"contactNumber": "0909", "statusValue": "Đã hủy"}, items_count=1)
    assert o.status_text == "Đã hủy" and o.status == "cancelled"


# ===== connector (MockTransport) =====

def test_ensure_token_caches():
    calls: list = []

    def handler(req):
        if "connect/token" in str(req.url):
            return _token(calls)
        return httpx.Response(200, json={"data": [], "total": 0})

    async def run():
        c = _build(handler)
        try:
            await c.ensure_token()
            await c.ensure_token()
            assert c._token == "tok-abc"
        finally:
            await c.aclose()

    asyncio.run(run())
    assert len(calls) == 1


def test_search_products_pagination_and_headers():
    seen: dict = {}

    def handler(req):
        if "connect/token" in str(req.url):
            return httpx.Response(200, json={"access_token": "tok-abc", "expires_in": 86400})
        seen["headers"] = req.headers
        return httpx.Response(200, json={"total": 120, "data": [PRODUCT_SAMPLE]})

    async def run():
        c = _build(handler)
        try:
            return await c.search_products(page=1, page_size=50)
        finally:
            await c.aclose()

    page = asyncio.run(run())
    assert seen["headers"]["Retailer"] == RETAILER
    assert seen["headers"]["Authorization"] == "Bearer tok-abc"
    assert page.items[0].sku == "SP000001" and page.has_more is True


def test_search_products_token_match_ignores_filler():
    def handler(req):
        if "connect/token" in str(req.url):
            return httpx.Response(200, json={"access_token": "t", "expires_in": 86400})
        return httpx.Response(200, json={"total": 2, "data": [
            {"code": "SP000002", "name": "Áo thun", "basePrice": 99000}, PRODUCT_SAMPLE,
        ]})

    async def run():
        c = _build(handler)
        try:
            return await c.search_products("quần tuyết xanh cái", page_size=1)
        finally:
            await c.aclose()

    page = asyncio.run(run())
    assert page.items and page.items[0].sku == "SP000001"


def test_check_inventory():
    def handler(req):
        if "connect/token" in str(req.url):
            return httpx.Response(200, json={"access_token": "t", "expires_in": 86400})
        assert "/products/code/SP000001" in req.url.path
        return httpx.Response(200, json=PRODUCT_SAMPLE)

    async def run():
        c = _build(handler)
        try:
            return await c.check_inventory("SP000001")
        finally:
            await c.aclose()

    inv = asyncio.run(run())
    assert inv.quantity == 2000 and inv.available is True


def test_lookup_order_DH_delivery_status_and_mismatch():
    order = {"code": "DH000002", "status": 1, "statusValue": "Phiếu tạm",
             "orderDelivery": {"contactNumber": "0909123456", "statusValue": "Đang giao hàng"},
             "total": 360000, "orderDetails": [{}, {}]}
    seen: dict = {}

    def handler(req):
        if "connect/token" in str(req.url):
            return httpx.Response(200, json={"access_token": "t", "expires_in": 86400})
        seen["path"] = req.url.path
        return httpx.Response(200, json=order)

    async def run_ok():
        c = _build(handler)
        try:
            return await c.lookup_order("DH000002", "0909123456")
        finally:
            await c.aclose()

    o = asyncio.run(run_ok())
    assert seen["path"] == "/orders/code/DH000002"
    assert o.status_text == "Đang giao hàng" and o.status == "shipping"
    assert o.items_count == 2 and str(o.total) == "360000"

    async def run_mismatch():
        c = _build(handler)
        try:
            await c.lookup_order("DH000002", "0900000000")
        finally:
            await c.aclose()

    raised = False
    try:
        asyncio.run(run_mismatch())
    except OrderNotFound:
        raised = True
    assert raised


def test_lookup_order_HD_uses_invoices_and_phone_normalization():
    invoice = {"code": "HD000002", "statusValue": "Đang xử lý",
               "invoiceDelivery": {"contactNumber": "+84909123456", "statusValue": "Chờ xử lý"},
               "total": 200000, "invoiceDetails": [{}]}
    seen: dict = {}

    def handler(req):
        if "connect/token" in str(req.url):
            return httpx.Response(200, json={"access_token": "t", "expires_in": 86400})
        seen["path"] = req.url.path
        return httpx.Response(200, json=invoice)

    async def run():
        c = _build(handler)
        try:
            return await c.lookup_order("HD000002", "0909123456")
        finally:
            await c.aclose()

    o = asyncio.run(run())
    assert seen["path"] == "/invoices/code/HD000002"
    assert o.status_text == "Chờ xử lý" and o.status == "pending" and o.items_count == 1


def test_lookup_order_unknown_prefix_tries_both_then_404():
    paths: list = []

    def handler(req):
        if "connect/token" in str(req.url):
            return httpx.Response(200, json={"access_token": "t", "expires_in": 86400})
        paths.append(req.url.path)
        return httpx.Response(404, json={"message": "not found"})

    async def run():
        c = _build(handler)
        try:
            await c.lookup_order("ABC123", "0909123456")
        finally:
            await c.aclose()

    raised = False
    try:
        asyncio.run(run())
    except OrderNotFound:
        raised = True
    assert raised
    assert paths == ["/orders/code/ABC123", "/invoices/code/ABC123"]


def test_registered_in_catalog():
    from app.integrations.registry import available_keys
    import app.integrations.providers  # noqa: F401 — kích hoạt auto-discovery

    assert "kiotviet" in available_keys()


if __name__ == "__main__":
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except Exception as exc:  # noqa: BLE001
                failures += 1
                print(f"FAIL {name}: {exc!r}")
    print(json.dumps({"failed": failures}))
    sys.exit(1 if failures else 0)
