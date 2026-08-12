"""
app/integrations/registry.py

Registry các adapter provider (code-defined). Mỗi adapter tự đăng ký bằng `@register`.
`get_connector_class("own_crm")` -> class adapter. Thêm provider mới = thêm 1 file
adapter + `@register`, không sửa router/AI. Xem KE_HOACH_TICH_HOP_CRM.md §3.
"""

from __future__ import annotations

from app.integrations.base import Connector, ProviderNotSupported

_REGISTRY: dict[str, type[Connector]] = {}


def register(cls: type[Connector]) -> type[Connector]:
    """Decorator: đăng ký adapter theo `cls.key`."""
    if not getattr(cls, "key", ""):
        raise ValueError(f"Connector {cls.__name__} phải đặt thuộc tính `key`.")
    _REGISTRY[cls.key] = cls
    return cls


def get_connector_class(key: str) -> type[Connector]:
    try:
        return _REGISTRY[key]
    except KeyError:
        raise ProviderNotSupported(f"Chưa có adapter cho provider '{key}'.") from None


def available_keys() -> list[str]:
    return sorted(_REGISTRY)


def all_connectors() -> dict[str, type[Connector]]:
    """Bản sao registry {key: class} — dùng để seed catalog từ adapter đã đăng ký."""
    return dict(_REGISTRY)
