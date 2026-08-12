# Webhook Backend đa nền tảng - Hướng dẫn implement

> ⚠️ **TÀI LIỆU LỊCH SỬ (đã được thay thế).** Đây là guide build webhook 1-tenant
> ban đầu (cấu trúc `app/main.py`, `app/config.py`, `app/webhooks/`…). Hệ thống đã
> được refactor sang kiến trúc multi-tenant 2 process (`app/core`, `app/webhook`,
> `app/admin`). Để hiểu/triển khai hệ thống hiện tại, xem **`README.md`**,
> **`KE_HOACH_TRIEN_KHAI.md`** và **`TRIEN_KHAI_STATUS.md`**. Giữ file này chỉ để
> tham khảo pattern xử lý webhook từng nền tảng.

Hướng dẫn này extend project FastAPI starter (đã có Telegram) sang **Facebook Page Messenger**, **Zalo OA** và **Zalo Mini App**.

> **Phạm vi:**
> - Telegram: đã hoàn thành trong starter → phần này chỉ tóm tắt pattern
> - Facebook Page Messenger: webhook standard, cần implement mới
> - Zalo OA (Official Account): webhook standard + OAuth token refresh, cần implement mới
> - Zalo Mini App: **không có webhook tin nhắn** - dùng REST endpoint, hoàn toàn khác pattern webhook

## Mục lục

