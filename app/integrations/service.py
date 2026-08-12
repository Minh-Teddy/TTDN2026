"""
app/integrations/service.py

Factory dựng `Connector` đã bind credential từ một `CrmConnection`. Đây là nơi DUY NHẤT
giải mã secret (Fernet) trước khi đưa vào adapter. Tool live & worker dùng hàm này.

Tách khỏi `registry.py` để registry không phụ thuộc models/crypto (tránh vòng import).
"""

from __future__ import annotations

import json

import app.integrations.providers  # noqa: F401  (đảm bảo adapter đã đăng ký)
from app.core import crypto
from app.core.models import CrmConnection, IntegrationProvider
from app.integrations.base import Connector
from app.integrations.registry import get_connector_class


def build_connector(connection: CrmConnection, provider: IntegrationProvider) -> Connector:
    """Tạo adapter cho 1 kết nối. Giải mã `auth_secret_enc` ngay tại đây, không log."""
    connector_cls = get_connector_class(provider.key)
    secret = crypto.decrypt(connection.auth_secret_enc)
    return connector_cls(
        base_url=connection.base_url,
        secret=secret,
        config=connection.config,
        field_mapping=connection.field_mapping,
    )


def build_connector_raw(
    provider_key: str,
    *,
    base_url: str | None,
    secret: str,
    config: dict | None = None,
    field_mapping: dict | None = None,
) -> Connector:
    """Dựng adapter từ credential thô (chưa lưu DB) — dùng để 'Test connection' khi connect."""
    connector_cls = get_connector_class(provider_key)
    return connector_cls(
        base_url=base_url,
        secret=secret,
        config=config or {},
        field_mapping=field_mapping or {},
    )


def split_connect_fields(
    provider: IntegrationProvider, fields: dict[str, str]
) -> tuple[str | None, str, dict]:
    """Tách input thô tenant nhập (key khớp `provider.config_schema.fields[].key`)
    thành (base_url, secret, config) mà `Connector.__init__` cần — KHÔNG cần biết
    provider cụ thể, chỉ cần đọc field nào `secret: true`:

    - Field tên đúng "base_url" (nếu provider có khai báo) -> tách riêng.
    - Field secret=true -> gộp; đúng 1 field -> lấy giá trị thô (own_crm/shopify
      dùng làm Bearer token thô); >=2 field -> json.dumps dict (sapo/kiotviet cần
      JSON nhiều field bí mật). Xem KE_HOACH_TICH_HOP_CRM.md.
    - Field còn lại (không secret, không phải base_url) -> config.
    """
    schema_fields = (provider.config_schema or {}).get("fields") or []
    secret_keys = [f["key"] for f in schema_fields if f.get("secret")]

    base_url = fields.get("base_url")
    secret_values = {k: fields.get(k, "") for k in secret_keys}
    if len(secret_values) > 1:
        secret = json.dumps(secret_values)
    else:
        secret = next(iter(secret_values.values()), "")
    config = {
        k: v for k, v in fields.items() if k != "base_url" and k not in secret_values
    }
    return base_url, secret, config
