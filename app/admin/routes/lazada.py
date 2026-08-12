"""OAuth Lazada seller authorization for multi-tenant IM chatbot links."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import jwt
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.deps import get_current_customer, get_db
from app.clients.lazada import LazadaAPIError, lazada_client
from app.core.config import settings
from app.core.crypto import encrypt
from app.core.models import Bot, Customer, LazadaShopLink
from app.shared_schemas import LazadaOAuthUrlOut, LazadaShopOut

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/lazada/oauth", tags=["lazada-oauth"])

STATE_TYP = "lazada_oauth"
STATE_TTL_MIN = 10


def _redirect_uri() -> str:
    return f"{settings.admin_public_url.rstrip('/')}/lazada/oauth/callback"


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


@router.get("/url", response_model=LazadaOAuthUrlOut)
async def oauth_url(
    bot_id: uuid.UUID,
    country: str | None = Query(default=None, max_length=32),
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    if not settings.lazada_app_key or not settings.lazada_app_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Chua cau hinh LAZADA_APP_KEY/LAZADA_APP_SECRET trong .env",
        )

    bot = await session.get(Bot, bot_id)
    if bot is None or bot.customer_id != customer.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bot khong ton tai")

    query = {
        "response_type": "code",
        "force_auth": "true",
        "redirect_uri": _redirect_uri(),
        "client_id": settings.lazada_app_key,
        "state": _make_state(customer.id, bot_id),
    }
    if country:
        query["country"] = country.lower()

    return LazadaOAuthUrlOut(
        authorize_url=f"{settings.lazada_oauth_authorize_url}?{urlencode(query)}"
    )


@router.get("/callback")
async def oauth_callback(
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    session: AsyncSession = Depends(get_db),
):
    base = _spa_base()

    if error or not code or not state:
        return RedirectResponse(
            _redirect_with(base, "lazada_error", error or "missing_code")
        )

    parsed = _read_state(state)
    if parsed is None:
        return RedirectResponse(_redirect_with(base, "lazada_error", "invalid_state"))
    customer_id, bot_id = parsed

    bot = await session.get(Bot, bot_id)
    if bot is None or bot.customer_id != customer_id:
        return RedirectResponse(_redirect_with(base, "lazada_error", "bot_not_found"))

    try:
        token_data = _token_payload(await lazada_client.exchange_code(code))
    except LazadaAPIError:
        logger.exception("OAuth Lazada: exchange code failed")
        return RedirectResponse(
            _redirect_with(base, "lazada_error", "token_error", bot_id=bot_id)
        )

    access_token = token_data.get("access_token")
    if not access_token:
        logger.error("OAuth Lazada: token response has no access_token: %s", token_data)
        return RedirectResponse(
            _redirect_with(base, "lazada_error", "no_access_token", bot_id=bot_id)
        )

    seller_infos = _seller_infos(token_data)
    if not seller_infos:
        logger.error("OAuth Lazada: cannot resolve seller_id from token: %s", token_data)
        return RedirectResponse(
            _redirect_with(base, "lazada_error", "no_seller_id", bot_id=bot_id)
        )

    seller_ids = [info["seller_id"] for info in seller_infos]
    existing_links = {
        row.seller_id: row
        for row in (
            await session.execute(
                select(LazadaShopLink).where(LazadaShopLink.seller_id.in_(seller_ids))
            )
        ).scalars()
    }

    for seller_id, link in existing_links.items():
        if link.bot_id != bot_id:
            return RedirectResponse(
                _redirect_with(
                    base,
                    "lazada_error",
                    "seller_taken",
                    bot_id=bot_id,
                    seller_id=seller_id,
                )
            )

    now = datetime.now(timezone.utc)
    expires_in = int(token_data.get("expires_in") or 86400)
    refresh_expires_in = int(token_data.get("refresh_expires_in") or 0)
    token_expires_at = now + timedelta(seconds=expires_in)
    refresh_token_expires_at = (
        now + timedelta(seconds=refresh_expires_in)
        if refresh_expires_in > 0
        else None
    )
    access_enc = encrypt(str(access_token))
    refresh_enc = encrypt(str(token_data.get("refresh_token") or ""))

    for info in seller_infos:
        seller_id = info["seller_id"]
        link = existing_links.get(seller_id)
        if link is None:
            session.add(
                LazadaShopLink(
                    bot_id=bot_id,
                    seller_id=seller_id,
                    seller_name=info.get("seller_name"),
                    site_id=info.get("site_id"),
                    access_token_enc=access_enc,
                    refresh_token_enc=refresh_enc,
                    token_expires_at=token_expires_at,
                    refresh_token_expires_at=refresh_token_expires_at,
                    status="connected",
                    last_error=None,
                )
            )
        else:
            link.seller_name = info.get("seller_name") or link.seller_name
            link.site_id = info.get("site_id") or link.site_id
            link.access_token_enc = access_enc
            link.refresh_token_enc = refresh_enc
            link.token_expires_at = token_expires_at
            link.refresh_token_expires_at = refresh_token_expires_at
            link.status = "connected"
            link.last_error = None

    bot.status = "active"
    await session.commit()

    return RedirectResponse(
        _redirect_with(
            base,
            "lazada_linked",
            ",".join(seller_ids),
            bot_id=bot_id,
        )
    )


@router.get("/shops", response_model=list[LazadaShopOut])
async def list_shops(
    bot_id: uuid.UUID,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    bot = await session.get(Bot, bot_id)
    if bot is None or bot.customer_id != customer.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bot khong ton tai")

    rows = (
        await session.execute(
            select(LazadaShopLink).where(LazadaShopLink.bot_id == bot_id)
        )
    ).scalars().all()
    return list(rows)


@router.delete("/shops/{link_id}", status_code=status.HTTP_204_NO_CONTENT)
async def unlink_shop(
    link_id: uuid.UUID,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    link = await session.get(LazadaShopLink, link_id)
    if link is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Shop khong ton tai")
    bot = await session.get(Bot, link.bot_id)
    if bot is None or bot.customer_id != customer.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Shop khong ton tai")

    await session.delete(link)
    await session.commit()


def _seller_infos(token_data: dict[str, object]) -> list[dict[str, str | None]]:
    country = str(token_data.get("country") or "").lower()
    seller_name = str(token_data.get("account") or "") or None
    raw_infos = token_data.get("country_user_info") or []
    if isinstance(raw_infos, str):
        try:
            raw_infos = json.loads(raw_infos)
        except json.JSONDecodeError:
            raw_infos = []
    if not isinstance(raw_infos, list):
        raw_infos = []

    infos: list[dict[str, str | None]] = []
    for raw in raw_infos:
        if not isinstance(raw, dict):
            continue
        seller_id = str(raw.get("seller_id") or "").strip()
        if not seller_id:
            continue
        site_id = str(raw.get("country") or country or "").lower() or None
        infos.append(
            {
                "seller_id": seller_id,
                "seller_name": seller_name,
                "site_id": site_id,
            }
        )

    if country and country != "cb":
        matched = [info for info in infos if info.get("site_id") == country]
        if matched:
            infos = matched

    if not infos:
        seller_id = str(token_data.get("seller_id") or "").strip()
        if seller_id:
            infos = [
                {
                    "seller_id": seller_id,
                    "seller_name": seller_name,
                    "site_id": country or None,
                }
            ]

    deduped: list[dict[str, str | None]] = []
    seen: set[str] = set()
    for info in infos:
        seller_id = str(info["seller_id"])
        if seller_id in seen:
            continue
        seen.add(seller_id)
        deduped.append(info)
    return deduped


def _token_payload(payload: dict[str, object]) -> dict[str, object]:
    data = payload.get("data")
    if "access_token" not in payload and isinstance(data, dict):
        return data
    return payload


def _redirect_with(
    base: str,
    key: str,
    value: str,
    **params: object,
) -> str:
    query = {key: value}
    query.update({k: str(v) for k, v in params.items() if v is not None})
    return f"{base}/?{urlencode(query)}"
