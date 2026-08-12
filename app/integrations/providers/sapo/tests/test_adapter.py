"""Mock tests for the Sapo adapter. No real network calls."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import sys
from datetime import datetime, timezone

import httpx

sys.path.insert(
    0,
    os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "..", "..", "..")
    ),
)

from app.integrations.base import ConnectorError, OrderNotFound  # noqa: E402
from app.integrations.providers.sapo import connector as connector_module  # noqa: E402
from app.integrations.providers.sapo import mapper  # noqa: E402

SECRET = json.dumps({"api_key": "ak-123", "secret": "sec-xyz"})
AUTH = "Basic " + base64.b64encode(b"ak-123:sec-xyz").decode()

PRODUCT = {
    "id": 1001,
    "name": "Áo thun xanh",
    "description": "Vải cotton",
    "product_type": "Áo",
    "images": [{"src": "https://img.example/aothun.jpg"}],
    "updated_at": "2026-06-17T10:00:00+07:00",
    "variants": [
        {
            "id": 2001,
            "sku": "SP-SAPO-001",
            "title": "Size M",
            "price": "150000",
            "inventory_quantity": 12,
            "updated_at": "2026-06-17T10:30:00+07:00",
        }
    ],
}

ORDER = {
    "id": 3001,
    "name": "#1001",
    "fulfillment_status": "shipping",
    "total_price": "300000",
    "currency": "VND",
    "customer": {"phone": "+84909123456"},
    "line_items": [{}, {}],
}


def _build(
    handler,
    *,
    secret: str = SECRET,
    base_url: str | None = "https://store.mysapo.net",
):
    return connector_module.SapoConnector(
        base_url=base_url,
        secret=secret,
        transport=httpx.MockTransport(handler),
    )


def test_mapper_product_inventory_and_order():
    product = mapper.map_product(PRODUCT, variant=PRODUCT["variants"][0])
    assert product.sku == "SP-SAPO-001"
    assert product.name == "Áo thun xanh - Size M"
    assert str(product.price) == "150000"
    assert product.image_url == "https://img.example/aothun.jpg"

    inventory = mapper.map_inventory(
        PRODUCT["variants"][0], "SP-SAPO-001", product=PRODUCT
    )
    assert inventory.quantity == 12 and inventory.available is True

    negative = mapper.map_inventory(
        {"sku": "NEG", "inventory_quantity": -3}, "NEG"
    )
    assert negative.quantity == 0 and negative.available is False

    multi = mapper.map_inventory(
        {
            "sku": "MULTI",
            "inventories": [
                {"branchName": "CN1", "onHand": 3},
                {"branchName": "CN2", "onHand": -2},
                {"branchName": "CN3", "onHand": 5},
            ],
        },
        "MULTI",
    )
    assert multi.quantity == 8 and multi.warehouse is None

    single = mapper.map_inventory(
        {
            "sku": "SINGLE",
            "inventories": [{"branchName": "CN1", "onHand": 4}],
        },
        "SINGLE",
    )
    assert single.quantity == 4 and single.warehouse == "CN1"

    order = mapper.map_order(ORDER, "1001")
    assert order.order_code == "#1001"
    assert order.status == "shipping"
    assert order.items_count == 2
    assert str(order.total) == "300000"

    payment_fallback = mapper.map_order(
        {
            "name": "#1002",
            "fulfillment_status": "unfulfilled",
            "financial_status": "paid",
        },
        "1002",
    )
    assert payment_fallback.status == "confirmed"
    assert payment_fallback.status_text == "paid"


def test_phone_normalization_and_fallback_locations():
    assert mapper.phone_key("+84909123456") == mapper.phone_key("0909123456")
    raw = {"shipping_address": {"phone": "0909123456"}}
    assert mapper.order_phone(raw) == "0909123456"


def test_auth_and_connection():
    seen = {}

    def handler(request):
        seen["auth"] = request.headers.get("Authorization")
        assert request.url.path == "/admin/products.json"
        return httpx.Response(200, json={"products": [PRODUCT]})

    async def run():
        connector = _build(handler)
        try:
            return await connector.test_connection()
        finally:
            await connector.aclose()

    assert asyncio.run(run()) is True
    assert seen["auth"] == AUTH


def test_base_url_normalization():
    for value in (
        "store.mysapo.net",
        "https://store.mysapo.net",
        "https://store.mysapo.net/admin",
        "https://store.mysapo.net/admin/",
    ):
        connector = _build(
            lambda request: httpx.Response(200, json={}),
            base_url=value,
        )
        try:
            assert connector.base_url == "https://store.mysapo.net"
        finally:
            asyncio.run(connector.aclose())


def test_invalid_credentials_fail_before_request():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={})

    async def run(secret=SECRET, base_url="https://store.mysapo.net"):
        connector = _build(handler, secret=secret, base_url=base_url)
        try:
            await connector.search_products()
        finally:
            await connector.aclose()

    cases = (
        ("not-json", "https://store.mysapo.net", "JSON"),
        (json.dumps({"secret": "x"}), "https://store.mysapo.net", "API key"),
        (json.dumps({"api_key": "x"}), "https://store.mysapo.net", "API secret"),
        (SECRET, None, "URL"),
        (SECRET, "https://example.com", "URL"),
        (SECRET, "https://store.mysapo.net/evil", "URL"),
    )
    for secret, base_url, expected in cases:
        try:
            asyncio.run(run(secret, base_url))
        except ConnectorError as exc:
            assert expected in str(exc)
            assert "sec-xyz" not in str(exc)
        else:
            raise AssertionError("Expected ConnectorError")
    assert calls == []


def test_api_secret_alias():
    alias_secret = json.dumps({"api_key": "ak-123", "api_secret": "sec-xyz"})
    connector = _build(
        lambda request: httpx.Response(200, json={}),
        secret=alias_secret,
    )
    try:
        assert connector._client.headers["Authorization"] == AUTH
    finally:
        asyncio.run(connector.aclose())


def test_search_products_accent_sku_category_and_later_page():
    calls = []
    first_page = [
        {
            "id": index,
            "name": f"Sản phẩm {index}",
            "product_type": "Khác",
            "variants": [{"sku": f"OTHER-{index}", "price": "1000"}],
        }
        for index in range(100)
    ]

    def handler(request):
        page = int(request.url.params["page"])
        calls.append(page)
        products = first_page if page == 1 else [PRODUCT]
        return httpx.Response(200, json={"products": products})

    async def run():
        connector = _build(handler)
        try:
            by_name = await connector.search_products(
                "ao thun xanh", category="ao", page_size=5
            )
            by_sku = await connector.search_products(
                "SP-SAPO-001", page_size=5
            )
            return by_name, by_sku
        finally:
            await connector.aclose()

    by_name, by_sku = asyncio.run(run())
    assert by_name.items[0].sku == "SP-SAPO-001"
    assert by_sku.items[0].sku == "SP-SAPO-001"
    assert 2 in calls


def test_search_ranking_and_deduplicates_variants():
    exact = dict(
        PRODUCT,
        id=1002,
        name="SP SAPO 001",
        variants=[
            {
                "id": 2002,
                "sku": "NAME-MATCH",
                "title": "Default Title",
                "price": "1000",
            }
        ],
    )
    duplicate = dict(PRODUCT)

    def handler(request):
        return httpx.Response(
            200, json={"products": [exact, PRODUCT, duplicate]}
        )

    async def run():
        connector = _build(handler)
        try:
            return await connector.search_products("SP-SAPO-001", page_size=10)
        finally:
            await connector.aclose()

    result = asyncio.run(run())
    assert result.items[0].sku == "SP-SAPO-001"
    assert [item.sku for item in result.items].count("SP-SAPO-001") == 1


def test_incremental_parameter():
    seen = {}

    def handler(request):
        seen["params"] = dict(request.url.params)
        return httpx.Response(200, json={"products": [PRODUCT]})

    async def run():
        connector = _build(handler)
        try:
            return await connector.search_products(
                updated_after=datetime(2026, 6, 1, tzinfo=timezone.utc)
            )
        finally:
            await connector.aclose()

    asyncio.run(run())
    assert "updated_at_min" in seen["params"]


def test_inventory_found_on_second_page_and_not_found():
    first_page = [
        {
            "id": index,
            "name": f"P{index}",
            "variants": [{"sku": f"OTHER-{index}", "inventory_quantity": 1}],
        }
        for index in range(100)
    ]

    def handler(request):
        page = int(request.url.params["page"])
        return httpx.Response(
            200, json={"products": first_page if page == 1 else [PRODUCT]}
        )

    async def run_found():
        connector = _build(handler)
        try:
            return await connector.check_inventory("SP-SAPO-001")
        finally:
            await connector.aclose()

    assert asyncio.run(run_found()).quantity == 12

    async def run_missing():
        connector = _build(
            lambda request: httpx.Response(200, json={"products": []})
        )
        try:
            await connector.check_inventory("MISSING")
        finally:
            await connector.aclose()

    try:
        asyncio.run(run_missing())
    except ConnectorError:
        return
    raise AssertionError("Expected ConnectorError")


def test_lookup_order_hash_variant_and_phone_mismatch():
    names = []

    def handler(request):
        name = request.url.params.get("name")
        names.append(name)
        if name == "#1001":
            return httpx.Response(200, json={"orders": [ORDER]})
        return httpx.Response(200, json={"orders": []})

    async def run_ok():
        connector = _build(handler)
        try:
            return await connector.lookup_order("1001", "0909123456")
        finally:
            await connector.aclose()

    result = asyncio.run(run_ok())
    assert result.order_code == "#1001"
    assert names == ["1001", "#1001"]

    async def run_bad_phone():
        connector = _build(handler)
        try:
            await connector.lookup_order("1001", "0900000000")
        finally:
            await connector.aclose()

    try:
        asyncio.run(run_bad_phone())
    except OrderNotFound as exc:
        assert "tồn tại" not in str(exc)
        return
    raise AssertionError("Expected OrderNotFound")


def test_retry_429_and_500_then_success():
    statuses = [429, 500, 200]

    def handler(request):
        status = statuses.pop(0)
        if status == 200:
            return httpx.Response(200, json={"products": [PRODUCT]})
        return httpx.Response(status, headers={"Retry-After": "0"})

    async def run():
        connector = _build(handler)
        try:
            return await connector.search_products()
        finally:
            await connector.aclose()

    page = asyncio.run(run())
    assert page.items and statuses == []


def test_request_errors_are_not_retried():
    for status in (400, 401, 403, 404):
        calls = []

        def handler(request):
            calls.append(1)
            return httpx.Response(status, text="request failed")

        async def run():
            connector = _build(handler)
            try:
                await connector.search_products()
            finally:
                await connector.aclose()

        try:
            asyncio.run(run())
        except ConnectorError as exc:
            assert exc.status_code == status
            assert len(calls) == 1
        else:
            raise AssertionError("Expected ConnectorError")


def test_all_transient_statuses_retry_and_exhaustion():
    original_sleep = connector_module.asyncio.sleep

    async def no_sleep(_delay):
        return None

    connector_module.asyncio.sleep = no_sleep
    try:
        for status in (502, 503, 504):
            statuses = [status, 200]

            def handler(request):
                current = statuses.pop(0)
                if current == 200:
                    return httpx.Response(200, json={"products": [PRODUCT]})
                return httpx.Response(current)

            async def run_success():
                connector = _build(handler)
                try:
                    return await connector.search_products()
                finally:
                    await connector.aclose()

            assert asyncio.run(run_success()).items
            assert statuses == []

        calls = []

        def always_503(request):
            calls.append(1)
            return httpx.Response(503)

        async def run_exhausted():
            connector = _build(always_503)
            try:
                await connector.search_products()
            finally:
                await connector.aclose()

        try:
            asyncio.run(run_exhausted())
        except ConnectorError as exc:
            assert exc.status_code == 503
            assert len(calls) == connector_module.SapoConnector.MAX_RETRIES + 1
        else:
            raise AssertionError("Expected ConnectorError")
    finally:
        connector_module.asyncio.sleep = original_sleep


def test_invalid_json_and_network_error():
    async def run_json():
        connector = _build(lambda request: httpx.Response(200, text="<html>"))
        try:
            await connector.search_products()
        finally:
            await connector.aclose()

    try:
        asyncio.run(run_json())
    except ConnectorError:
        pass
    else:
        raise AssertionError("Expected ConnectorError for invalid JSON")

    def network_handler(request):
        raise httpx.ConnectError("offline", request=request)

    async def run_network():
        connector = _build(network_handler)
        try:
            await connector.search_products()
        finally:
            await connector.aclose()

    try:
        asyncio.run(run_network())
    except ConnectorError:
        return
    raise AssertionError("Expected ConnectorError for network failure")


def test_search_stops_at_max_pages():
    calls = []
    full_page = [
        {
            "id": index,
            "name": f"Không khớp {index}",
            "variants": [{"sku": f"OTHER-{index}"}],
        }
        for index in range(100)
    ]

    def handler(request):
        calls.append(int(request.url.params["page"]))
        return httpx.Response(200, json={"products": full_page})

    async def run():
        connector = _build(handler)
        connector.MAX_SCAN_PAGES = 2
        try:
            return await connector.search_products("dien thoai samsung")
        finally:
            await connector.aclose()

    result = asyncio.run(run())
    assert result.items == []
    assert calls == [1, 2]


def test_lookup_order_rejects_short_phone_without_request():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json={"orders": [ORDER]})

    async def run():
        connector = _build(handler)
        try:
            await connector.lookup_order("1001", "1234")
        finally:
            await connector.aclose()

    try:
        asyncio.run(run())
    except OrderNotFound as exc:
        assert str(exc) == (
            "Không tìm thấy đơn hàng phù hợp với thông tin đã cung cấp."
        )
        assert calls == []
        return
    raise AssertionError("Expected OrderNotFound")


def test_sync_products_multiple_pages():
    calls = []
    full_page = [
        {
            "id": index,
            "name": f"Sản phẩm {index}",
            "variants": [{"sku": f"SKU-{index}", "price": "1000"}],
        }
        for index in range(100)
    ]

    def handler(request):
        page = int(request.url.params["page"])
        calls.append(page)
        products = full_page if page == 1 else [PRODUCT]
        return httpx.Response(200, json={"products": products})

    async def run():
        connector = _build(handler)
        try:
            return [product async for product in connector.sync_products()]
        finally:
            await connector.aclose()

    products = asyncio.run(run())
    assert len(products) == 101
    assert calls == [1, 2]


def test_sync_products_deduplicates_and_client_closes():
    duplicate_page = [PRODUCT, PRODUCT]

    def handler(request):
        return httpx.Response(200, json={"products": duplicate_page})

    async def run():
        connector = _build(handler)
        try:
            products = [
                product async for product in connector.sync_products()
            ]
        finally:
            await connector.aclose()
        return products, connector._client.is_closed

    products, is_closed = asyncio.run(run())
    assert len(products) == 1
    assert is_closed is True


def test_registered_in_catalog():
    import app.integrations.providers  # noqa: F401
    from app.integrations.registry import available_keys

    assert "sapo" in available_keys()


if __name__ == "__main__":
    failures = 0
    for name, function in sorted(globals().items()):
        if name.startswith("test_") and callable(function):
            try:
                function()
                print(f"PASS {name}")
            except Exception as exc:  # noqa: BLE001
                failures += 1
                print(f"FAIL {name}: {exc!r}")
    print(json.dumps({"failed": failures}))
    sys.exit(1 if failures else 0)
