"""Client HTTP tới Zalo User Gateway (Node.js/zca-js).

Python KHÔNG nói chuyện trực tiếp với Zalo cá nhân — mọi thao tác (đăng nhập QR,
gửi tin) đều qua Gateway giữ WebSocket. File này gói các lời gọi nội bộ đó.

Xác thực bằng shared secret (header X-Gateway-Secret). Chỉ gọi trong mạng docker.
"""

import logging

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)


class ZaloUserGatewayClient:
    def _base(self) -> str:
        return settings.zalo_user_gateway_url.rstrip("/")

    def _headers(self) -> dict:
        return {"X-Gateway-Secret": settings.zalo_user_gateway_secret}

    @property
    def enabled(self) -> bool:
        return bool(settings.zalo_user_gateway_url and settings.zalo_user_gateway_secret)

    # ----- Webhook gọi: gửi trả lời -----

    async def send_message(
        self, account_id: str, thread_id: str, thread_type: int, text: str
    ) -> bool:
        if not text or not self.enabled:
            return False
        body = {
            "account_id": account_id,
            "thread_id": thread_id,
            "thread_type": thread_type,
            "text": text,
        }
        return await self._post_ok("/internal/send", body)

    async def send_image(
        self, account_id: str, thread_id: str, thread_type: int, image_url: str
    ) -> bool:
        if not image_url or not self.enabled:
            return False
        body = {
            "account_id": account_id,
            "thread_id": thread_id,
            "thread_type": thread_type,
            "image_url": image_url,
        }
        return await self._post_ok("/internal/send-image", body)

    # ----- Admin gọi: đăng nhập QR / gỡ -----

    async def start_login(self, bot_id: str) -> str | None:
        """Bắt đầu phiên đăng nhập QR -> trả login_id để poll."""
        if not self.enabled:
            return None
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                r = await client.post(
                    f"{self._base()}/internal/login/start",
                    headers=self._headers(),
                    json={"bot_id": bot_id},
                )
            r.raise_for_status()
            return (r.json() or {}).get("login_id")
        except Exception:
            logger.exception("Gateway start_login thất bại bot=%s", bot_id)
            return None

    async def login_status(self, login_id: str) -> dict | None:
        """Poll trạng thái đăng nhập QR. Trả dict {status, qr_image, account, credential}."""
        if not self.enabled:
            return None
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                r = await client.get(
                    f"{self._base()}/internal/login/status",
                    headers=self._headers(),
                    params={"login_id": login_id},
                )
            if r.status_code == 404:
                return {"status": "failed", "error": "login_not_found"}
            r.raise_for_status()
            return r.json()
        except Exception:
            logger.exception("Gateway login_status thất bại login=%s", login_id)
            return None

    async def logout(self, account_id: str) -> None:
        if not self.enabled:
            return
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                await client.post(
                    f"{self._base()}/internal/logout",
                    headers=self._headers(),
                    json={"account_id": account_id},
                )
        except Exception:
            logger.exception("Gateway logout thất bại account=%s", account_id)

    # ----- Helper -----

    async def _post_ok(self, path: str, body: dict) -> bool:
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                r = await client.post(
                    f"{self._base()}{path}", headers=self._headers(), json=body
                )
            if r.status_code >= 400:
                logger.error("Gateway %s HTTP %s: %s", path, r.status_code, r.text[:300])
                return False
            return bool((r.json() or {}).get("ok"))
        except Exception:
            logger.exception("Gateway %s thất bại", path)
            return False


zalo_user_gateway_client = ZaloUserGatewayClient()
