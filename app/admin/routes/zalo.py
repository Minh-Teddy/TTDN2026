"""
app/admin/routes/zalo.py — OAuth nối Zalo Official Account (multi-tenant).

Luồng (PKCE — Zalo OA bắt buộc):
  1) GET /zalo/oauth/url?bot_id
        -> sinh code_verifier (lưu mã hoá trong oauth_sessions) + code_challenge
        -> trả authorize_url (permission) kèm state=JWT ký.
  2) (chủ shop đăng nhập Zalo, cấp quyền OA) Zalo redirect về:
     GET /zalo/oauth/callback?code&oa_id&state
        -> đổi code lấy access_token + refresh_token (gửi kèm code_verifier)
        -> getoa lấy oa_id + tên -> lưu zalo_oa_links (token MÃ HOÁ) -> bot active
        -> redirect về SPA kèm ?zalo_linked.
  3) GET    /zalo/oas?bot_id     -> liệt kê OA đã nối của bot (cho UI sau).
  4) DELETE /zalo/oas/{link_id}  -> gỡ nối 1 OA.

Token Zalo CHỈ nằm ở server (mã hoá Fernet), không lộ ra trình duyệt.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.deps import get_current_customer, get_db
from app.core.config import settings
from app.core.crypto import decrypt, encrypt
from app.core.models import Bot, Customer, OAuthSession, ZaloOALink
from app.shared_schemas import ZaloOAOut, ZaloOAuthUrlOut

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/zalo/oauth", tags=["zalo-oauth"])

STATE_TYP = "zalo_oauth"
STATE_TTL_MIN = 10
SESSION_TTL_MIN = 10

PERMISSION_URL = "https://oauth.zaloapp.com/v4/oa/permission"
TOKEN_URL = "https://oauth.zaloapp.com/v4/oa/access_token"
GETOA_URL = "https://openapi.zalo.me/v2.0/oa/getoa"


def _redirect_uri() -> str:
    return f"{settings.admin_public_url.rstrip('/')}/zalo/oauth/callback"


def _spa_base() -> str:
    return settings.admin_public_url.rstrip("/")


def _make_state(customer_id: uuid.UUID, bot_id: uuid.UUID, sid: uuid.UUID) -> str:
    payload = {
        "sub": str(customer_id),
        "bot": str(bot_id),
        "sid": str(sid),
        "typ": STATE_TYP,
        "exp": datetime.now(timezone.utc) + timedelta(minutes=STATE_TTL_MIN),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def _read_state(state: str) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID] | None:
    try:
        data = jwt.decode(state, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except jwt.PyJWTError:
        return None
    if data.get("typ") != STATE_TYP:
        return None
    try:
        return uuid.UUID(data["sub"]), uuid.UUID(data["bot"]), uuid.UUID(data["sid"])
    except (KeyError, ValueError, TypeError):
        return None


def _pkce_pair() -> tuple[str, str]:
    """(code_verifier, code_challenge) theo chuẩn S256 (base64url, không padding)."""
    code_verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    code_challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return code_verifier, code_challenge


# ===== Bước 1: tạo authorize_url =====

@router.get("/url", response_model=ZaloOAuthUrlOut)
async def oauth_url(
    bot_id: uuid.UUID,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    if not settings.zalo_oa_app_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Chưa cấu hình ZALO_OA_APP_ID trong .env",
        )
    bot = await session.get(Bot, bot_id)
    if bot is None or bot.customer_id != customer.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bot không tồn tại")

    code_verifier, code_challenge = _pkce_pair()
    # Tái dùng oauth_sessions: pages_enc giữ code_verifier (mã hoá) thay cho page list.
    oauth_session = OAuthSession(
        customer_id=customer.id,
        bot_id=bot_id,
        pages_enc=encrypt(code_verifier),
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=SESSION_TTL_MIN),
    )
    session.add(oauth_session)
    await session.commit()
    await session.refresh(oauth_session)

    query = urlencode(
        {
            "app_id": settings.zalo_oa_app_id,
            "redirect_uri": _redirect_uri(),
            "code_challenge": code_challenge,
            "state": _make_state(customer.id, bot_id, oauth_session.id),
        }
    )
    return ZaloOAuthUrlOut(authorize_url=f"{PERMISSION_URL}?{query}")


# ===== Bước 2: callback từ Zalo (không kèm JWT auth, xác thực bằng state) =====

@router.get("/callback")
async def oauth_callback(
    code: str | None = Query(default=None),
    oa_id: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    session: AsyncSession = Depends(get_db),
):
    base = _spa_base()

    if error or not code or not state:
        return RedirectResponse(f"{base}/?zalo_error={error or 'missing_code'}")

    parsed = _read_state(state)
    if parsed is None:
        return RedirectResponse(f"{base}/?zalo_error=invalid_state")
    customer_id, bot_id, sid = parsed

    oauth_session = await session.get(OAuthSession, sid)
    if oauth_session is None or oauth_session.customer_id != customer_id:
        return RedirectResponse(f"{base}/?zalo_error=session_not_found")
    if oauth_session.expires_at < datetime.now(timezone.utc):
        await session.delete(oauth_session)
        await session.commit()
        return RedirectResponse(f"{base}/?zalo_error=session_expired")
    code_verifier = decrypt(oauth_session.pages_enc)

    try:
        token_data = await _exchange_code(code, code_verifier)
        oa_info = await _get_oa_info(token_data["access_token"])
    except (httpx.HTTPError, KeyError):
        logger.exception("OAuth Zalo: đổi code / getoa thất bại")
        return RedirectResponse(f"{base}/?zalo_error=token_error&bot_id={bot_id}")

    resolved_oa_id = str(oa_info.get("oa_id") or oa_id or "")
    oa_name = oa_info.get("name")
    if not resolved_oa_id:
        return RedirectResponse(f"{base}/?zalo_error=no_oa_id&bot_id={bot_id}")

    bot = await session.get(Bot, bot_id)
    if bot is None or bot.customer_id != customer_id:
        return RedirectResponse(f"{base}/?zalo_error=bot_not_found")

    # OA đã nối bot khác?
    existing = (
        await session.execute(
            select(ZaloOALink).where(ZaloOALink.oa_id == resolved_oa_id)
        )
    ).scalar_one_or_none()
    if existing is not None and existing.bot_id != bot_id:
        return RedirectResponse(f"{base}/?zalo_error=oa_taken&bot_id={bot_id}")

    expires_in = int(token_data.get("expires_in", 90000))
    token_expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)
    access_enc = encrypt(token_data["access_token"])
    refresh_enc = encrypt(token_data.get("refresh_token", ""))

    if existing is not None:  # nối lại cùng bot -> cập nhật token
        existing.oa_name = oa_name
        existing.access_token_enc = access_enc
        existing.refresh_token_enc = refresh_enc
        existing.token_expires_at = token_expires_at
    else:
        session.add(
            ZaloOALink(
                bot_id=bot_id,
                oa_id=resolved_oa_id,
                oa_name=oa_name,
                access_token_enc=access_enc,
                refresh_token_enc=refresh_enc,
                token_expires_at=token_expires_at,
            )
        )
    bot.status = "active"
    await session.delete(oauth_session)
    await session.commit()

    return RedirectResponse(f"{base}/?zalo_linked={resolved_oa_id}&bot_id={bot_id}")


# ===== Bước 3-4: liệt kê / gỡ nối OA =====

@router.get("/oas", response_model=list[ZaloOAOut])
async def list_oas(
    bot_id: uuid.UUID,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    bot = await session.get(Bot, bot_id)
    if bot is None or bot.customer_id != customer.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bot không tồn tại")
    rows = (
        await session.execute(select(ZaloOALink).where(ZaloOALink.bot_id == bot_id))
    ).scalars().all()
    return list(rows)


@router.delete("/oas/{link_id}", status_code=status.HTTP_204_NO_CONTENT)
async def unlink_oa(
    link_id: uuid.UUID,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    link = await session.get(ZaloOALink, link_id)
    if link is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="OA không tồn tại")
    bot = await session.get(Bot, link.bot_id)
    if bot is None or bot.customer_id != customer.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="OA không tồn tại")
    await session.delete(link)
    await session.commit()


# ===== Helpers gọi API Zalo =====

async def _exchange_code(code: str, code_verifier: str) -> dict:
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.post(
            TOKEN_URL,
            headers={
                "secret_key": settings.zalo_oa_app_secret,
                "Content-Type": "application/x-www-form-urlencoded",
            },
            data={
                "code": code,
                "app_id": settings.zalo_oa_app_id,
                "grant_type": "authorization_code",
                "code_verifier": code_verifier,
            },
        )
    if r.status_code >= 400:
        logger.error("Zalo exchange_code lỗi %s: %s", r.status_code, r.text[:500])
    r.raise_for_status()
    data = r.json()
    if "access_token" not in data:
        logger.error("Zalo exchange_code không có access_token: %s", data)
        raise KeyError("access_token")
    return data


async def _get_oa_info(access_token: str) -> dict:
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.get(GETOA_URL, headers={"access_token": access_token})
    if r.status_code >= 400:
        logger.error("Zalo getoa lỗi %s: %s", r.status_code, r.text[:500])
    r.raise_for_status()
    return r.json().get("data", {}) or {}
