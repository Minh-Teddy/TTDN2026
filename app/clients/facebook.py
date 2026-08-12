import logging

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

MAX_FB_MESSAGE_LEN = 2000


class FacebookClient:
    def __init__(self) -> None:
        self.graph_base = (
            f"https://graph.facebook.com/{settings.fb_graph_api_version}"
        )
        # Token mặc định (fallback legacy 1 page). Multi-tenant truyền token riêng.
        self.default_access_token = settings.fb_page_access_token

    async def send_message(
        self, psid: str, text: str, access_token: str | None = None
    ) -> None:
        if not text:
            return
        for i in range(0, len(text), MAX_FB_MESSAGE_LEN):
            await self._post(
                {
                    "recipient": {"id": psid},
                    "message": {"text": text[i : i + MAX_FB_MESSAGE_LEN]},
                    "messaging_type": "RESPONSE",
                },
                access_token=access_token,
            )

    async def send_image(
        self, psid: str, image_url: str, access_token: str | None = None
    ) -> None:
        if not image_url:
            return
        await self._post(
            {
                "recipient": {"id": psid},
                "message": {
                    "attachment": {
                        "type": "image",
                        "payload": {"url": image_url, "is_reusable": True},
                    }
                },
                "messaging_type": "RESPONSE",
            },
            access_token=access_token,
        )

    async def send_typing(
        self, psid: str, on: bool = True, access_token: str | None = None
    ) -> None:
        await self._post(
            {
                "recipient": {"id": psid},
                "sender_action": "typing_on" if on else "typing_off",
            },
            access_token=access_token,
        )

    async def _post(self, body: dict, access_token: str | None = None) -> None:
        token = access_token or self.default_access_token
        url = f"{self.graph_base}/me/messages"
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(
                url,
                params={"access_token": token},
                json=body,
            )
        if r.status_code >= 400:
            logger.error(
                "Facebook Send API error %s: %s", r.status_code, r.text[:500]
            )


facebook_client = FacebookClient()
