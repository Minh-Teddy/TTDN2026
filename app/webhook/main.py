"""
app/webhook/main.py — PROCESS 1 (port 8001).

Nhận tin nhắn từ Facebook / Telegram / Zalo, gọi Dify, trả lời.
Chạy 24/7. Tách hẳn admin để admin lỗi cũng không làm chết webhook.
"""

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

from app.core.config import settings
from app.core.database import init_db
from app.services.deferred_reply import deferred_reply_loop
from app.services.lazada_token import lazada_token_refresh_loop
from app.services.zalo_token import token_refresh_loop
from app.webhook.facebook import router as facebook_router
from app.webhook.lazada import router as lazada_router
from app.webhook.telegram import router as telegram_router
from app.webhook.zalo import router as zalo_router
from app.webhook.zalo_user import router as zalo_user_router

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

    token_task: asyncio.Task | None = None
    lazada_token_task: asyncio.Task | None = None
    if settings.zalo_oa_app_id and settings.zalo_oa_app_secret:
        token_task = asyncio.create_task(token_refresh_loop(3600))
        logger.info("Started Zalo token refresh loop")
    else:
        logger.info("Zalo OA not configured — skipping token refresh loop")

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

    if token_task:
        token_task.cancel()
        try:
            await token_task
        except asyncio.CancelledError:
            pass

    if lazada_token_task:
        lazada_token_task.cancel()
        try:
            await lazada_token_task
        except asyncio.CancelledError:
            pass



app = FastAPI(title="Dify Multi-Platform Webhook", lifespan=lifespan)

app.include_router(telegram_router)
app.include_router(zalo_router)
app.include_router(zalo_user_router)
app.include_router(facebook_router)
app.include_router(lazada_router)


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}


@app.get("/")
async def root() -> dict:
    return {
        "service": "native-ai-webhook",
        "platforms": ["telegram", "zalo_oa", "facebook", "lazada"],
        "endpoints": {
            "telegram_webhook": "/webhook/telegram",
            "zalo_webhook": "/webhook/zalo",
            "facebook_webhook": "/webhook/facebook",
            "lazada_webhook": "/webhook/lazada",
            "health": "/health",
            "docs": "/docs",
        },
    }


# Thư mục chứa file xác thực quyền sở hữu domain của Zalo (zalo_verifier*.html).
# Bỏ file Zalo cấp vào đây rồi deploy lại; Zalo sẽ GET file này để xác thực domain
# trước khi cho đặt webhook URL.
_ZALO_VERIFY_DIR = Path(__file__).parent / "zalo_verify"


@app.get("/{filename}")
async def zalo_domain_verify(filename: str) -> FileResponse:
    """Phục vụ file xác thực domain của Zalo tại đường dẫn gốc.

    Zalo yêu cầu file truy cập được tại
    https://<domain>/zalo_verifier<token>.html. App webhook chỉ trả JSON nên cần
    route riêng này. Chỉ phục vụ đúng các file zalo_verifier*.html trong thư mục
    zalo_verify/ — mọi đường dẫn khác trả 404 (không lộ file hệ thống).
    """
    if (
        not filename.startswith("zalo_verifier")
        or not filename.endswith(".html")
        or "/" in filename
        or ".." in filename
    ):
        raise HTTPException(status_code=404, detail="Not found")
    path = _ZALO_VERIFY_DIR / filename
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Verifier file not found")
    return FileResponse(path, media_type="text/html")
