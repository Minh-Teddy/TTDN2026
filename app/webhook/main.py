"""
app/webhook/main.py — PROCESS 1 (port 8001).

Nhận tin nhắn từ Facebook / Telegram / Zalo, gọi Dify, trả lời.
Chạy 24/7. Tách hẳn admin để admin lỗi cũng không làm chết webhook.
"""

import asyncio
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI

from app.core.config import settings
from app.core.database import init_db
from app.services.deferred_reply import deferred_reply_loop
from app.services.lazada_token import lazada_token_refresh_loop
from app.webhook.lazada import router as lazada_router
from app.webhook.telegram import router as telegram_router

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
# httpx log full URL ở INFO -> lộ access_token / page token / Dify key vào log. Tắt.
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.auto_create_tables:
        await init_db()

    lazada_token_task: asyncio.Task | None = None
    if settings.lazada_app_key and settings.lazada_app_secret:
        lazada_token_task = asyncio.create_task(lazada_token_refresh_loop())
        logger.info("Started Lazada token refresh loop")
    else:
        logger.info("Lazada not configured - skipping token refresh loop")

    # Poller trả lời hẹn-giờ (giờ hoạt động bot). An toàn nhiều worker nhờ SKIP LOCKED.
    deferred_task = asyncio.create_task(deferred_reply_loop())

    yield

    deferred_task.cancel()
    try:
        await deferred_task
    except asyncio.CancelledError:
        pass

    if lazada_token_task:
        lazada_token_task.cancel()
        try:
            await lazada_token_task
        except asyncio.CancelledError:
            pass



app = FastAPI(title="Native AI Webhook", lifespan=lifespan)

app.include_router(telegram_router)
app.include_router(lazada_router)


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}


@app.get("/")
async def root() -> dict:
    return {
        "service": "native-ai-webhook",
        "platforms": ["telegram", "lazada"],
        "endpoints": {
            "telegram_webhook": "/webhook/telegram",
            "lazada_webhook": "/webhook/lazada",
            "health": "/health",
            "docs": "/docs",
        },
    }


