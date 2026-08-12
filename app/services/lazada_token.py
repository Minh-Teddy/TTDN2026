"""Lazada seller access-token manager."""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from app.clients.lazada import LazadaAPIError, lazada_client
from app.core.config import settings
from app.core.crypto import decrypt, encrypt
from app.core.database import session_scope
from app.core.repository import (
    get_lazada_shop_plain,
    list_lazada_shops,
    mark_lazada_shop_error,
    update_lazada_shop_token,
)

logger = logging.getLogger(__name__)

DEFAULT_EXPIRES_IN = 86400


class LazadaTokenManager:
    """Refresh and serve encrypted Lazada seller tokens."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()

    @property
    def refresh_before_expiry(self) -> timedelta:
        seconds = settings.lazada_token_refresh_before_expiry_sec or 1800
        return timedelta(seconds=seconds)

    async def get_access_token_for_seller(self, seller_id: str) -> str:
        """Return a fresh access token for one Lazada seller."""
        async with session_scope() as session:
            link = await get_lazada_shop_plain(session, seller_id)
            if link is None:
                raise RuntimeError(f"Lazada seller {seller_id} is not linked")
            link_id = link.id
            status = link.status
            access = decrypt(link.access_token_enc) if link.access_token_enc else ""
            refresh = decrypt(link.refresh_token_enc) if link.refresh_token_enc else ""
            expires_at = _as_utc(link.token_expires_at)
            refresh_expires_at = _as_utc(link.refresh_token_expires_at)

        if status != "connected":
            raise RuntimeError(f"Lazada seller {seller_id} is not connected")

        now = datetime.now(timezone.utc)
        if access and expires_at and expires_at - self.refresh_before_expiry > now:
            return access

        async with self._lock:
            return await self._refresh_shop(
                link_id,
                seller_id,
                refresh,
                previous_refresh_expires_at=refresh_expires_at,
            )

    async def refresh_all_shops(self) -> None:
        """Refresh every connected seller whose access token is close to expiry."""
        async with session_scope() as session:
            links = await list_lazada_shops(session)
            items = [
                (
                    link.id,
                    link.seller_id,
                    _as_utc(link.token_expires_at),
                    link.refresh_token_enc,
                    _as_utc(link.refresh_token_expires_at),
                )
                for link in links
            ]

        now = datetime.now(timezone.utc)
        for link_id, seller_id, expires_at, refresh_enc, refresh_expires_at in items:
            if expires_at and expires_at - self.refresh_before_expiry > now:
                continue
            try:
                refresh = decrypt(refresh_enc) if refresh_enc else ""
                async with self._lock:
                    await self._refresh_shop(
                        link_id,
                        seller_id,
                        refresh,
                        previous_refresh_expires_at=refresh_expires_at,
                    )
            except Exception:
                logger.exception("Refresh Lazada seller %s failed", seller_id)

    async def _refresh_shop(
        self,
        link_id: uuid.UUID,
        seller_id: str,
        refresh_token: str,
        *,
        previous_refresh_expires_at: datetime | None,
    ) -> str:
        if not refresh_token:
            await self._mark_error(link_id, "Missing Lazada refresh_token", status="expired")
            raise RuntimeError("Lazada refresh_token is empty")

        now = datetime.now(timezone.utc)
        if previous_refresh_expires_at and previous_refresh_expires_at <= now:
            await self._mark_error(link_id, "Lazada refresh_token expired", status="expired")
            raise RuntimeError("Lazada refresh_token expired")

        try:
            payload = _token_payload(await lazada_client.refresh_token(refresh_token))
        except LazadaAPIError as exc:
            await self._mark_error(
                link_id,
                f"Lazada refresh failed: {exc.code or exc}",
                status="connected",
            )
            raise

        new_access = str(payload.get("access_token") or "")
        if not new_access:
            await self._mark_error(link_id, "Lazada refresh returned no access_token")
            raise RuntimeError("Lazada refresh returned no access_token")

        new_refresh = str(payload.get("refresh_token") or refresh_token)
        expires_in = int(payload.get("expires_in") or DEFAULT_EXPIRES_IN)
        refresh_expires_in = int(payload.get("refresh_expires_in") or 0)
        expires_at = now + timedelta(seconds=expires_in)
        refresh_expires_at = (
            now + timedelta(seconds=refresh_expires_in)
            if refresh_expires_in > 0
            else previous_refresh_expires_at
        )

        async with session_scope() as session:
            await update_lazada_shop_token(
                session,
                link_id,
                encrypt(new_access),
                encrypt(new_refresh),
                expires_at,
                refresh_expires_at,
            )

        logger.info("Refreshed Lazada seller %s, expires in %ds", seller_id, expires_in)
        return new_access

    async def _mark_error(
        self,
        link_id: uuid.UUID,
        message: str,
        *,
        status: str = "connected",
    ) -> None:
        try:
            async with session_scope() as session:
                await mark_lazada_shop_error(session, link_id, message, status=status)
        except Exception:
            logger.exception("Cannot mark Lazada token error link=%s", link_id)


def _token_payload(payload: dict[str, Any]) -> dict[str, Any]:
    data = payload.get("data")
    if "access_token" not in payload and isinstance(data, dict):
        return data
    return payload


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


lazada_token_manager = LazadaTokenManager()


async def lazada_token_refresh_loop(interval_seconds: int | None = None) -> None:
    """Background loop that keeps Lazada seller tokens fresh."""
    interval = interval_seconds or settings.lazada_token_refresh_interval_sec or 1800
    logger.info("Lazada token refresh loop started (interval=%ds)", interval)
    while True:
        try:
            await lazada_token_manager.refresh_all_shops()
        except Exception:
            logger.exception("Lazada token refresh loop failed")
        await asyncio.sleep(interval)