1. [Kiến trúc tổng thể](#1-kiến-trúc-tổng-thể)
2. [Common foundation (đã có sẵn)](#2-common-foundation-đã-có-sẵn)
3. [Telegram (tóm tắt pattern)](#3-telegram-tóm-tắt-pattern)
4. [Facebook Page Messenger](#4-facebook-page-messenger)
5. [Zalo OA](#5-zalo-oa)
6. [Zalo Mini App (REST, không phải webhook)](#6-zalo-mini-app-rest-không-phải-webhook)
7. [Tích hợp tất cả vào project](#7-tích-hợp-tất-cả-vào-project)
8. [ENV variables tổng hợp](#8-env-variables-tổng-hợp)
9. [Testing checklist](#9-testing-checklist)
10. [Production hardening](#10-production-hardening)
11. [So sánh nhanh 3 nền tảng](#11-so-sánh-nhanh-3-nền-tảng)

---

## 1. Kiến trúc tổng thể

```
                   ┌──────────────────────────────────────────┐
                   │       FastAPI Backend (1 service)        │
                   │                                          │
   Telegram ──────►│  POST /webhook/telegram                  │
   FB Messenger ──►│  GET  /webhook/facebook   (verify)       │
                   │  POST /webhook/facebook   (events)       │
   Zalo OA ───────►│  POST /webhook/zalo                      │
   Zalo Mini App ─►│  POST /api/mini-app/chat (REST, có auth) │
                   │                                          │
                   │  Shared: dify_client, repository, db     │
                   └─────────────────────┬────────────────────┘
                                         │
                                  ┌──────▼──────┐
                                  │  Dify API   │
                                  └─────────────┘
```

**Nguyên tắc thiết kế:**

- **1 service duy nhất** (đơn giản hoá ops, share Dify client + DB)
- Mỗi platform có **1 file router riêng** trong `app/webhooks/` hoặc `app/api/`
- **Shared layer**: `dify_client`, `repository` (mapping), `models`
- **Per-platform layer**: parse payload, verify signature, gửi reply theo API riêng

**Cấu trúc file sau khi extend:**

```
app/
├── main.py
├── config.py                 # Thêm env vars cho FB, Zalo
├── database.py
├── models.py                 # ConversationMapping (đã có) - tái sử dụng cho tất cả platforms
├── repository.py             # CRUD (đã có) - dùng field `platform` để phân biệt
├── dify_client.py            # (đã có) - dùng chung
├── clients/                  # ★ THÊM MỚI
│   ├── __init__.py
│   ├── telegram.py           # Tách từ app/telegram_client.py
│   ├── facebook.py           # ★ Mới
│   └── zalo_oa.py            # ★ Mới
├── services/                 # ★ THÊM MỚI
│   ├── __init__.py
│   └── zalo_token.py         # ★ Mới - quản lý refresh token Zalo
├── webhooks/
│   ├── __init__.py
│   ├── telegram.py           # (đã có)
│   ├── facebook.py           # ★ Mới
│   └── zalo.py               # ★ Mới
└── api/                      # ★ THÊM MỚI
    ├── __init__.py
    └── mini_app.py           # ★ Mới - REST endpoint cho Zalo Mini App
```

**Lưu ý refactor:** trong starter, `telegram_client.py` nằm ở `app/`. Mình khuyến nghị move nó vào `app/clients/telegram.py` để consistent với FB và Zalo clients sắp tạo. Update import ở `app/webhooks/telegram.py`.

---

## 2. Common foundation (đã có sẵn)

### 2.1 ConversationMapping schema

Đã có trong starter. Schema này dùng chung cho tất cả platforms - chỉ cần phân biệt bằng field `platform`:

```python
class ConversationMapping(Base):
    __tablename__ = "conversation_mapping"
    platform: Mapped[str] = mapped_column(String(20), primary_key=True)        # "telegram" | "facebook" | "zalo_oa" | "zalo_miniapp"
    platform_user_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    dify_conversation_id: Mapped[str] = mapped_column(String(100))
    ...
```

Không cần migration. Chỉ cần đảm bảo các webhook handler dùng đúng giá trị `platform`.

### 2.2 Dify client (dùng chung)

`app/dify_client.py` đã có sẵn. Tất cả webhook chỉ cần gọi:

```python
result = await dify_client.chat(
    query=user_message,
    user=f"{platform}-{user_id}",  # prefix để Dify phân biệt user giữa các platforms
    conversation_id=conv_id,
)
```

**Lưu ý:** `user` param của Dify là free-form string. Pattern `{platform}-{user_id}` giúp Dify phân biệt user và Claude debug dễ hơn (nếu xem log Dify thấy `tg-12345` thì biết là Telegram user 12345).

### 2.3 Repository (dùng chung)

Đã có 3 hàm: `get_conversation_id`, `save_conversation_id`, `delete_conversation_mapping`. Tất cả nhận `platform` làm param đầu - tái sử dụng nguyên si.

### 2.4 Pattern xử lý chung cho mọi platform

Mọi webhook handler đều theo flow này:

```python
async def webhook_handler(request, session):
    # 1. Verify request đến từ platform thật (signature/secret)
    if not verify_signature(...):
        raise HTTPException(401)

    # 2. Parse payload, lấy user_id + text
    payload = await request.json()
    user_id, text = parse_payload(payload)
    if not text:
        return {"ok": True, "skipped": True}

    # 3. (Tuỳ chọn) Handle commands như /start, /reset
    if text == "/reset":
        await delete_conversation_mapping(session, PLATFORM, user_id)
        await client.send_message(user_id, "Đã reset.")
        return {"ok": True}

    # 4. Show typing indicator nếu platform hỗ trợ
    await client.send_typing(user_id)

    # 5. Lookup conversation_id từ DB
    conv_id = await get_conversation_id(session, PLATFORM, user_id)

    # 6. Gọi Dify
    try:
        result = await dify_client.chat(
            query=text,
            user=f"{PLATFORM}-{user_id}",
            conversation_id=conv_id,
        )
    except Exception:
        logger.exception("Dify call failed")
        await client.send_message(user_id, ERROR_MSG)
        return {"ok": True}

    # 7. Lưu mapping nếu là conversation mới
    new_conv_id = result.get("conversation_id")
    if new_conv_id and new_conv_id != conv_id:
        await save_conversation_id(session, PLATFORM, user_id, new_conv_id)

    # 8. Gửi reply về platform
    await client.send_message(user_id, result.get("answer", ""))

    return {"ok": True}
```

Mỗi platform implement 4 hàm cụ thể: `verify_signature`, `parse_payload`, `client.send_message`, `client.send_typing` (optional). Phần còn lại y hệt nhau.

---

## 3. Telegram (tóm tắt pattern)

Đã hoàn thành trong starter. Reference: `app/webhooks/telegram.py`.

| Thành phần | Cách Telegram làm |
|---|---|
| Verify request | Header `X-Telegram-Bot-Api-Secret-Token` so sánh với secret đã set lúc `setWebhook` |
| User ID | `message.from.id` (integer) |
| Text | `message.text` |
| Send message | `POST /bot{TOKEN}/sendMessage` với `{chat_id, text}` |
| Typing indicator | `POST /bot{TOKEN}/sendChatAction` với `{chat_id, action: "typing"}` |
| Tính năng đặc thù | Không có messaging window - reply bất kỳ lúc nào |

**Setup tóm tắt:**

1. Tạo bot qua [@BotFather](https://t.me/BotFather), lấy token
2. Gọi `setWebhook` với `url` + `secret_token`
3. Done

---

## 4. Facebook Page Messenger

### 4.1 Tổng quan

Facebook Messenger Platform khác Telegram ở 4 điểm chính:

1. **Webhook verification 2 bước**: GET (handshake 1 lần lúc setup) và POST (events thực tế)
2. **Signature verification**: bắt buộc verify `X-Hub-Signature-256` để tránh fake events
3. **24-hour messaging window**: chỉ được reply trong 24h kể từ user message cuối, ngoài ra cần Message Tags
4. **5-second timeout**: phải trả 200 OK trong 5 giây, nếu không FB sẽ retry (gây duplicate)

### 4.2 Setup Facebook App + Page

1. Truy cập [developers.facebook.com](https://developers.facebook.com) → **My Apps** → **Create App** → chọn use case **Other** → **Business**
2. Trong app vừa tạo, **Add Product** → **Messenger** → **Set Up**
3. **Generate Access Token**:
    - Trong Messenger product → **Generate Token** → chọn Page bạn muốn dùng → Copy **Page Access Token** (dạng `EAAxxxx...`)
    - **Quan trọng**: token này dùng để gọi Send API. Mặc định là short-lived (~60 ngày). Để có long-lived token, follow Meta docs về [System User Access Token](https://developers.facebook.com/docs/marketing-api/system-users) (production setup).
4. Trong **App Settings** → **Basic** → copy **App Secret** (dùng cho signature verification)
5. Trong Messenger → **Webhooks** → **Add Callback URL**:
    - **Callback URL**: `https://bot.yourdomain.com/webhook/facebook`
    - **Verify Token**: tự đặt một chuỗi random (sẽ lưu vào env `FB_VERIFY_TOKEN`)
    - Bấm **Verify and Save** - FB sẽ gọi GET endpoint của bạn ngay lúc này
6. Subscribe các fields: **messages**, **messaging_postbacks**
7. Trong **Webhooks** → **Add subscriptions** → chọn Page → subscribe các events đã chọn ở bước 6

### 4.3 Webhook verification handshake (GET)

FB gọi GET endpoint với 3 query params:

```
GET /webhook/facebook?hub.mode=subscribe&hub.verify_token=YOUR_VERIFY_TOKEN&hub.challenge=1234567890
```

Backend phải:
1. Check `hub.mode == "subscribe"`
2. Check `hub.verify_token == FB_VERIFY_TOKEN` (env)
3. Trả về `hub.challenge` dưới dạng **plain text** với status 200

Nếu fail, trả 403.

### 4.4 Webhook signature verification (POST)

FB gửi header `X-Hub-Signature-256: sha256=<hex>` trong mỗi POST. Algorithm:

```
expected_signature = HMAC-SHA256(raw_body, app_secret).hex()
match if "sha256=" + expected_signature == header_value
```

**Quan trọng:** dùng **raw body bytes**, không dùng JSON đã parse lại (rất dễ sai do whitespace/encoding).

### 4.5 Payload format (POST)

```json
{
  "object": "page",
  "entry": [
    {
      "id": "PAGE_ID",
      "time": 1735000000000,
      "messaging": [
        {
          "sender": { "id": "USER_PSID" },
          "recipient": { "id": "PAGE_ID" },
          "timestamp": 1735000000000,
          "message": {
            "mid": "m_xxxxx",
            "text": "Hello"
          }
        }
      ]
    }
  ]
}
```

**Lưu ý:**
- `entry` là array (có thể batch nhiều events)
- `messaging` cũng là array
- `sender.id` chính là **PSID** (Page-Scoped ID) - unique per user per page
- Text message: `message.text`
- Attachments: `message.attachments[]` (image/audio/file/location)
- Postback (user bấm button): `postback.payload`
- Echo (FB gửi lại message do chính Page gửi): `message.is_echo == true` → **skip**, nếu không sẽ bị loop

### 4.6 Send API

Endpoint:
```
POST https://graph.facebook.com/v25.0/me/messages?access_token=<PAGE_ACCESS_TOKEN>
```

Body cho text message:
```json
{
  "recipient": { "id": "<USER_PSID>" },
  "message": { "text": "Hello back" },
  "messaging_type": "RESPONSE"
}
```

`messaging_type` values:
- `RESPONSE`: reply cho user message - dùng trong 24h, không cần permission đặc biệt
- `UPDATE`: subscription/notification updates
- `MESSAGE_TAG`: cần gửi ngoài 24h - phải có tag hợp lệ

**Sender action (typing indicator):**
```json
POST .../me/messages?access_token=...
{
  "recipient": { "id": "<PSID>" },
  "sender_action": "typing_on"
}
```

### 4.7 Code template

#### `app/config.py` - thêm các fields FB:

```python
class Settings(BaseSettings):
    # ... (giữ các field hiện có)

    # ===== Facebook =====
    fb_app_secret: str = ""
    fb_verify_token: str = ""
    fb_page_access_token: str = ""
    fb_graph_api_version: str = "v25.0"
```

#### `app/clients/facebook.py` - client gửi message:

```python
import logging
import httpx

from app.config import settings

logger = logging.getLogger(__name__)


class FacebookClient:
    def __init__(self) -> None:
        self.graph_base = f"https://graph.facebook.com/{settings.fb_graph_api_version}"
        self.access_token = settings.fb_page_access_token

    async def send_message(self, psid: str, text: str) -> None:
        if not text:
            return
        # FB giới hạn 2000 chars/message
        for i in range(0, len(text), 2000):
            await self._post({
                "recipient": {"id": psid},
                "message": {"text": text[i:i + 2000]},
                "messaging_type": "RESPONSE",
            })

    async def send_typing(self, psid: str, on: bool = True) -> None:
        await self._post({
            "recipient": {"id": psid},
            "sender_action": "typing_on" if on else "typing_off",
        })

    async def _post(self, body: dict) -> None:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(
                f"{self.graph_base}/me/messages",
                params={"access_token": self.access_token},
                json=body,
            )
            if r.status_code >= 400:
                logger.error("FB Send API error %s: %s", r.status_code, r.text[:500])


facebook_client = FacebookClient()
```

#### `app/webhooks/facebook.py` - webhook handler:

```python
import hashlib
import hmac
import logging

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.facebook import facebook_client
from app.config import settings
from app.database import get_session
from app.dify_client import dify_client
from app.repository import (
    delete_conversation_mapping,
    get_conversation_id,
    save_conversation_id,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/webhook/facebook", tags=["facebook"])

PLATFORM = "facebook"
ERROR_MSG = "⚠️ Có lỗi xảy ra, thử lại sau giúp mình."


def _verify_signature(raw_body: bytes, signature_header: str | None) -> bool:
    """Verify X-Hub-Signature-256."""
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = hmac.new(
        settings.fb_app_secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature_header.removeprefix("sha256="))


# ----- GET endpoint: handshake verification -----
@router.get("")
async def fb_verify(
    hub_mode: str = Query(alias="hub.mode"),
    hub_verify_token: str = Query(alias="hub.verify_token"),
    hub_challenge: str = Query(alias="hub.challenge"),
):
    if hub_mode == "subscribe" and hub_verify_token == settings.fb_verify_token:
        # FB cần plain text, không phải JSON
        return PlainTextResponse(content=hub_challenge)
    raise HTTPException(status_code=403, detail="Verification failed")


# ----- POST endpoint: real events -----
@router.post("")
async def fb_webhook(
    request: Request,
    x_hub_signature_256: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
):
    raw_body = await request.body()

    if not _verify_signature(raw_body, x_hub_signature_256):
        logger.warning("FB signature verification failed")
        raise HTTPException(status_code=401, detail="Invalid signature")

    payload = await request.json()

    if payload.get("object") != "page":
        return {"ok": True, "skipped": "not-page-event"}

    # FB có thể batch nhiều entries trong 1 request
    for entry in payload.get("entry", []):
        for event in entry.get("messaging", []):
            await _handle_event(event, session)

    # ACK ngay - phải trong 5s
    return {"ok": True}


async def _handle_event(event: dict, session: AsyncSession) -> None:
    # Echo: FB gửi lại message do Page gửi → skip để tránh loop
    if event.get("message", {}).get("is_echo"):
        return

    sender_psid = event.get("sender", {}).get("id")
    if not sender_psid:
        return

    # Text message
    text = event.get("message", {}).get("text", "").strip()

    # Postback (user bấm button)
    if not text and "postback" in event:
        text = event["postback"].get("payload", "")

    if not text:
        # Attachment hoặc event không phải text → skip trong starter
        return

    # Commands
    if text == "/reset" or text.lower() == "reset":
        await delete_conversation_mapping(session, PLATFORM, sender_psid)
        await facebook_client.send_message(sender_psid, "Đã reset cuộc hội thoại.")
        return

    await facebook_client.send_typing(sender_psid, on=True)

    try:
        conv_id = await get_conversation_id(session, PLATFORM, sender_psid)
        result = await dify_client.chat(
            query=text,
            user=f"fb-{sender_psid}",
            conversation_id=conv_id,
        )
        answer = result.get("answer") or "(empty)"
        new_conv_id = result.get("conversation_id")

        if new_conv_id and new_conv_id != conv_id:
            await save_conversation_id(session, PLATFORM, sender_psid, new_conv_id)

        await facebook_client.send_message(sender_psid, answer)

    except Exception:
        logger.exception("Error handling FB event for psid=%s", sender_psid)
        await facebook_client.send_message(sender_psid, ERROR_MSG)
```

### 4.8 Lưu ý quan trọng

| Vấn đề | Cách handle |
|---|---|
| **5-second timeout** | Trả 200 sớm nhất có thể. Nếu Dify chậm >5s, dùng `BackgroundTasks` của FastAPI hoặc job queue (Celery, ARQ, RQ). Pattern: ACK trước, process sau. |
| **24-hour window** | Đảm bảo reply trong 24h. Nếu cần proactive message (gửi notification chủ động), phải dùng Message Tags hoặc Marketing Messages API. |
| **Echo loop** | Luôn check `message.is_echo` → skip. Mặc định subscribe `messages` sẽ nhận cả echo. |
| **Duplicate events** | FB có thể retry. Dùng `message.mid` làm idempotency key - lưu DB và check trước khi xử lý. |
| **Attachment** | Image/file/audio không có text. Starter skip; production có thể download attachment, gửi sang Dify qua `/v1/files/upload`. |
| **Page access token expiration** | Short-lived token hết hạn ~60 ngày. Production cần dùng System User Token (không hết hạn) hoặc auto-refresh. |
| **App Review** | Để bot public với mọi user (không chỉ admin/tester), cần submit App Review cho permission `pages_messaging`. Mất 1-2 tuần. |

### 4.9 Backround processing (cho Dify chậm)

Pattern ACK-then-process với `BackgroundTasks`:

```python
from fastapi import BackgroundTasks

@router.post("")
async def fb_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    x_hub_signature_256: str | None = Header(default=None),
):
    raw_body = await request.body()
    if not _verify_signature(raw_body, x_hub_signature_256):
        raise HTTPException(401)

    payload = await request.json()
    for entry in payload.get("entry", []):
        for event in entry.get("messaging", []):
            background_tasks.add_task(_handle_event_async, event)

    return {"ok": True}  # Trả ngay, FastAPI sẽ chạy task sau khi response sent
```

Với BackgroundTasks, mỗi task chạy trong cùng process - OK cho traffic vừa. Traffic lớn nên dùng external queue.

---

## 5. Zalo OA

### 5.1 Tổng quan đặc thù Zalo OA

Zalo OA khó hơn FB ở 3 điểm:

1. **OAuth v4 token management**: Access token thời hạn rất ngắn (~24h), cần refresh tự động bằng refresh token (~3 tháng)
2. **Signature verification phức tạp**: `mac = SHA256(app_id + raw_body + timestamp + oa_secret_key)` - phải đúng chính xác chuỗi concat
3. **48-hour customer service window**: ngoài 48h từ tin nhắn cuối của user, phải dùng tin **tư vấn** / **giao dịch** / **truyền thông** với template được duyệt trước

### 5.2 Setup Zalo OA + App

1. **Tạo OA**: vào [oa.zalo.me](https://oa.zalo.me) → Đăng ký Official Account (cần xác thực doanh nghiệp/cá nhân)
2. **Tạo App developer**: vào [developers.zalo.me](https://developers.zalo.me) → **Tạo ứng dụng** → chọn category (Tools, etc.)
3. **Link OA vào App**: trong app → **Official Account** → **Liên kết** OA bạn vừa tạo
4. **Đăng ký quyền API**: **Sign up to use API** → **Official Account API** → submit các permissions cần (ví dụ: send message, get user info)
5. **Lấy credentials**:
    - **App ID**: hiển thị ở dashboard app
    - **Secret Key (App Secret)**: dashboard app (dùng cho OAuth refresh)
    - **OA Secret Key**: trong **Official Account** → **Webhook** → khác với App Secret, dùng cho signature verification
    - **Access Token** + **Refresh Token**: dùng [Zalo OA API Explorer](https://developers.zalo.me/tools/explorer) hoặc OAuth v4 flow

#### Lấy access_token + refresh_token lần đầu (OAuth v4)

Có 2 cách:

**Cách 1 - OA API Explorer (cho dev/test):**
- Vào API Explorer, chọn **OA Access Token** type
- Bấm **Get Access Token** → chọn OA → authorize
- Copy `access_token` + `refresh_token` về

**Cách 2 - OAuth flow đầy đủ (cho production):**
- Tạo authorize URL:
   ```
   https://oauth.zaloapp.com/v4/oa/permission?app_id=<APP_ID>&redirect_uri=<YOUR_CALLBACK>
   ```
- User click → authorize OA → redirect về `<YOUR_CALLBACK>?code=<OAUTH_CODE>`
- Backend exchange code lấy tokens:
   ```bash
   curl -X POST https://oauth.zaloapp.com/v4/oa/access_token \
     -H "secret_key: <APP_SECRET>" \
     -d "code=<OAUTH_CODE>&app_id=<APP_ID>&grant_type=authorization_code"
   ```
- Response có `access_token` (24h) và `refresh_token` (3 tháng)

6. **Verify domain webhook**: trong app → **Domain Authentication** → thêm domain `bot.yourdomain.com` → verify qua TXT record hoặc HTML file → đợi Zalo duyệt (có thể đến 72h)
7. **Cấu hình webhook**: trong OA → **Webhook** → set URL `https://bot.yourdomain.com/webhook/zalo`, chọn các events cần subscribe (user_send_text, user_send_image, follow, unfollow, ...)

### 5.3 OAuth v4 token refresh flow

Access token chỉ có 24h, cần refresh trước khi hết hạn:

```bash
curl -X POST https://oauth.zaloapp.com/v4/oa/access_token \
  -H "secret_key: <APP_SECRET>" \
  -d "refresh_token=<REFRESH_TOKEN>&app_id=<APP_ID>&grant_type=refresh_token"
```

Response:
```json
{
  "access_token": "...",
  "refresh_token": "...",      // refresh_token MỚI - phải save lại
  "expires_in": "90000"
}
```

**Lưu ý cực quan trọng:**
- Mỗi lần refresh, Zalo trả về **refresh_token mới** - phải lưu lại (refresh_token cũ vẫn dùng được nhưng nên dùng cái mới)
- Nếu không dùng OA trong 3 tháng → refresh_token hết hạn → phải reset bằng tay qua portal
- Production: chạy background job refresh access_token mỗi ~20h

### 5.4 Webhook signature verification

Zalo gửi header `X-ZEvent-Signature` với format:
```
X-ZEvent-Signature: mac=<sha256_hex>
```

Hoặc đôi khi không có prefix `mac=` - tùy version. Verify bằng:

```
base_string = app_id + raw_body_json + timestamp + oa_secret_key
mac = SHA256(base_string).hex()
```

Trong đó:
- `app_id` lấy từ body JSON (field `app_id`)
- `raw_body_json` là **raw bytes** của request body, không phải parsed JSON
- `timestamp` lấy từ body JSON (field `timestamp`)
- `oa_secret_key` lấy từ env (NOT app secret - là OA Secret Key)

> ⚠️ Algorithm này có thể thay đổi theo version. **Verify lại với [docs hiện tại](https://developers.zalo.me/docs/api/official-account-api/webhook)** trước khi production. Có forum thread Zalo dev community bàn về cách verify chính xác.

### 5.5 Payload webhook

Zalo gửi nhiều loại event, phân biệt qua field `event_name`:

```json
{
  "app_id": "1234567890",
  "user_id_by_app": "...",
  "event_name": "user_send_text",
  "timestamp": "1735000000000",
  "sender": { "id": "<USER_ID>" },
  "recipient": { "id": "<OA_ID>" },
  "message": {
    "msg_id": "...",
    "text": "Hello"
  }
}
```

Các `event_name` chính:
- `user_send_text` - tin nhắn text từ user
- `user_send_image` - ảnh
- `user_send_link` - link
- `user_send_audio` - audio
- `user_send_file` - file
- `user_send_sticker` - sticker
- `follow` - user follow OA
- `unfollow` - user unfollow
- `user_seen_message` - user đã đọc (giống Telegram read receipts)

### 5.6 Send Message v3 API

Endpoint chính cho **tin nhắn CS** (Customer Service - trong 48h window):
```
POST https://openapi.zalo.me/v3.0/oa/message/cs
Headers:
  access_token: <ACCESS_TOKEN>
  Content-Type: application/json
Body:
{
  "recipient": { "user_id": "<USER_ID>" },
  "message": { "text": "Hello back" }
}
```

Các API gửi message khác cho 3 loại tin (ngoài 48h):
- `/v3.0/oa/message/transaction` - tin giao dịch (cần template được duyệt)
- `/v3.0/oa/message/promotion` - tin truyền thông (cần template + permission)
- `/v3.0/oa/message/transaction` - tin tư vấn (consultation)

Cho chatbot reply user, dùng `/cs` là đủ.

### 5.7 Code template

#### `app/config.py` - thêm fields Zalo:

```python
class Settings(BaseSettings):
    # ... (giữ các fields hiện có)

    # ===== Zalo OA =====
    zalo_oa_app_id: str = ""
    zalo_oa_app_secret: str = ""        # App Secret cho OAuth
    zalo_oa_secret_key: str = ""        # OA Secret Key cho webhook signature
    zalo_oa_access_token: str = ""      # Khởi tạo từ env, sau đó update runtime
    zalo_oa_refresh_token: str = ""     # Same
```

#### `app/services/zalo_token.py` - quản lý + refresh token:

```python
"""
Quản lý access_token cho Zalo OA.

Production tốt hơn: lưu token vào DB hoặc Redis để share giữa nhiều replicas.
Starter này lưu in-memory + refresh tự động.
"""
import asyncio
import logging
import time

import httpx

from app.config import settings

logger = logging.getLogger(__name__)


class ZaloTokenManager:
    OAUTH_URL = "https://oauth.zaloapp.com/v4/oa/access_token"
    REFRESH_BEFORE_EXPIRY_SEC = 3600  # refresh khi còn 1h là hết hạn

    def __init__(self) -> None:
        self._access_token: str = settings.zalo_oa_access_token
        self._refresh_token: str = settings.zalo_oa_refresh_token
        self._expires_at: float = 0  # epoch seconds
        self._lock = asyncio.Lock()

    async def get_access_token(self) -> str:
        # Refresh nếu sắp hết hạn
        if time.time() > self._expires_at - self.REFRESH_BEFORE_EXPIRY_SEC:
            async with self._lock:
                # Double-check sau khi vào lock (race condition)
                if time.time() > self._expires_at - self.REFRESH_BEFORE_EXPIRY_SEC:
                    await self._refresh()
        return self._access_token

    async def _refresh(self) -> None:
        logger.info("Refreshing Zalo OA access token...")
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(
                self.OAUTH_URL,
                headers={"secret_key": settings.zalo_oa_app_secret},
                data={
                    "refresh_token": self._refresh_token,
                    "app_id": settings.zalo_oa_app_id,
                    "grant_type": "refresh_token",
                },
            )
        if r.status_code != 200:
            logger.error("Zalo token refresh failed: %s %s", r.status_code, r.text)
            raise RuntimeError("Cannot refresh Zalo access token")

        data = r.json()
        self._access_token = data["access_token"]
        # IMPORTANT: refresh_token mới mỗi lần - phải lưu lại
        new_refresh = data.get("refresh_token")
        if new_refresh:
            self._refresh_token = new_refresh
            # TODO: persist vào DB hoặc file để khi restart không mất
            await self._persist_refresh_token(new_refresh)

        expires_in = int(data.get("expires_in", 86400))
        self._expires_at = time.time() + expires_in
        logger.info("Zalo token refreshed, expires in %ds", expires_in)

    async def _persist_refresh_token(self, token: str) -> None:
        """
        Lưu refresh_token mới vào nơi persistent.
        Production: lưu vào DB. Starter: log warning để bạn update env tay.
        """
        logger.warning(
            "NEW REFRESH TOKEN (cần update vào env hoặc DB persist):\n%s",
            token,
        )


zalo_token_manager = ZaloTokenManager()
```

#### `app/clients/zalo_oa.py` - client gửi message:

```python
import logging
import httpx

from app.services.zalo_token import zalo_token_manager

logger = logging.getLogger(__name__)


class ZaloOAClient:
    SEND_CS_URL = "https://openapi.zalo.me/v3.0/oa/message/cs"

    async def send_message(self, user_id: str, text: str) -> None:
        if not text:
            return
        # Zalo cs message giới hạn ~2000 chars
        for i in range(0, len(text), 2000):
            await self._send_text(user_id, text[i:i + 2000])

    async def _send_text(self, user_id: str, text: str) -> None:
        access_token = await zalo_token_manager.get_access_token()
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(
                self.SEND_CS_URL,
                headers={
                    "access_token": access_token,
                    "Content-Type": "application/json",
                },
                json={
                    "recipient": {"user_id": user_id},
                    "message": {"text": text},
                },
            )
        if r.status_code >= 400 or r.json().get("error", 0) != 0:
            logger.error(
                "Zalo OA send_message error %s: %s", r.status_code, r.text[:500]
            )


zalo_oa_client = ZaloOAClient()
```

#### `app/webhooks/zalo.py` - webhook handler:

```python
import hashlib
import hmac
import json
import logging

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.zalo_oa import zalo_oa_client
from app.config import settings
from app.database import get_session
from app.dify_client import dify_client
from app.repository import (
    delete_conversation_mapping,
    get_conversation_id,
    save_conversation_id,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/webhook/zalo", tags=["zalo_oa"])

PLATFORM = "zalo_oa"
ERROR_MSG = "⚠️ Có lỗi xảy ra, thử lại sau giúp mình."


def _verify_signature(raw_body: bytes, signature_header: str | None) -> bool:
    """
    Verify X-ZEvent-Signature.

    Algorithm: mac = SHA256(app_id + raw_body_str + timestamp + oa_secret_key)
    Header value có thể có prefix 'mac=' hoặc không (tuỳ version).

    LƯU Ý: verify lại với docs hiện tại trước khi production.
    """
    if not signature_header:
        return False

    try:
        body = json.loads(raw_body)
    except json.JSONDecodeError:
        return False

    app_id = body.get("app_id", "")
    timestamp = body.get("timestamp", "")
    base_string = f"{app_id}{raw_body.decode('utf-8')}{timestamp}{settings.zalo_oa_secret_key}"
    expected = hashlib.sha256(base_string.encode("utf-8")).hexdigest()

    received = signature_header.removeprefix("mac=").strip()
    return hmac.compare_digest(expected, received)


@router.post("")
async def zalo_webhook(
    request: Request,
    x_zevent_signature: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
):
    raw_body = await request.body()

    if not _verify_signature(raw_body, x_zevent_signature):
        logger.warning("Zalo signature verification failed")
        raise HTTPException(status_code=401, detail="Invalid signature")

    payload = await request.json()
    event_name = payload.get("event_name", "")

    # Chỉ xử lý tin text trong starter
    if event_name != "user_send_text":
        logger.info("Skipping Zalo event: %s", event_name)
        return {"ok": True, "skipped": event_name}

    sender_id = payload.get("sender", {}).get("id")
    text = payload.get("message", {}).get("text", "").strip()

    if not sender_id or not text:
        return {"ok": True, "skipped": "no-user-or-text"}

    # Commands
    if text.lower() in ("/reset", "reset"):
        await delete_conversation_mapping(session, PLATFORM, sender_id)
        await zalo_oa_client.send_message(sender_id, "Đã reset cuộc hội thoại.")
        return {"ok": True}

    try:
        conv_id = await get_conversation_id(session, PLATFORM, sender_id)
        result = await dify_client.chat(
            query=text,
            user=f"zalo-{sender_id}",
            conversation_id=conv_id,
        )
        answer = result.get("answer") or "(empty)"
        new_conv_id = result.get("conversation_id")

        if new_conv_id and new_conv_id != conv_id:
            await save_conversation_id(session, PLATFORM, sender_id, new_conv_id)

        await zalo_oa_client.send_message(sender_id, answer)

    except Exception:
        logger.exception("Error handling Zalo event for user=%s", sender_id)
        await zalo_oa_client.send_message(sender_id, ERROR_MSG)

    return {"ok": True}
```

### 5.8 Lưu ý quan trọng

| Vấn đề | Cách handle |
|---|---|
| **48-hour CS window** | Chỉ được dùng `/oa/message/cs` trong 48h từ tin nhắn cuối của user. Ngoài ra cần template tin tư vấn/giao dịch đã duyệt. |
| **Rate limit 10 req/s** | Production cần rate limiter (slowapi hoặc Redis-based) cho phía outbound |
| **Token refresh** | Bắt buộc có background job hoặc lazy refresh (như code trên). Nếu để token hết hạn, gửi message sẽ fail im lặng. |
| **Refresh token expiry 3 tháng** | Nếu OA không dùng 3 tháng → mất hoàn toàn, phải authorize lại từ đầu qua portal. Monitor age của refresh_token. |
| **Domain verification** | Phải verify domain webhook trước khi Zalo cho đăng ký URL. Đợi đến 72h Zalo duyệt. |
| **Permission approval** | Để gửi tin cho user thật (không phải admin OA), cần submit permission for review. |
| **Signature verification chính xác** | Forum dev Zalo có nhiều thread bàn về algorithm chính xác - test kỹ. |
| **Persist refresh_token** | Mỗi lần refresh, refresh_token mới. Phải lưu vào DB để khi restart container không mất token mới nhất. |

### 5.9 Persist refresh token vào DB (production)

Tạo bảng đơn giản trong `app/models.py`:

```python
class OAToken(Base):
    __tablename__ = "oa_tokens"
    platform: Mapped[str] = mapped_column(String(20), primary_key=True)  # "zalo_oa"
    access_token: Mapped[str] = mapped_column(String(500))
    refresh_token: Mapped[str] = mapped_column(String(500))
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
```

Sau đó update `ZaloTokenManager._persist_refresh_token` để write vào table này.

---

## 6. Zalo Mini App (REST, không phải webhook)

### 6.1 Tại sao khác?

**Zalo Mini App không phải chatbot.** Nó là **app full chạy bên trong Zalo** (giống WeChat Mini Programs hoặc Telegram Mini Apps).

Khác biệt cơ bản:
- **OA (Webhook pattern)**: user nhắn cho OA → Zalo push event sang backend → backend gọi API gửi lại tin
- **Mini App (REST pattern)**: Mini App là UI chạy trong Zalo (HTML/JS/React) → frontend gọi REST API của backend → backend gọi Dify → trả response

Pattern là **không có webhook** - thay vào đó là REST endpoint normal có authentication.

### 6.2 Setup Mini App

1. Vào [mini.zalo.me](https://mini.zalo.me) (Zalo Mini App console)
2. Tạo Mini App → lấy **Mini App ID**, **App Secret**
3. Phát triển Mini App bằng `zmp-cli` + `zmp-sdk` (React-based)
4. Trong Mini App config, declare các API/permissions cần (ví dụ network domain cho fetch)

### 6.3 Pattern auth

Mini App backend cần verify request đến từ Mini App thật (không phải gọi từ chỗ khác). Flow chuẩn:

1. **Frontend** (Mini App): gọi `getAccessToken()` từ `zmp-sdk` → có **access_token của user trên Zalo**
2. Frontend gửi POST request lên backend với header `Authorization: Bearer <access_token>` (hoặc field riêng)
3. **Backend**: gọi `https://graph.zalo.me/v2.0/me?access_token=<token>&fields=id,name` để verify token và lấy user info
4. Nếu verify OK → process request, gọi Dify, trả response

### 6.4 Code template

#### `app/config.py` - thêm fields Mini App:

```python
class Settings(BaseSettings):
    # ...
    zalo_miniapp_id: str = ""
    zalo_miniapp_secret: str = ""
    zalo_miniapp_graph_url: str = "https://graph.zalo.me/v2.0/me"
```

#### `app/api/mini_app.py` - REST endpoint:

```python
import logging
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_session
from app.dify_client import dify_client
from app.repository import get_conversation_id, save_conversation_id

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/mini-app", tags=["zalo_miniapp"])

PLATFORM = "zalo_miniapp"


class ChatRequest(BaseModel):
    message: str


class ChatResponse(BaseModel):
    answer: str
    conversation_id: str


async def get_current_user(
    authorization: Annotated[str | None, Header()] = None,
) -> dict:
    """
    Verify Zalo Mini App user token bằng cách gọi Zalo Graph API.
    Trả về dict {id, name, picture, ...} nếu OK.
    """
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer token")

    token = authorization.removeprefix("Bearer ").strip()

    async with httpx.AsyncClient(timeout=15) as client:
        r = await client.get(
            settings.zalo_miniapp_graph_url,
            params={"access_token": token, "fields": "id,name,picture"},
        )

    if r.status_code != 200:
        logger.warning("Zalo Mini App token verify failed: %s", r.text[:300])
        raise HTTPException(status_code=401, detail="Invalid Zalo token")

    data = r.json()
    if "id" not in data:
        raise HTTPException(status_code=401, detail="Token does not resolve to a user")

    return data


@router.post("/chat", response_model=ChatResponse)
async def chat(
    body: ChatRequest,
    user: Annotated[dict, Depends(get_current_user)],
    session: AsyncSession = Depends(get_session),
):
    user_id = str(user["id"])
    text = body.message.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Empty message")

    conv_id = await get_conversation_id(session, PLATFORM, user_id)
    result = await dify_client.chat(
        query=text,
        user=f"zaloapp-{user_id}",
        conversation_id=conv_id,
    )

    new_conv_id = result.get("conversation_id") or ""
    if new_conv_id and new_conv_id != conv_id:
        await save_conversation_id(session, PLATFORM, user_id, new_conv_id)

    return ChatResponse(
        answer=result.get("answer", ""),
        conversation_id=new_conv_id,
    )
```

### 6.5 Frontend Mini App gọi API

Phía Mini App (React + zmp-sdk):

```javascript
import { getAccessToken } from 'zmp-sdk/apis';

async function sendChat(message) {
  const { accessToken } = await getAccessToken();

  const res = await fetch('https://bot.yourdomain.com/api/mini-app/chat', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Authorization': `Bearer ${accessToken}`,
    },
    body: JSON.stringify({ message }),
  });

  if (!res.ok) {
    throw new Error('Chat API failed');
  }
  return await res.json();
}
```

### 6.6 Lưu ý

- **CORS**: Mini App chạy trong WebView của Zalo. Backend cần allow origin của Mini App. Thêm CORSMiddleware vào FastAPI:
  ```python
  from fastapi.middleware.cors import CORSMiddleware
  app.add_middleware(
      CORSMiddleware,
      allow_origins=["*"],  # production nên restrict
      allow_methods=["POST", "GET", "OPTIONS"],
      allow_headers=["*"],
  )
  ```
- **Network domain whitelist**: trong Mini App config phải declare domain backend, không có thì fetch bị block
- **Streaming response**: nếu muốn UX kiểu typewriter, dùng SSE (Server-Sent Events) hoặc WebSocket, gọi Dify ở mode streaming
- **Không cần signature verification** (như webhook) - chỉ cần verify access_token qua Graph API
- **Caching user info**: mỗi request gọi `/v2.0/me` sẽ làm tăng latency. Cache user info theo token với TTL ngắn (Redis 5 phút).

---

## 7. Tích hợp tất cả vào project

### 7.1 Update `app/main.py`

```python
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.mini_app import router as miniapp_router
from app.webhooks.facebook import router as facebook_router
from app.webhooks.telegram import router as telegram_router
from app.webhooks.zalo import router as zalo_router

# ... (giữ lifespan và logging)

app = FastAPI(title="Dify Multi-Platform Bot", lifespan=lifespan)

# CORS cho Mini App
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["POST", "GET", "OPTIONS"],
    allow_headers=["*"],
)

# Register routers
app.include_router(telegram_router)
app.include_router(facebook_router)
app.include_router(zalo_router)
app.include_router(miniapp_router)


@app.get("/health")
async def health():
    return {"status": "ok"}
```

### 7.2 Update `requirements.txt`

Không cần dependencies mới - tất cả dùng `httpx` đã có. Nếu thêm Redis (cho cache token) hoặc background queue thì thêm sau.

---

## 8. ENV variables tổng hợp

`.env` hoàn chỉnh sau khi extend:

```env
# ===== Dify =====
DIFY_API_BASE=http://dify-api:5001/v1
DIFY_API_KEY=app-xxxxxxxxxxxx

# ===== Telegram =====
TELEGRAM_BOT_TOKEN=
TELEGRAM_WEBHOOK_SECRET=

# ===== Facebook Page Messenger =====
FB_APP_SECRET=                          # App Settings → Basic → App Secret
FB_VERIFY_TOKEN=                        # Tự đặt - dùng cho GET handshake
FB_PAGE_ACCESS_TOKEN=                   # Messenger → Generate Token
FB_GRAPH_API_VERSION=v25.0

# ===== Zalo OA =====
ZALO_OA_APP_ID=                         # Dashboard app developer
ZALO_OA_APP_SECRET=                     # App Secret Key (cho OAuth)
ZALO_OA_SECRET_KEY=                     # OA Secret Key (cho webhook sig - khác App Secret!)
ZALO_OA_ACCESS_TOKEN=                   # Khởi tạo lần đầu - sau đó auto refresh
ZALO_OA_REFRESH_TOKEN=                  # Same - lưu lại refresh_token mới nhất

# ===== Zalo Mini App =====
ZALO_MINIAPP_ID=
ZALO_MINIAPP_SECRET=

# ===== Database & App =====
DATABASE_URL=sqlite+aiosqlite:///./data/bot.db
LOG_LEVEL=INFO
REQUEST_TIMEOUT=90
```

---

## 9. Testing checklist

### 9.1 Test riêng từng platform với curl (skip signature)

Tạm thời comment dòng verify signature, test handler logic:

**FB webhook:**
```bash
curl -X POST http://localhost:8001/webhook/facebook \
  -H "Content-Type: application/json" \
  -d '{
    "object": "page",
    "entry": [{
      "id": "PAGE_ID",
      "messaging": [{
        "sender": {"id": "PSID_123"},
        "recipient": {"id": "PAGE_ID"},
        "message": {"mid": "m_1", "text": "Hello"}
      }]
    }]
  }'
```

**Zalo webhook:**
```bash
curl -X POST http://localhost:8001/webhook/zalo \
  -H "Content-Type: application/json" \
  -d '{
    "app_id": "1234567890",
    "event_name": "user_send_text",
    "timestamp": "1735000000000",
    "sender": {"id": "USER_123"},
    "message": {"msg_id": "msg_1", "text": "Hello"}
  }'
```

**Mini App REST:**
```bash
curl -X POST http://localhost:8001/api/mini-app/chat \
  -H "Authorization: Bearer <ZALO_USER_ACCESS_TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{"message": "Hello"}'
```

### 9.2 Test FB handshake (GET)

```bash
curl "http://localhost:8001/webhook/facebook?hub.mode=subscribe&hub.verify_token=YOUR_TOKEN&hub.challenge=12345"
# → phải trả về "12345" plain text
```

### 9.3 End-to-end checklist

| Platform | Bước verify |
|---|---|
| Telegram | Gửi tin trong app, bot reply |
| FB | Gửi tin từ FB Page (chế độ test với admin/tester role trước khi App Review) |
| Zalo OA | Quét QR OA, kết bạn, nhắn tin |
| Mini App | Mở Mini App qua zmp-cli `start` (preview) hoặc QR test trong Zalo |

### 9.4 Smoke test toàn bộ

```bash
# Tất cả endpoints phải tồn tại
curl http://localhost:8001/docs   # Swagger UI list endpoints
curl http://localhost:8001/health
```

---

## 10. Production hardening

### 10.1 Background processing

Cho FB (5s timeout) và Zalo (cũng nên ACK nhanh), nên dùng `BackgroundTasks` của FastAPI hoặc external queue:

- **Light load**: `fastapi.BackgroundTasks` - đủ dùng
- **Heavy load**: ARQ (Redis), Celery (Redis/RabbitMQ), hoặc Dramatiq

Pattern: webhook handler ACK 200 ngay, đẩy task vào queue, worker xử lý Dify call + send reply async.

### 10.2 Idempotency (tránh duplicate)

FB, Zalo có thể retry nếu không thấy 200 trong timeout. Tạo bảng `processed_messages`:

```python
class ProcessedMessage(Base):
    __tablename__ = "processed_messages"
    platform: Mapped[str] = mapped_column(String(20), primary_key=True)
    message_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    processed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
```

Mỗi event check `(platform, message.mid/msg_id)` - nếu đã có thì skip.

### 10.3 Token rotation (Zalo)

Background job refresh token mỗi ~20h:

```python
import asyncio
from app.services.zalo_token import zalo_token_manager

async def token_refresh_loop():
    while True:
        try:
            await zalo_token_manager.get_access_token()  # tự refresh nếu cần
        except Exception:
            logger.exception("Token refresh failed")
        await asyncio.sleep(3600)  # check mỗi 1h

# Trong lifespan:
@asynccontextmanager
async def lifespan(app):
    await init_db()
    task = asyncio.create_task(token_refresh_loop())
    yield
    task.cancel()
```

### 10.4 Logging structured

Thay basic format bằng JSON logging (`python-json-logger`) để dễ ship vào Loki/CloudWatch/Datadog. Mỗi log line có: `timestamp`, `level`, `platform`, `user_id`, `event`, `latency_ms`.

### 10.5 Rate limiting

- **Inbound**: thêm `slowapi` để hạn chế webhook spam (theo IP của Telegram/FB/Zalo - dùng allowlist IP của họ)
- **Outbound**: rate limit khi gọi Dify (concurrency limit qua semaphore) và khi gọi Send API của từng platform (FB ~600 req/min/page, Zalo 10 req/s)

### 10.6 Health check sâu

Endpoint `/health` hiện chỉ trả `ok`. Tốt hơn nên check:
- DB connection
- Dify API reachable
- Zalo token còn hạn (cảnh báo nếu < 1h)

### 10.7 Monitoring metrics

Track:
- Webhook latency (per platform)
- Signature verification failures (alert nếu spike)
- Dify call failure rate
- Send API failure rate (per platform)
- Token age (Zalo refresh_token age)

Prometheus exporter: `prometheus-fastapi-instrumentator`.

---

## 11. So sánh nhanh 3 nền tảng

| Khía cạnh | Telegram | FB Page Messenger | Zalo OA | Zalo Mini App |
|---|---|---|---|---|
| **Pattern** | Webhook | Webhook | Webhook | REST API |
| **Auth ngoài-vào** | Header secret token | HMAC-SHA256 + App Secret | SHA256 + OA Secret Key | Bearer token verify qua Graph API |
| **Webhook verify lần đầu** | Không | Có (GET handshake) | Không (chỉ verify domain) | N/A |
| **Token expiry** | Vĩnh viễn | 60 ngày (short-lived) hoặc never (System User) | 24h access + 90 ngày refresh | User access token (vài giờ) |
| **Token refresh** | Không cần | Manual hoặc System User | **Bắt buộc auto-refresh** | Frontend tự lấy mỗi lần |
| **Messaging window** | Không có | 24h (sau cần Message Tag) | 48h CS window (sau cần template) | N/A (user chủ động) |
| **Reply timeout** | Không strict | **5s** (phải ACK trước) | Vài giây | Bình thường REST |
| **Rate limit reply** | ~30 msg/s | ~600/min/page | **10/s** | Same Zalo OA |
| **App review** | Không | Có (cho permission) | Có (cho permission) | Có (publish Mini App) |
| **Khó nhất** | Bảo mật secret | App Review + 24h window | Token refresh + domain verify | Setup zmp-cli + permissions |

---

## Tham khảo

- [Facebook Messenger Platform docs](https://developers.facebook.com/docs/messenger-platform/)
- [Facebook webhook events reference](https://developers.facebook.com/docs/messenger-platform/reference/webhook-events/messages/)
- [Zalo OA Developer docs](https://developers.zalo.me/docs/api/official-account-api)
- [Zalo OA webhook events](https://developers.zalo.me/docs/api/official-account-api/webhook)
- [Zalo OAuth v4](https://developers.zalo.me/docs/api/social-api-4)
- [Zalo Mini App docs](https://mini.zalo.me/intro/)
- [Zalo Mini App SDK (zmp-sdk)](https://mini.zalo.me/intro/sdk)

---

## Checklist triển khai cuối cùng

- [ ] Refactor: move `telegram_client.py` vào `app/clients/telegram.py`, update imports
- [ ] Thêm `app/clients/facebook.py`, `app/clients/zalo_oa.py`
- [ ] Thêm `app/services/zalo_token.py` cho token refresh
- [ ] Thêm `app/webhooks/facebook.py`, `app/webhooks/zalo.py`
- [ ] Thêm `app/api/mini_app.py`
- [ ] Update `app/config.py` thêm các settings mới
- [ ] Update `app/main.py` register các routers + CORS middleware
- [ ] Cập nhật `.env.example` thêm các vars mới
- [ ] Test từng platform riêng với curl (mock signature)
- [ ] Setup credentials thực cho từng platform
- [ ] Deploy + đăng ký webhook URL với từng platform
- [ ] End-to-end test trên từng app thật
- [ ] Setup background token refresh job cho Zalo
- [ ] Setup idempotency table để tránh duplicate
- [ ] Production: structured logging, rate limiting, monitoring
