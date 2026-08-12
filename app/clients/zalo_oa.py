import logging

import httpx

from app.services.zalo_token import zalo_token_manager

logger = logging.getLogger(__name__)

MAX_ZALO_MESSAGE_LEN = 2000


class ZaloOAClient:
    SEND_CS_URL = "https://openapi.zalo.me/v3.0/oa/message/cs"
    UPLOAD_IMAGE_URL = "https://openapi.zalo.me/v2.0/oa/upload/image"

    async def send_message(
        self, user_id: str, text: str, access_token: str | None = None
    ) -> list[str]:
        """Gửi tin text tới user của 1 OA. Trả list `message_id` Zalo đã cấp (mỗi mảnh 1 id).

        Multi-tenant: caller truyền `access_token` của đúng OA. Nếu None -> dùng
        token legacy (1 OA chung từ .env) để tương thích ngược.

        message_id dùng để phân biệt tin do BOT gửi vs người-trực gõ tay khi Zalo bắn
        lại event `oa_send_text` (xem app/webhook/zalo.py).
        """
        if not text:
            return []
        if access_token is None:
            access_token = await zalo_token_manager.get_access_token()
        message_ids: list[str] = []
        for i in range(0, len(text), MAX_ZALO_MESSAGE_LEN):
            mid = await self._send_text(
                user_id, text[i : i + MAX_ZALO_MESSAGE_LEN], access_token
            )
            if mid:
                message_ids.append(mid)
        return message_ids

    async def send_image(
        self, user_id: str, image_url: str, access_token: str | None = None
    ) -> str | None:
        """Gửi 1 ảnh tới user của OA. Trả message_id nếu thành công.

        Khác Facebook: Zalo KHÔNG nhận URL ảnh tùy ý qua message/cs. Phải upload ảnh
        lên Zalo trước (upload/image) để lấy `attachment_id`, rồi gửi bằng attachment_id.
        """
        if not image_url:
            return None
        if access_token is None:
            access_token = await zalo_token_manager.get_access_token()

        attachment_id = await self._upload_image(image_url, access_token)
        if not attachment_id:
            logger.error("Không upload được ảnh lên Zalo, bỏ qua: %s", image_url)
            return None

        body = {
            "recipient": {"user_id": user_id},
            "message": {
                "attachment": {
                    "type": "template",
                    "payload": {
                        "template_type": "media",
                        "elements": [
                            {"media_type": "image", "attachment_id": attachment_id}
                        ],
                    },
                }
            },
        }
        return await self._post(body, access_token, kind="image")

    async def _upload_image(self, image_url: str, access_token: str) -> str | None:
        """Tải ảnh từ `image_url` (vd. CDN KiotViet) rồi upload lên Zalo -> attachment_id."""
        try:
            async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
                img = await client.get(image_url)
        except Exception:
            logger.exception("Tải ảnh nguồn thất bại: %s", image_url)
            return None
        if img.status_code >= 400 or not img.content:
            logger.error("Tải ảnh nguồn lỗi %s: %s", img.status_code, image_url)
            return None

        content_type = img.headers.get("content-type", "image/jpeg")
        files = {"file": ("image.jpg", img.content, content_type)}
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                r = await client.post(
                    self.UPLOAD_IMAGE_URL,
                    headers={"access_token": access_token},
                    files=files,
                )
        except Exception:
            logger.exception("Gọi upload/image Zalo thất bại")
            return None

        if r.status_code >= 400:
            logger.error("Zalo upload/image HTTP %s: %s", r.status_code, r.text[:500])
            return None
        try:
            payload = r.json()
        except Exception:
            logger.error("Zalo upload/image trả về không phải JSON: %s", r.text[:300])
            return None
        if payload.get("error", 0) != 0:
            logger.error("Zalo upload/image API error: %s", payload)
            return None
        attachment_id = (payload.get("data") or {}).get("attachment_id")
        if not attachment_id:
            # Phòng thủ: Zalo đổi tên field -> log nguyên payload để chỉnh nhanh.
            logger.error("Zalo upload/image không có attachment_id, payload=%s", payload)
        return attachment_id

    async def _send_text(self, user_id: str, text: str, access_token: str) -> str | None:
        body = {
            "recipient": {"user_id": user_id},
            "message": {"text": text},
        }
        return await self._post(body, access_token, kind="text")

    async def _post(self, body: dict, access_token: str, *, kind: str) -> str | None:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(
                self.SEND_CS_URL,
                headers={
                    "access_token": access_token,
                    "Content-Type": "application/json",
                },
                json=body,
            )
        if r.status_code >= 400:
            logger.error(
                "Zalo OA send_%s HTTP %s: %s", kind, r.status_code, r.text[:500]
            )
            return None
        try:
            payload = r.json()
        except Exception:
            return None
        if payload.get("error", 0) != 0:
            logger.error("Zalo OA send_%s API error: %s", kind, payload)
            return None
        return (payload.get("data") or {}).get("message_id")


zalo_oa_client = ZaloOAClient()
