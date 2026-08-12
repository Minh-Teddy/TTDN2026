"""Admin API và SPA cho nền tảng chatbot Dify multi-tenant."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.admin.notification_bus import listen_loop
from app.admin.routes.admin_intake_schemas import router as admin_intake_router
from app.admin.routes.auth import router as auth_router
from app.admin.routes.bots import router as bots_router
from app.admin.routes.customers import router as customers_router
from app.admin.routes.facebook import router as facebook_router
from app.admin.routes.intake import router as intake_router
from app.admin.routes.knowledge import router as knowledge_router
from app.admin.routes.lazada import router as lazada_router
from app.admin.routes.monitoring import router as monitoring_router
from app.admin.routes.notifications import router as notifications_router
from app.admin.routes.telegram import router as telegram_router
from app.admin.routes.zalo import router as zalo_router
from app.admin.routes.zalo_user import router as zalo_user_router
from app.core.config import settings
from app.core.database import init_db

logger = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(_: FastAPI):
    if settings.auto_create_tables:
        await init_db()
    notification_task = asyncio.create_task(listen_loop())
    yield
    notification_task.cancel()
    await asyncio.gather(notification_task, return_exceptions=True)


app = FastAPI(title="Dify Chatbot Admin", lifespan=lifespan)
origins = [value.strip() for value in settings.admin_cors_origins.split(",") if value.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins or ["*"],
    allow_credentials="*" not in origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

for router in (
    auth_router, bots_router, knowledge_router, intake_router, telegram_router,
    facebook_router, zalo_router, zalo_user_router, lazada_router,
    monitoring_router, notifications_router, customers_router,
    admin_intake_router,
):
    app.include_router(router)


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "service": "native-ai-chatbot-admin"}


class SPAStaticFiles(StaticFiles):
    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if response.status_code == 404:
            response = await super().get_response("index.html", scope)
        if path in ("", "/", "index.html") or not path.startswith("assets/"):
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            response.headers["Pragma"] = "no-cache"
        return response


if STATIC_DIR.exists():
    app.mount("/", SPAStaticFiles(directory=str(STATIC_DIR), html=True), name="spa")
