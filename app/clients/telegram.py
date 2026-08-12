from __future__ import annotations

import logging
from typing import Any

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

MAX_TG_MESSAGE_LEN = 4096


class TelegramAPIError(RuntimeError):
    """Lỗi khi gọi Telegram Bot API."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        response: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.response = response or {}


class TelegramClient:
    """Client Telegram sử dụng token riêng của từng TelegramBotLink."""

    def __init__(self, token: str, timeout: float = 30.0) -> None:
        token = token.strip()
        if not token:
            raise ValueError("Telegram bot token không được để trống")

        api_base = settings.telegram_api_base.rstrip("/")
        self._base_url = f"{api_base}/bot{token}"
        self._timeout = timeout

    async def get_me(self) -> dict[str, Any]:
        """Kiểm tra token và lấy thông tin Telegram bot."""
        return await self._post("getMe", {})

    async def get_webhook_info(self) -> dict[str, Any]:
        """Lấy trạng thái webhook hiện tại."""
        return await self._post("getWebhookInfo", {})

    async def set_webhook(
        self,
        url: str,
        secret_token: str,
        *,
        drop_pending_updates: bool = False,
    ) -> dict[str, Any]:
        """Đăng ký webhook cho Telegram bot."""
        if not url.startswith("https://"):
            raise ValueError("Telegram webhook URL phải sử dụng HTTPS")

        if not secret_token:
            raise ValueError("Webhook secret không được để trống")

        return await self._post(
            "setWebhook",
            {
                "url": url,
                "secret_token": secret_token,
                "allowed_updates": ["message", "callback_query"],
                "drop_pending_updates": drop_pending_updates,
            },
        )

    async def delete_webhook(
        self,
        *,
        drop_pending_updates: bool = False,
    ) -> dict[str, Any]:
        """Xóa webhook hiện tại."""
        return await self._post(
            "deleteWebhook",
            {"drop_pending_updates": drop_pending_updates},
        )

    async def send_message(
        self,
        chat_id: int | str,
        text: str,
    ) -> None:
        """Gửi tin nhắn, tự chia nhỏ nếu vượt giới hạn Telegram."""
        if not text:
            return

        for start in range(0, len(text), MAX_TG_MESSAGE_LEN):
            await self._post(
                "sendMessage",
                {
                    "chat_id": chat_id,
                    "text": text[start : start + MAX_TG_MESSAGE_LEN],
                },
            )

    async def send_photo(
        self, #thông qua self hàm sử dụng được token và hàm post của telegram client
        chat_id: int | str, #id cuộc trò chuyện nhận ảnh
        photo_url: str,
        *,
        caption: str | None = None,
    ) -> None:
        """Gửi một ảnh bằng URL HTTPS đã lấy từ CRM.

        Không nhận URL do LLM sinh ra. Caller chịu trách nhiệm chỉ truyền URL
        từ connector CRM của đúng tenant (hiện tại là ``CrmFacts.image_list``).
        """
        photo_url = photo_url.strip()
        if not photo_url:
            return

        body: dict[str, Any] = {
            "chat_id": chat_id,
            "photo": photo_url,
        }
        if caption:
            body["caption"] = caption[:1024]

        await self._post("sendPhoto", body)

    async def send_typing(self, chat_id: int | str) -> None:
        """Hiển thị trạng thái bot đang nhập."""
        await self._post(
            "sendChatAction",
            {
                "chat_id": chat_id,
                "action": "typing",
            },
        )

    async def _post(
        self,
        method: str,
        body: dict[str, Any],
    ) -> dict[str, Any]:
        url = f"{self._base_url}/{method}"

        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.post(url, json=body)
        except httpx.HTTPError as exc:
            logger.warning(
                "Không kết nối được Telegram API method=%s: %s",
                method,
                type(exc).__name__,
            )
            raise TelegramAPIError(
                "Không kết nối được Telegram API"
            ) from exc

        try:
            result = response.json()
        except ValueError as exc:
            raise TelegramAPIError(
                "Telegram trả response không hợp lệ",
                status_code=response.status_code,
            ) from exc

        if not isinstance(result, dict):
            raise TelegramAPIError(
                "Telegram trả response sai định dạng",
                status_code=response.status_code,
            )

        if response.status_code >= 400 or not result.get("ok"):
            description = str(
                result.get("description") or "Telegram API từ chối request"
            )

            logger.warning(
                "Telegram API lỗi method=%s status=%s description=%s",
                method,
                response.status_code,
                description[:500],
            )

            raise TelegramAPIError(
                description,
                status_code=response.status_code,
                response=result,
            )

        return result
