from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
from typing import Any, Mapping

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

MAX_LAZADA_MESSAGE_LEN = 2000


class LazadaAPIError(RuntimeError):
    """Raised when Lazada returns an HTTP or Open Platform API error."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        code: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.payload = payload or {}


class LazadaClient:
    """Async client for Lazada Open Platform.

    This wraps signed LazOP requests, seller token operations, Push signature
    verification, and the IM send-message call used by the chatbot channel.
    """

    TOKEN_CREATE_PATH = "/auth/token/create"
    TOKEN_REFRESH_PATH = "/auth/token/refresh"

    def __init__(
        self,
        *,
        app_key: str | None = None,
        app_secret: str | None = None,
        api_base: str | None = None,
        auth_base: str | None = None,
        timeout: float | None = None,
    ) -> None:
        self.app_key = app_key if app_key is not None else settings.lazada_app_key
        self.app_secret = (
            app_secret if app_secret is not None else settings.lazada_app_secret
        )
        self.api_base = (api_base or settings.lazada_api_base).rstrip("/")
        self.auth_base = (auth_base or settings.lazada_auth_base).rstrip("/")
        self.timeout = float(timeout or settings.request_timeout or 90)
        self.sign_method = (settings.lazada_sign_method or "sha256").lower()

    async def exchange_code(
        self,
        code: str,
        *,
        redirect_uri: str | None = None,
    ) -> dict[str, Any]:
        """Exchange a seller OAuth code for access and refresh tokens."""
        params: dict[str, Any] = {"code": code}
        if redirect_uri:
            params["redirect_uri"] = redirect_uri
        return await self.request(
            self.TOKEN_CREATE_PATH,
            params=params,
            method="GET",
            base_url=self.auth_base,
            access_token=None,
        )

    async def refresh_token(self, refresh_token: str) -> dict[str, Any]:
        """Refresh a Lazada seller access token."""
        return await self.request(
            self.TOKEN_REFRESH_PATH,
            params={"refresh_token": refresh_token},
            method="GET",
            base_url=self.auth_base,
            access_token=None,
        )

    async def send_text_message(
        self,
        *,
        session_id: str,
        text: str,
        access_token: str,
        template_id: int = 1,
        extra_params: Mapping[str, Any] | None = None,
    ) -> list[str]:
        """Send a text message to a Lazada IM session.

        The exact IM API path is configurable through
        LAZADA_IM_SEND_MESSAGE_PATH in case Lazada exposes a different path for
        the app category/region.
        """
        if not text:
            return []

        message_ids: list[str] = []
        for chunk in self._chunks(text, MAX_LAZADA_MESSAGE_LEN):
            params: dict[str, Any] = {
                "session_id": session_id,
                "template_id": template_id,
                "content": json.dumps(
                    {"txt": chunk},
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
            }
            if extra_params:
                params.update(dict(extra_params))

            payload = await self.request(
                settings.lazada_im_send_message_path,
                params=params,
                method=settings.lazada_im_send_message_method or "POST",
                access_token=access_token,
            )
            message_id = self._extract_message_id(payload)
            if message_id:
                message_ids.append(message_id)
        return message_ids

    async def get_product_item(
        self,
        *,
        item_id: str | int,
        access_token: str,
        extra_params: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Read one Lazada product item through Product Information permission."""
        params: dict[str, Any] = {"item_id": item_id}
        if extra_params:
            params.update(dict(extra_params))
        return await self.request(
            settings.lazada_product_item_path,
            params=params,
            method="GET",
            access_token=access_token,
        )

    async def get_order(
        self,
        *,
        order_id: str | int,
        access_token: str,
        extra_params: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Read one Lazada order if Order Information permission is enabled."""
        params: dict[str, Any] = {"order_id": order_id}
        if extra_params:
            params.update(dict(extra_params))
        return await self.request(
            settings.lazada_order_get_path,
            params=params,
            method="GET",
            access_token=access_token,
        )

    async def request(
        self,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        access_token: str | None = None,
        method: str = "GET",
        body: Mapping[str, Any] | None = None,
        base_url: str | None = None,
    ) -> dict[str, Any]:
        """Call a Lazada Open Platform endpoint with signed query parameters."""
        self._require_credentials()
        api_path = self._normalize_path(path)
        signed_params = self.build_signed_params(
            api_path,
            params=params,
            access_token=access_token,
        )
        url = f"{(base_url or self.api_base).rstrip('/')}{api_path}"
        method = method.upper()

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.request(
                    method,
                    url,
                    params=signed_params,
                    json=dict(body) if body is not None else None,
                    headers={"Content-Type": "application/json"},
                )
        except httpx.HTTPError as exc:
            logger.warning(
                "Cannot connect to Lazada API path=%s: %s",
                api_path,
                type(exc).__name__,
            )
            raise LazadaAPIError("Cannot connect to Lazada API") from exc

        try:
            payload = response.json()
        except ValueError as exc:
            raise LazadaAPIError(
                "Lazada returned a non-JSON response",
                status_code=response.status_code,
            ) from exc

        if response.status_code >= 400:
            raise LazadaAPIError(
                "Lazada HTTP error",
                status_code=response.status_code,
                payload=payload if isinstance(payload, dict) else {},
            )

        if not isinstance(payload, dict):
            raise LazadaAPIError(
                "Lazada returned an unexpected response shape",
                status_code=response.status_code,
            )

        code = payload.get("code")
        if code not in (None, "", 0, "0"):
            message = str(
                payload.get("message")
                or payload.get("msg")
                or payload.get("detail")
                or "Lazada API error"
            )
            logger.warning(
                "Lazada API error path=%s code=%s message=%s",
                api_path,
                code,
                message[:300],
            )
            raise LazadaAPIError(
                message,
                status_code=response.status_code,
                code=str(code),
                payload=payload,
            )

        return payload

    def build_signed_params(
        self,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        access_token: str | None = None,
    ) -> dict[str, str]:
        """Build LazOP common parameters and add the `sign` value."""
        self._require_credentials()
        api_path = self._normalize_path(path)
        signed: dict[str, str] = {
            "app_key": self.app_key,
            "timestamp": str(int(time.time() * 1000)),
            "sign_method": self.sign_method,
        }
        if access_token:
            signed["access_token"] = access_token
        if params:
            signed.update(self._normalize_params(params))

        signed["sign"] = self.sign(api_path, signed)
        return signed

    def sign(self, path: str, params: Mapping[str, Any]) -> str:
        """Return Lazada HMAC-SHA256 request signature in uppercase hex."""
        self._require_credentials()
        api_path = self._normalize_path(path)
        normalized = self._normalize_params(params)
        normalized.pop("sign", None)
        base = api_path + "".join(
            f"{key}{normalized[key]}" for key in sorted(normalized)
        )
        digest = hmac.new(
            self.app_secret.encode("utf-8"),
            base.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        return digest.upper()

    def verify_push_signature(
        self,
        raw_body: bytes,
        authorization_header: str | None,
    ) -> bool:
        """Verify Lazada Push Mechanism Authorization header."""
        if not authorization_header:
            return False
        self._require_credentials()
        expected = hmac.new(
            self.app_secret.encode("utf-8"),
            self.app_key.encode("utf-8") + raw_body,
            hashlib.sha256,
        ).hexdigest()
        received = authorization_header.strip().removeprefix("sha256=").lower()
        return hmac.compare_digest(expected.lower(), received)

    @staticmethod
    def parse_text_content(content: str | Mapping[str, Any] | None) -> str:
        """Extract `txt` from Lazada IM message content."""
        if not content:
            return ""
        if isinstance(content, Mapping):
            return str(content.get("txt") or "").strip()
        try:
            parsed = json.loads(content)
        except (TypeError, ValueError):
            return str(content).strip()
        if not isinstance(parsed, Mapping):
            return ""
        return str(parsed.get("txt") or "").strip()

    @staticmethod
    def _extract_message_id(payload: Mapping[str, Any]) -> str | None:
        data = payload.get("data")
        if isinstance(data, Mapping):
            for key in ("message_id", "msg_id", "id"):
                value = data.get(key)
                if value:
                    return str(value)
        for key in ("message_id", "msg_id", "id"):
            value = payload.get(key)
            if value:
                return str(value)
        return None

    @staticmethod
    def _chunks(text: str, size: int) -> list[str]:
        return [text[i : i + size] for i in range(0, len(text), size)]

    @staticmethod
    def _normalize_path(path: str) -> str:
        path = (path or "").strip()
        if not path:
            raise ValueError("Lazada API path cannot be empty")
        return path if path.startswith("/") else f"/{path}"

    @staticmethod
    def _normalize_params(params: Mapping[str, Any]) -> dict[str, str]:
        normalized: dict[str, str] = {}
        for key, value in params.items():
            if value is None:
                continue
            if isinstance(value, (dict, list, tuple)):
                text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
            elif isinstance(value, bool):
                text = "true" if value else "false"
            else:
                text = str(value)
            normalized[str(key)] = text
        return normalized

    def _require_credentials(self) -> None:
        if not self.app_key or not self.app_secret:
            raise LazadaAPIError(
                "Lazada app credentials are not configured",
                code="missing_credentials",
            )


lazada_client = LazadaClient()
