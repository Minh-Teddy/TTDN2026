"""
Unit test `split_connect_fields()` — đối chiếu đúng 4 provider hiện có (own_crm,
shopify, sapo, kiotviet) để đảm bảo hình dạng (base_url, secret, config) khớp
với cái mỗi `Connector.__init__`/`ensure_token()` mong đợi.

Chạy: pytest app/integrations/tests/test_service_split_fields.py
"""

from __future__ import annotations

import json

from app.core.models import IntegrationProvider
from app.integrations.service import split_connect_fields


def _provider(fields: list[dict]) -> IntegrationProvider:
    return IntegrationProvider(key="x", name="x", config_schema={"fields": fields})


def test_own_crm_one_secret_field_raw():
    """1 field secret (api_key) -> secret = giá trị thô (Bearer token), không JSON."""
    provider = _provider(
        [
            {"key": "base_url", "label": "URL CRM", "type": "url", "required": True},
            {"key": "api_key", "label": "API key", "type": "password", "required": True, "secret": True},
        ]
    )
    base_url, secret, config = split_connect_fields(
        provider, {"base_url": "https://crm.shop.vn", "api_key": "abc123"}
    )
    assert base_url == "https://crm.shop.vn"
    assert secret == "abc123"
    assert config == {}


def test_kiotviet_two_secret_fields_json():
    """2 field secret (client_id/client_secret) -> secret = JSON gộp; retailer -> config."""
    provider = _provider(
        [
            {"key": "retailer", "label": "Retailer", "type": "text", "required": True},
            {"key": "client_id", "label": "Client ID", "type": "text", "required": True, "secret": True},
            {"key": "client_secret", "label": "Client Secret", "type": "password", "required": True, "secret": True},
        ]
    )
    base_url, secret, config = split_connect_fields(
        provider,
        {"retailer": "tqtoanshop", "client_id": "cid-1", "client_secret": "csec-1"},
    )
    assert base_url is None
    assert json.loads(secret) == {"client_id": "cid-1", "client_secret": "csec-1"}
    assert config == {"retailer": "tqtoanshop"}


def test_sapo_two_secret_fields_json_with_base_url():
    provider = _provider(
        [
            {"key": "base_url", "label": "URL cửa hàng", "type": "url", "required": True},
            {"key": "api_key", "label": "API key", "type": "text", "required": True, "secret": True},
            {"key": "secret", "label": "Secret", "type": "password", "required": True, "secret": True},
        ]
    )
    base_url, secret, config = split_connect_fields(
        provider,
        {"base_url": "https://store.mysapo.net", "api_key": "ak-1", "secret": "sk-1"},
    )
    assert base_url == "https://store.mysapo.net"
    assert json.loads(secret) == {"api_key": "ak-1", "secret": "sk-1"}
    assert config == {}


def test_no_secret_field_returns_empty_string():
    provider = _provider([{"key": "base_url", "label": "URL", "type": "url", "required": True}])
    base_url, secret, config = split_connect_fields(provider, {"base_url": "https://x.vn"})
    assert secret == ""
    assert config == {}
