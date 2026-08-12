"""Zalo OA OAuth v4 access_token manager.

Hai chế độ song song:
  - LEGACY (1 OA chung): token lấy từ .env/bảng `oa_tokens` — hành vi cũ.
  - MULTI-TENANT (per-OA): token lưu mã hoá trong `zalo_oa_links`, mỗi OA 1 bộ,
    tự refresh theo `oa_id`. Tất cả OA dùng CHUNG app (app_id/app_secret ở .env).
"""
import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone

import httpx

from app.core.config import settings
from app.core.crypto import decrypt, encrypt
from app.core.database import session_scope
from app.core.repository import (
    get_oa_token,
    get_zalo_oa_plain,
    list_zalo_oas,
    update_zalo_oa_token,
    upsert_oa_token,
)

logger = logging.getLogger(__name__)

PLATFORM = "zalo_oa"
# access_token Zalo OA sống ~25h. Mặc định nếu API không trả expires_in.
DEFAULT_EXPIRES_IN = 90000


class ZaloTokenManager:
    OAUTH_URL = "https://oauth.zaloapp.com/v4/oa/access_token"
    REFRESH_BEFORE_EXPIRY_SEC = 3600

    def __init__(self) -> None:
        # ----- legacy (1 OA chung) -----
        self._access_token: str = ""
        self._refresh_token: str = ""
        self._expires_at: float = 0
        self._lock = asyncio.Lock()
        self._loaded = False
        # ----- multi-tenant (per-OA) -----
        self._oa_lock = asyncio.Lock()

    # ===================================================================
    # LEGACY — 1 OA chung qua .env / bảng oa_tokens (giữ nguyên hành vi cũ)
    # ===================================================================

    async def _load_from_db(self) -> None:
        async with session_scope() as session:
            row = await get_oa_token(session, PLATFORM)
            if row:
                self._access_token = row.access_token
                self._refresh_token = row.refresh_token
                self._expires_at = row.expires_at.timestamp()
                logger.info(
                    "Loaded Zalo token from DB, expires_at=%s",
                    row.expires_at.isoformat(),
                )
            else:
                self._access_token = settings.zalo_oa_access_token
                self._refresh_token = settings.zalo_oa_refresh_token
                self._expires_at = 0
                if self._access_token and self._refresh_token:
                    logger.info("Seeding Zalo tokens from env into DB")
                    await upsert_oa_token(
                        session,
                        PLATFORM,
                        self._access_token,
                        self._refresh_token,
                        datetime.utcnow(),
                    )
                else:
                    logger.warning(
                        "Zalo OA tokens not configured (env empty, DB empty)."
                    )
        self._loaded = True

    async def get_access_token(self) -> str:
        if not self._loaded:
            async with self._lock:
                if not self._loaded:
                    await self._load_from_db()

        if time.time() > self._expires_at - self.REFRESH_BEFORE_EXPIRY_SEC:
            async with self._lock:
                if time.time() > self._expires_at - self.REFRESH_BEFORE_EXPIRY_SEC:
                    await self._refresh()

        return self._access_token

    async def _refresh(self) -> None:
        if not self._refresh_token:
            raise RuntimeError("Zalo refresh_token is empty — cannot refresh")

        logger.info("Refreshing Zalo OA access token (legacy)...")
        data = await self._call_refresh(self._refresh_token)

        self._access_token = data["access_token"]
        new_refresh = data.get("refresh_token")
        if new_refresh:
            self._refresh_token = new_refresh

        expires_in = int(data.get("expires_in", 86400))
        self._expires_at = time.time() + expires_in
        expires_at_dt = datetime.utcnow() + timedelta(seconds=expires_in)

        async with session_scope() as session:
            await upsert_oa_token(
                session,
                PLATFORM,
                self._access_token,
                self._refresh_token,
                expires_at_dt,
            )

        logger.info("Zalo token refreshed (legacy), expires in %ds", expires_in)

    # ===================================================================
    # MULTI-TENANT — token theo từng OA (zalo_oa_links)
    # ===================================================================

    async def get_access_token_for_oa(self, oa_id: str) -> str:
        """Trả access_token còn hạn của 1 OA; tự refresh nếu sắp/đã hết hạn."""
        async with session_scope() as session:
            link = await get_zalo_oa_plain(session, oa_id)
            if link is None:
                raise RuntimeError(f"Zalo OA {oa_id} chưa được nối (không có trong DB)")
            access = decrypt(link.access_token_enc) if link.access_token_enc else ""
            refresh = decrypt(link.refresh_token_enc) if link.refresh_token_enc else ""
            expires_at = link.token_expires_at
            link_id = link.id

        now = datetime.now(timezone.utc)
        threshold = timedelta(seconds=self.REFRESH_BEFORE_EXPIRY_SEC)
        if access and expires_at and expires_at - threshold > now:
            return access

        async with self._oa_lock:
            return await self._refresh_oa(link_id, refresh)

    async def _refresh_oa(self, link_id, refresh_token: str) -> str:
        if not refresh_token:
            raise RuntimeError("Zalo OA refresh_token rỗng — không thể refresh")

        data = await self._call_refresh(refresh_token)
        new_access = data["access_token"]
        new_refresh = data.get("refresh_token") or refresh_token
        expires_in = int(data.get("expires_in", DEFAULT_EXPIRES_IN))
        expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)

        async with session_scope() as session:
            await update_zalo_oa_token(
                session,
                link_id,
                encrypt(new_access),
                encrypt(new_refresh),
                expires_at,
            )
        logger.info("Refreshed Zalo OA token link=%s, expires in %ds", link_id, expires_in)
        return new_access

    async def refresh_all_oas(self) -> None:
        """Refresh token cho mọi OA sắp hết hạn (gọi trong vòng nền)."""
        async with session_scope() as session:
            links = await list_zalo_oas(session)
            items = [
                (l.id, l.oa_id, l.token_expires_at, l.refresh_token_enc) for l in links
            ]

        now = datetime.now(timezone.utc)
        threshold = timedelta(seconds=self.REFRESH_BEFORE_EXPIRY_SEC)
        for link_id, oa_id, expires_at, refresh_enc in items:
            if expires_at and expires_at - threshold > now:
                continue  # còn hạn -> bỏ qua
            try:
                async with self._oa_lock:
                    await self._refresh_oa(
                        link_id, decrypt(refresh_enc) if refresh_enc else ""
                    )
            except Exception:
                logger.exception("Refresh Zalo OA %s thất bại", oa_id)

    # ===================================================================
    # Chung
    # ===================================================================

    async def _call_refresh(self, refresh_token: str) -> dict:
        """Gọi API đổi refresh_token -> token mới. Dùng app chung ở .env."""
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(
                self.OAUTH_URL,
                headers={"secret_key": settings.zalo_oa_app_secret},
                data={
                    "refresh_token": refresh_token,
                    "app_id": settings.zalo_oa_app_id,
                    "grant_type": "refresh_token",
                },
            )
        if r.status_code != 200:
            logger.error("Zalo token refresh HTTP %s: %s", r.status_code, r.text[:500])
            raise RuntimeError("Zalo refresh failed (HTTP)")
        data = r.json()
        if "access_token" not in data:
            logger.error("Zalo refresh returned no access_token: %s", data)
            raise RuntimeError("Zalo refresh failed (no token)")
        return data


zalo_token_manager = ZaloTokenManager()


async def token_refresh_loop(interval_seconds: int = 3600) -> None:
    """Vòng nền: giữ token tươi cho cả legacy (.env) lẫn mọi OA multi-tenant."""
    while True:
        # Legacy chỉ chạy khi .env có cấu hình token — tránh log lỗi vô ích.
        if settings.zalo_oa_refresh_token or settings.zalo_oa_access_token:
            try:
                await zalo_token_manager.get_access_token()
            except Exception:
                logger.exception("Zalo legacy token refresh failed")
        try:
            await zalo_token_manager.refresh_all_oas()
        except Exception:
            logger.exception("Zalo per-OA token refresh loop failed")
        await asyncio.sleep(interval_seconds)
