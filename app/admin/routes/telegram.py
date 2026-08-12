"""API quản lý kết nối Telegram theo từng chatbot SaaS."""

from __future__ import annotations

import hashlib
import logging
import secrets
import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.deps import get_current_customer, get_db
from app.clients.telegram import TelegramAPIError, TelegramClient
from app.core.config import settings
from app.core.crypto import decrypt, encrypt
from app.core.models import Bot, Customer, TelegramBotLink
from app.shared_schemas import TelegramConnectIn, TelegramLinkOut

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/bots/{bot_id}/telegram",
    tags=["telegram"],
)


def _webhook_url(link_id: uuid.UUID) -> str:
    base = settings.webhook_public_url.strip().rstrip("/")

    if not base:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Chưa cấu hình WEBHOOK_PUBLIC_URL",
        )

    if not base.startswith("https://"):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WEBHOOK_PUBLIC_URL phải sử dụng HTTPS",
        )

    return f"{base}/webhook/telegram/{link_id}"


def _hash_secret(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


async def _get_owned_bot(
    session: AsyncSession,
    customer: Customer,
    bot_id: uuid.UUID,
) -> Bot:
    bot = await session.get(Bot, bot_id)

    if bot is None or bot.customer_id != customer.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Chatbot không tồn tại",
        )

    return bot


async def _get_link(
    session: AsyncSession,
    bot_id: uuid.UUID,
) -> TelegramBotLink | None:
    result = await session.execute(
        select(TelegramBotLink).where(
            TelegramBotLink.bot_id == bot_id
        )
    )
    return result.scalar_one_or_none()


async def _require_link(
    session: AsyncSession,
    bot_id: uuid.UUID,
) -> TelegramBotLink:
    link = await _get_link(session, bot_id)

    if link is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Chatbot chưa kết nối Telegram",
        )

    return link


@router.post(
    "/connect",
    response_model=TelegramLinkOut,
    status_code=status.HTTP_201_CREATED,
)
async def connect_telegram(
    bot_id: uuid.UUID,
    body: TelegramConnectIn,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    """Kiểm tra token, lưu kết nối và đăng ký webhook."""

    bot = await _get_owned_bot(session, customer, bot_id)

    existing = await _get_link(session, bot.id)
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Chatbot đã kết nối Telegram",
        )

    client = TelegramClient(body.token)

    try:
        response = await client.get_me()
    except TelegramAPIError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Telegram bot token không hợp lệ: {exc}",
        ) from exc

    telegram_bot = response.get("result") or {}

    if not telegram_bot.get("is_bot"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Token không thuộc một Telegram bot",
        )

    telegram_bot_id = telegram_bot.get("id")
    if telegram_bot_id is None:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Telegram không trả về bot ID",
        )

    taken = await session.scalar(
        select(TelegramBotLink.id).where(
            TelegramBotLink.telegram_bot_id == int(telegram_bot_id)
        )
    )

    if taken is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Telegram bot này đã được kết nối với chatbot khác",
        )

    link_id = uuid.uuid4()
    webhook_secret = secrets.token_urlsafe(32)
    webhook_url = _webhook_url(link_id)

    link = TelegramBotLink(
        id=link_id,
        bot_id=bot.id,
        telegram_bot_id=int(telegram_bot_id),
        bot_username=telegram_bot.get("username"),
        bot_name=telegram_bot.get("first_name"),
        bot_token_enc=encrypt(body.token.strip()),
        webhook_secret_hash=_hash_secret(webhook_secret),
        status="pending",
    )

    session.add(link)

    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Chatbot hoặc Telegram bot đã được kết nối",
        ) from exc

    try:
        await client.set_webhook(
            webhook_url,
            webhook_secret,
            drop_pending_updates=False,
        )
    except TelegramAPIError as exc:
        link.status = "error"
        link.last_error = str(exc)[:1000]
        await session.commit()

        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Không đăng ký được Telegram webhook: {exc}",
        ) from exc

    link.status = "connected"
    link.last_error = None
    bot.status = "active"

    await session.commit()
    await session.refresh(link)

    return link


@router.get("", response_model=TelegramLinkOut | None)
async def get_telegram_connection(
    bot_id: uuid.UUID,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    """Lấy trạng thái kết nối Telegram."""

    bot = await _get_owned_bot(session, customer, bot_id)
    return await _get_link(session, bot.id)


@router.post("/reconnect", response_model=TelegramLinkOut)
async def reconnect_telegram(
    bot_id: uuid.UUID,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    """Đăng ký lại webhook bằng token đã lưu."""

    bot = await _get_owned_bot(session, customer, bot_id)
    link = await _require_link(session, bot.id)

    token = decrypt(link.bot_token_enc)
    client = TelegramClient(token)
    webhook_secret = secrets.token_urlsafe(32)
    webhook_url = _webhook_url(link.id)

    try:
        await client.get_me()
        await client.set_webhook(
            webhook_url,
            webhook_secret,
            drop_pending_updates=False,
        )
    except TelegramAPIError as exc:
        link.status = "error"
        link.last_error = str(exc)[:1000]
        await session.commit()

        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Không đăng ký lại được Telegram webhook: {exc}",
        ) from exc

    link.webhook_secret_hash = _hash_secret(webhook_secret)
    link.status = "connected"
    link.last_error = None
    bot.status = "active"

    await session.commit()
    await session.refresh(link)

    return link


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def disconnect_telegram(
    bot_id: uuid.UUID,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    """Xóa webhook và ngắt liên kết Telegram."""

    bot = await _get_owned_bot(session, customer, bot_id)
    link = await _require_link(session, bot.id)

    try:
        token = decrypt(link.bot_token_enc)
        client = TelegramClient(token)
        await client.delete_webhook(drop_pending_updates=False)
    except Exception:
        # Vẫn cho phép xóa liên kết cục bộ nếu token đã bị thu hồi.
        logger.warning(
            "Không xóa được Telegram webhook link=%s",
            link.id,
            exc_info=True,
        )

    await session.delete(link)
    await session.commit()

    return Response(status_code=status.HTTP_204_NO_CONTENT)
