"""
app/admin/routes/facebook.py — OAuth nối Fanpage (wizard bước 5).

Luồng:
  1) GET  /facebook/oauth/url?bot_id   -> trả authorize_url của Facebook (state=JWT ký).
  2) (khách đăng nhập FB, cho quyền) FB redirect về:
     GET  /facebook/oauth/callback?code&state
        -> đổi code lấy user token -> long-lived -> lấy danh sách page (kèm page token)
        -> lưu ĐÃ MÃ HOÁ vào oauth_sessions (hết hạn 10') -> redirect về SPA kèm ?fb_session
  3) GET  /facebook/oauth/pages?session -> trả danh sách page (KHÔNG kèm token) để khách chọn.
  4) POST /facebook/oauth/link {session, fb_page_id}
        -> subscribe page vào webhook app -> lưu fanpage_links (token mã hoá) -> bot active.

Page token CHỈ nằm ở server (mã hoá), không lộ ra trình duyệt.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.deps import get_current_customer, get_db
from app.core.config import settings
from app.core.crypto import decrypt, encrypt
from app.core.models import Bot, Customer, FanpageLink, OAuthSession
from app.shared_schemas import (
    FbLinkIn,
    FbOAuthUrlOut,
    FbPageCandidate,
    FbPagesOut,
    FanpageOut,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/facebook/oauth", tags=["facebook-oauth"])

STATE_TYP = "fb_oauth"
STATE_TTL_MIN = 10
SESSION_TTL_MIN = 10


def _graph() -> str:
    return f"https://graph.facebook.com/{settings.fb_graph_api_version}"


def _redirect_uri() -> str:
    return f"{settings.admin_public_url.rstrip('/')}/facebook/oauth/callback"


def _spa_base() -> str:
    return settings.admin_public_url.rstrip("/")


def _make_state(customer_id: uuid.UUID, bot_id: uuid.UUID) -> str:
    payload = {
        "sub": str(customer_id),
        "bot": str(bot_id),
        "typ": STATE_TYP,
        "exp": datetime.now(timezone.utc) + timedelta(minutes=STATE_TTL_MIN),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def _read_state(state: str) -> tuple[uuid.UUID, uuid.UUID] | None:
    try:
        data = jwt.decode(state, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except jwt.PyJWTError:
        return None
    if data.get("typ") != STATE_TYP:
        return None
    try:
        return uuid.UUID(data["sub"]), uuid.UUID(data["bot"])
    except (KeyError, ValueError, TypeError):
        return None


# ===== Bước 1: tạo authorize_url =====

@router.get("/url", response_model=FbOAuthUrlOut)
async def oauth_url(
    bot_id: uuid.UUID,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    if not settings.fb_app_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Chưa cấu hình FB_APP_ID trong .env",
        )
    bot = await session.get(Bot, bot_id)
    if bot is None or bot.customer_id != customer.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bot không tồn tại")

    state = _make_state(customer.id, bot_id)
    query = urlencode(
        {
            "client_id": settings.fb_app_id,
            "redirect_uri": _redirect_uri(),
            "state": state,
            "scope": settings.fb_oauth_scopes,
            "response_type": "code",
        }
    )
    authorize_url = (
        f"https://www.facebook.com/{settings.fb_graph_api_version}/dialog/oauth?{query}"
    )
    return FbOAuthUrlOut(authorize_url=authorize_url)


# ===== Bước 2: callback từ Facebook (không kèm JWT, xác thực bằng state) =====

@router.get("/callback")
async def oauth_callback(
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    session: AsyncSession = Depends(get_db),
):
    base = _spa_base()

    if error or not code or not state:
        return RedirectResponse(f"{base}/?fb_error={error or 'missing_code'}")

    parsed = _read_state(state)
    if parsed is None:
        return RedirectResponse(f"{base}/?fb_error=invalid_state")
    customer_id, bot_id = parsed

    try:
        user_token = await _exchange_code(code)
        long_token = await _to_long_lived(user_token)
        pages = await _list_pages(long_token)
    except httpx.HTTPError:
        logger.exception("OAuth FB: gọi Graph thất bại")
        return RedirectResponse(f"{base}/?fb_error=graph_error")

    if not pages:
        return RedirectResponse(f"{base}/?fb_error=no_pages&bot_id={bot_id}")

    oauth_session = OAuthSession(
        customer_id=customer_id,
        bot_id=bot_id,
        pages_enc=encrypt(json.dumps(pages)),
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=SESSION_TTL_MIN),
    )
    session.add(oauth_session)
    await session.commit()
    await session.refresh(oauth_session)

    return RedirectResponse(
        f"{base}/?fb_session={oauth_session.id}&bot_id={bot_id}"
    )


# ===== Bước 3: liệt kê page cho khách chọn =====

@router.get("/pages", response_model=FbPagesOut)
async def oauth_pages(
    session_id: uuid.UUID = Query(..., alias="session"),
    customer: Customer = Depends(get_current_customer),
    db: AsyncSession = Depends(get_db),
):
    oauth_session = await _load_owned_session(db, session_id, customer)
    pages = json.loads(decrypt(oauth_session.pages_enc))

    linked_ids = set(
        (
            await db.execute(
                select(FanpageLink.fb_page_id).where(
                    FanpageLink.fb_page_id.in_([p["id"] for p in pages])
                )
            )
        ).scalars().all()
    )

    return FbPagesOut(
        session=oauth_session.id,
        bot_id=oauth_session.bot_id,
        pages=[
            FbPageCandidate(
                id=p["id"], name=p.get("name", ""), already_linked=p["id"] in linked_ids
            )
            for p in pages
        ],
    )


# ===== Bước 4: chọn page -> subscribe + lưu =====

@router.post("/link", response_model=FanpageOut, status_code=status.HTTP_201_CREATED)
async def oauth_link(
    body: FbLinkIn,
    customer: Customer = Depends(get_current_customer),
    db: AsyncSession = Depends(get_db),
):
    oauth_session = await _load_owned_session(db, body.session, customer)
    pages = json.loads(decrypt(oauth_session.pages_enc))
    page = next((p for p in pages if p["id"] == body.fb_page_id), None)
    if page is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Page không có trong phiên")

    bot = await db.get(Bot, oauth_session.bot_id)
    if bot is None or bot.customer_id != customer.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bot không tồn tại")

    # Giới hạn số Fanpage theo gói (tổng theo khách).
    plan = customer.plan
    if plan is not None and plan.max_fanpages is not None:
        fp_count = await db.scalar(
            select(func.count(FanpageLink.id))
            .join(Bot, FanpageLink.bot_id == Bot.id)
            .where(Bot.customer_id == customer.id)
        )
        if (fp_count or 0) >= plan.max_fanpages:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Gói '{plan.name}' chỉ cho tối đa {plan.max_fanpages} Fanpage. Vui lòng nâng gói.",
            )

    taken = (
        await db.execute(
            select(FanpageLink.id).where(FanpageLink.fb_page_id == body.fb_page_id)
        )
    ).scalar_one_or_none()
    if taken:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Fanpage này đã được nối với một bot khác",
        )

    page_token = page["access_token"]
    try:
        await _subscribe_page(body.fb_page_id, page_token)
    except httpx.HTTPError:
        logger.exception("OAuth FB: subscribe page %s thất bại", body.fb_page_id)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Không subscribe được webhook cho Fanpage. Kiểm tra quyền của app.",
        )

    fanpage = FanpageLink(
        bot_id=bot.id,
        fb_page_id=body.fb_page_id,
        fb_page_name=page.get("name"),
        page_access_token_enc=encrypt(page_token),
    )
    db.add(fanpage)
    bot.status = "active"
    await db.delete(oauth_session)
    await db.commit()
    await db.refresh(fanpage)
    return fanpage


# ===== Helpers =====

async def _load_owned_session(
    db: AsyncSession, session_id: uuid.UUID, customer: Customer
) -> OAuthSession:
    s = await db.get(OAuthSession, session_id)
    if s is None or s.customer_id != customer.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Phiên OAuth không tồn tại")
    if s.expires_at < datetime.now(timezone.utc):
        await db.delete(s)
        await db.commit()
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="Phiên OAuth đã hết hạn, thử lại")
    return s


async def _exchange_code(code: str) -> str:
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.get(
            f"{_graph()}/oauth/access_token",
            params={
                "client_id": settings.fb_app_id,
                "client_secret": settings.fb_app_secret,
                "redirect_uri": _redirect_uri(),
                "code": code,
            },
        )
    if r.status_code >= 400:
        # Lỗi hay gặp: app_secret không khớp app_id, hoặc redirect_uri lệch.
        logger.error(
            "FB exchange_code lỗi %s (app_id=%s redirect_uri=%s): %s",
            r.status_code, settings.fb_app_id, _redirect_uri(), r.text[:500],
        )
    r.raise_for_status()
    return r.json()["access_token"]


async def _to_long_lived(short_token: str) -> str:
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.get(
            f"{_graph()}/oauth/access_token",
            params={
                "grant_type": "fb_exchange_token",
                "client_id": settings.fb_app_id,
                "client_secret": settings.fb_app_secret,
                "fb_exchange_token": short_token,
            },
        )
    if r.status_code >= 400:
        # Không đổi được long-lived thì vẫn dùng token ngắn để lấy page (page token vẫn ok).
        logger.warning("Không đổi được long-lived token: %s", r.text[:300])
        return short_token
    return r.json().get("access_token", short_token)


async def _list_pages(user_token: str) -> list[dict]:
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.get(
            f"{_graph()}/me/accounts",
            params={"access_token": user_token, "fields": "id,name,access_token", "limit": 100},
        )
    if r.status_code >= 400:
        logger.error("FB me/accounts lỗi %s: %s", r.status_code, r.text[:500])
    r.raise_for_status()
    data = r.json().get("data", [])
    return [
        {"id": p["id"], "name": p.get("name", ""), "access_token": p["access_token"]}
        for p in data
        if p.get("access_token")
    ]


async def _subscribe_page(page_id: str, page_token: str) -> None:
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.post(
            f"{_graph()}/{page_id}/subscribed_apps",
            params={
                "subscribed_fields": "messages,messaging_postbacks",
                "access_token": page_token,
            },
        )
    r.raise_for_status()
