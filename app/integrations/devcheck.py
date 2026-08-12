"""
app/integrations/devcheck.py — kiểm tra nhanh một adapter (intern tự chạy).

    python -m app.integrations.devcheck <key>

Tĩnh: adapter construct được, đủ metadata, capabilities hợp lệ.
Live (tuỳ chọn, nếu set biến môi trường): gọi thật API sandbox và in kết quả đã chuẩn hoá.

Ví dụ live cho kiotviet:
    export KIOTVIET_BASE_URL=https://...  KIOTVIET_SECRET=...  \
           KIOTVIET_SKU=SP001  KIOTVIET_ORDER=ABC123  KIOTVIET_PHONE=09xx
    python -m app.integrations.devcheck kiotviet
"""

from __future__ import annotations

import asyncio
import importlib
import inspect
import os
import sys

from app.integrations.base import Capability, Connector

KNOWN_CAPS = {
    Capability.PRODUCTS, Capability.INVENTORY, Capability.ORDERS, Capability.REALTIME_STOCK,
}


def _load_cls(key: str) -> type[Connector]:
    last = None
    for modname in (f"app.integrations.providers.{key}.connector",
                    f"app.integrations.providers.{key}"):
        try:
            mod = importlib.import_module(modname)
        except ModuleNotFoundError as e:
            last = e
            continue
        for _, obj in inspect.getmembers(mod, inspect.isclass):
            if issubclass(obj, Connector) and obj is not Connector and obj.__module__ == mod.__name__:
                return obj
    raise SystemExit(f"✗ Không tìm thấy lớp Connector cho '{key}'. ({last})")


def _static(cls: type[Connector], key: str) -> list[str]:
    errs: list[str] = []
    try:
        cls(base_url="https://example.test", secret="dummy")  # phải construct được
    except TypeError as e:
        errs.append(f"Chưa override hết method abstract -> không khởi tạo được: {e}")
    if getattr(cls, "key", "") != key:
        errs.append(f"key='{getattr(cls, 'key', '')}' khác tên thư mục '{key}'")
    if not getattr(cls, "display_name", ""):
        errs.append("Thiếu display_name")
    caps = set(getattr(cls, "capabilities", set()))
    if not caps:
        errs.append("Thiếu capabilities")
    if caps - KNOWN_CAPS:
        errs.append(f"capabilities lạ: {caps - KNOWN_CAPS} (chỉ dùng {KNOWN_CAPS})")
    if not (getattr(cls, "config_schema", {}) or {}).get("fields"):
        errs.append("config_schema.fields trống (tenant không có gì để nhập)")
    return errs


async def _live(cls: type[Connector], key: str) -> None:
    env = key.upper()
    base = os.environ.get(f"{env}_BASE_URL")
    secret = os.environ.get(f"{env}_SECRET")
    if not (base and secret):
        print(f"… Bỏ qua live smoke (chưa set {env}_BASE_URL / {env}_SECRET).")
        return
    conn = cls(base_url=base, secret=secret)
    try:
        async def step(name, coro):
            try:
                print(f"  → {name}: {await coro}")
            except Exception as e:  # noqa: BLE001
                print(f"  ✗ {name}: {type(e).__name__}: {e}")

        await step("ensure_token", conn.ensure_token())
        await step("test_connection", conn.test_connection())
        await step("search_products('')", conn.search_products("", page_size=2))
        if sku := os.environ.get(f"{env}_SKU"):
            await step(f"check_inventory({sku})", conn.check_inventory(sku))
        order, phone = os.environ.get(f"{env}_ORDER"), os.environ.get(f"{env}_PHONE")
        if order and phone:
            await step("lookup_order", conn.lookup_order(order, phone))
    finally:
        await conn.aclose()


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit("Dùng: python -m app.integrations.devcheck <key>")
    key = sys.argv[1]
    cls = _load_cls(key)
    print(f"== Adapter: {cls.__module__}.{cls.__name__} (key={getattr(cls, 'key', '?')}) ==")
    errs = _static(cls, key)
    if errs:
        print("✗ KIỂM TRA TĨNH THẤT BẠI:")
        for e in errs:
            print("   -", e)
    else:
        print("✓ Kiểm tra tĩnh OK (metadata + capabilities + khởi tạo).")
    asyncio.run(_live(cls, key))
    if errs:
        sys.exit(1)


if __name__ == "__main__":
    main()
