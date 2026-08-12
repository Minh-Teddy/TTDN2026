"""Telegram-only AI chatbot service."""

from __future__ import annotations

import logging
import os
import secrets
from contextlib import asynccontextmanager

import httpx
from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Request

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger(__name__)
TELEGRAM_API = "https://api.telegram.org"
MAX_MESSAGE_LENGTH = 4096
conversations: dict[int, list[dict[str, str]]] = {}


def env(name: str, *, required: bool = False) -> str:
    value = os.getenv(name, "").strip()
    if required and not value:
        raise RuntimeError(f"Thiếu biến môi trường {name}")
    return value


async def telegram(method: str, payload: dict) -> dict:
    token = env("TELEGRAM_BOT_TOKEN", required=True)
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(f"{TELEGRAM_API}/bot{token}/{method}", json=payload)
    data = response.json()
    if response.is_error or not data.get("ok"):
        raise RuntimeError(data.get("description", "Telegram API error"))
    return data["result"]


async def send_message(chat_id: int, text: str) -> None:
    for start in range(0, len(text), MAX_MESSAGE_LENGTH):
        await telegram("sendMessage", {"chat_id": chat_id, "text": text[start:start + MAX_MESSAGE_LENGTH]})


async def ask_ai(chat_id: int, text: str) -> str:
    history = conversations.setdefault(chat_id, [])
    history.append({"role": "user", "content": text})
    history[:] = history[-10:]
    payload = {
        "model": os.getenv("OPENAI_MODEL", "gpt-4.1-mini"),
        "instructions": os.getenv("SYSTEM_PROMPT", "Bạn là trợ lý Telegram hữu ích. Hãy trả lời rõ ràng, ngắn gọn bằng tiếng Việt."),
        "input": history,
        "store": False,
    }
    async with httpx.AsyncClient(timeout=60) as client:
        response = await client.post(
            "https://api.openai.com/v1/responses",
            headers={"Authorization": f"Bearer {env('OPENAI_API_KEY', required=True)}"},
            json=payload,
        )
    if response.is_error:
        logger.error("OpenAI API error: status=%s body=%s", response.status_code, response.text[:500])
        raise RuntimeError("OpenAI API error")
    data = response.json()
    answer = data.get("output_text", "").strip()
    if not answer:
        answer = "".join(
            content.get("text", "")
            for item in data.get("output", [])
            for content in item.get("content", [])
            if content.get("type") == "output_text"
        ).strip()
    answer = answer or "Mình chưa thể tạo câu trả lời."
    history.append({"role": "assistant", "content": answer})
    history[:] = history[-10:]
    return answer


@asynccontextmanager
async def lifespan(_: FastAPI):
    public_url = env("PUBLIC_BASE_URL").rstrip("/")
    if public_url and env("TELEGRAM_BOT_TOKEN"):
        await telegram("setWebhook", {
            "url": f"{public_url}/webhook/telegram",
            "secret_token": env("TELEGRAM_WEBHOOK_SECRET", required=True),
            "allowed_updates": ["message"],
        })
        logger.info("Telegram webhook configured: %s/webhook/telegram", public_url)
    yield


app = FastAPI(title="Telegram AI Chatbot", version="1.0.0", lifespan=lifespan)


@app.get("/")
async def root() -> dict:
    return {"service": "telegram-ai-chatbot", "status": "ok"}


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}


async def process_message(chat_id: int, text: str) -> None:
    try:
        await telegram("sendChatAction", {"chat_id": chat_id, "action": "typing"})
        await send_message(chat_id, await ask_ai(chat_id, text))
    except Exception:
        logger.exception("Không xử lý được tin nhắn Telegram chat_id=%s", chat_id)
        try:
            await send_message(chat_id, "Có lỗi xảy ra, bạn vui lòng thử lại sau.")
        except Exception:
            logger.exception("Không gửi được thông báo lỗi Telegram chat_id=%s", chat_id)


@app.post("/webhook/telegram")
async def webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
) -> dict:
    expected = env("TELEGRAM_WEBHOOK_SECRET", required=True)
    if not x_telegram_bot_api_secret_token or not secrets.compare_digest(x_telegram_bot_api_secret_token, expected):
        raise HTTPException(status_code=401, detail="Webhook secret không hợp lệ")
    update = await request.json()
    message = update.get("message") or update.get("edited_message")
    if not message:
        return {"ok": True, "skipped": "unsupported-update"}
    chat_id = (message.get("chat") or {}).get("id")
    text = (message.get("text") or "").strip()
    if chat_id is None or not text:
        return {"ok": True, "skipped": "no-text"}
    if text.startswith("/start"):
        await send_message(chat_id, "Xin chào! Hãy gửi câu hỏi cho mình. Dùng /reset để bắt đầu lại.")
    elif text.startswith("/help"):
        await send_message(chat_id, "Gửi tin nhắn để trò chuyện. Các lệnh: /start, /help, /reset.")
    elif text.startswith("/reset"):
        conversations.pop(chat_id, None)
        await send_message(chat_id, "Đã xóa ngữ cảnh cuộc trò chuyện.")
    else:
        background_tasks.add_task(process_message, chat_id, text)
    return {"ok": True}
