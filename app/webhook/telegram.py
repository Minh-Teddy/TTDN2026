# """Webhook Telegram legacy, sử dụng pipeline AI native."""

# import logging

# from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request
# from sqlalchemy.ext.asyncio import AsyncSession

# from app.clients.telegram import telegram_client
# from app.core.config import settings
# from app.core.database import get_session, session_scope
# from app.core.repository import (
#     delete_conversation_mapping,
#     get_conversation_id,
#     is_message_processed,
#     mark_message_processed,
#     save_conversation_id,
# )

# logger = logging.getLogger(__name__)
# router = APIRouter(prefix="/webhook/telegram", tags=["telegram"])

# PLATFORM = "telegram"
# ERROR_MSG = "⚠️ Có lỗi xảy ra, thử lại sau giúp mình."
# WELCOME_MSG = "Xin chào! Mình là bot AI. Gõ /reset để bắt đầu cuộc trò chuyện mới."


# @router.post("")
# async def telegram_webhook(
#     request: Request,
#     background_tasks: BackgroundTasks,
#     x_telegram_bot_api_secret_token: str | None = Header(default=None),
#     session: AsyncSession = Depends(get_session),
# ):
#     # 1. Verify secret token set lúc setWebhook
#     if (
#         settings.telegram_webhook_secret
#         and x_telegram_bot_api_secret_token != settings.telegram_webhook_secret
#     ):
#         logger.warning("Telegram secret token mismatch")
#         raise HTTPException(status_code=401, detail="Invalid secret token")

#     update = await request.json()

#     # 2. Extract message
#     message = update.get("message") or update.get("edited_message")
#     if not message:
#         return {"ok": True, "skipped": "no-message"}

#     chat_id = message.get("chat", {}).get("id")
#     user_id = message.get("from", {}).get("id")
#     text = (message.get("text") or "").strip()
#     message_id = str(message.get("message_id", ""))

#     if not chat_id or not user_id:
#         return {"ok": True, "skipped": "no-chat-or-user"}

#     # 3. Idempotency
#     idem_key = f"{chat_id}:{message_id}"
#     if message_id and await is_message_processed(session, PLATFORM, idem_key):
#         return {"ok": True, "skipped": "duplicate"}

#     # 4. Handle commands
#     if text == "/start":
#         await telegram_client.send_message(chat_id, WELCOME_MSG)
#         if message_id:
#             await mark_message_processed(session, PLATFORM, idem_key)
#         return {"ok": True}

#     if text in ("/reset", "/clear"):
#         await delete_conversation_mapping(session, PLATFORM, str(user_id))
#         await telegram_client.send_message(chat_id, "Đã reset cuộc hội thoại.")
#         if message_id:
#             await mark_message_processed(session, PLATFORM, idem_key)
#         return {"ok": True}

#     if not text:
#         return {"ok": True, "skipped": "no-text"}

#     # 5. ACK ngay, process bằng background task
#     if message_id:
#         await mark_message_processed(session, PLATFORM, idem_key)

#     background_tasks.add_task(
#         _process_message,
#         chat_id=chat_id,
#         user_id=str(user_id),
#         text=text,
#     )
#     return {"ok": True}


# async def _process_message(chat_id: int, user_id: str, text: str) -> None:
#     try:
#         await telegram_client.send_typing(chat_id)
#     except Exception:
#         logger.warning("Telegram send_typing failed", exc_info=True)

#     try:
#         async with session_scope() as session:
#             conv_id = await get_conversation_id(session, PLATFORM, user_id)

#             user_message=text,
#             user_id=f"tg-{user_id}",
#             conversation_id=conv_id,
#         )

#         answer = result.answer or "(empty)"
#         new_conv_id = result.conversation_id

#         if new_conv_id and new_conv_id != conv_id:
#             async with session_scope() as session:
#                 await save_conversation_id(session, PLATFORM, user_id, new_conv_id)

#         await telegram_client.send_message(chat_id, answer)
#     except Exception:
#         logger.exception("Error processing Telegram message for user=%s", user_id)
#         try:
#             await telegram_client.send_message(chat_id, ERROR_MSG)
#         except Exception:
#             logger.exception("Cannot send error message to Telegram")

"""Webhook Telegram multi-tenant."""

from __future__ import annotations

import hashlib
import hmac
import logging
import uuid

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    Header,
    HTTPException,
    Request,
    status,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.admin.deps import get_db
from app.clients.telegram import TelegramClient
from app.core.config import settings
from app.core.crypto import decrypt
from app.core.database import session_scope
from app.core.native_rag import NativeChatResult as ChatResult
from app.core.native_llm import native_llm_client
from app.core.native_rag import answer as native_answer
from app.core.models import (
    Bot,
    Customer,
    ProcessedMessage,
    TelegramBotLink,
)
from app.core.repository import (
    delete_conversation_mapping,
    get_conversation_id,
    record_usage,
    save_conversation_id,
)
from app.integrations.tools import (
    CrmFacts,
    gather_crm_facts,
    numbers_ok,
    render_facts_for_llm,
    render_fallback,
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/webhook/telegram",
    tags=["telegram-webhook"],
)

PLATFORM = "telegram"

WELCOME_MESSAGE = (
    "Xin chào!"
)

ERROR_MESSAGE = "Có lỗi xảy ra. Bạn vui lòng thử lại sau."


async def _send_crm_images(
    client: TelegramClient,
    chat_id: int,
    facts: CrmFacts | None,
) -> None:
    """Gửi tối đa ba ảnh thật do CRM trả về, độc lập lỗi từng ảnh.

    Dữ liệu ảnh chỉ đến từ ``CrmFacts.image_list`` của connector CRM. Không đọc
    URL từ câu trả lời Dify, vì vậy LLM không thể tự tạo hoặc chèn ảnh.
    """
    if facts is None or not facts.want_image or facts.needs_clarification:
        return

    for image_url in facts.image_list[:3]:
        try:
            await client.send_photo(chat_id, image_url)
        except Exception:
            logger.exception(
                "Gửi ảnh CRM Telegram thất bại chat=%s url=%s",
                chat_id,
                image_url,
            )


def _hash_secret(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def _conversation_key(
    link_id: uuid.UUID,
    chat_id: int,
    user_id: int,
) -> str:
    """Tạo khóa conversation không trùng giữa các Telegram bot."""
    return f"{link_id}:{chat_id}:{user_id}"


def _update_key(
    link_id: uuid.UUID,
    update_id: int,
) -> str:
    """Tạo khóa chống trùng theo Telegram bot và update."""
    return f"{link_id}:{update_id}"


async def _claim_update(
    session: AsyncSession,
    *,
    link: TelegramBotLink,
    update_id: int,
    chat_id: int,
) -> bool:
    """Claim update bằng unique key; False nếu webhook bị gửi lại."""

    processed = ProcessedMessage(
        platform=PLATFORM,
        message_id=_update_key(link.id, update_id),
        bot_id=link.bot_id,
        channel_id=str(link.id),
        platform_chat_id=str(chat_id),
    )
    session.add(processed)

    try:
        await session.commit()
        return True
    except IntegrityError:
        await session.rollback()
        return False


@router.post("/{telegram_link_id}")
async def telegram_webhook(
    telegram_link_id: uuid.UUID,
    request: Request,
    background_tasks: BackgroundTasks,
    x_telegram_bot_api_secret_token: str | None = Header(
        default=None,
        alias="X-Telegram-Bot-Api-Secret-Token",
    ),
    session: AsyncSession = Depends(get_db),
):
    """Nhận Telegram update, xác thực và chuyển sang xử lý nền."""

    link = await session.get(TelegramBotLink, telegram_link_id)

    if link is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Telegram connection không tồn tại",
        )

    if link.status != "connected":
        return {
            "ok": True,
            "skipped": "connection-not-active",
        }

    if not x_telegram_bot_api_secret_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Thiếu Telegram webhook secret",
        )

    received_hash = _hash_secret(
        x_telegram_bot_api_secret_token
    )

    if not hmac.compare_digest(
        received_hash,
        link.webhook_secret_hash,
    ):
        logger.warning(
            "Telegram webhook secret không hợp lệ link=%s",
            link.id,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Telegram webhook secret không hợp lệ",
        )

    try:
        update = await request.json()
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Telegram update không hợp lệ",
        ) from exc

    update_id = update.get("update_id")
    message = update.get("message")

    if update_id is None:
        return {
            "ok": True,
            "skipped": "missing-update-id",
        }

    if not message:
        return {
            "ok": True,
            "skipped": "unsupported-update",
        }

    chat_id = (message.get("chat") or {}).get("id")
    user_id = (message.get("from") or {}).get("id")
    text = (message.get("text") or "").strip()

    if chat_id is None or user_id is None:
        return {
            "ok": True,
            "skipped": "missing-chat-or-user",
        }

    claimed = await _claim_update(
        session,
        link=link,
        update_id=int(update_id),
        chat_id=int(chat_id),
    )

    if not claimed:
        return {
            "ok": True,
            "skipped": "duplicate",
        }

    if not text:
        return {
            "ok": True,
            "skipped": "empty-text",
        }

    background_tasks.add_task(
        _process_message,
        telegram_link_id=link.id,
        chat_id=int(chat_id),
        user_id=int(user_id),
        text=text,
    )

    # Trả ACK ngay để Telegram không gửi lại webhook.
    return {"ok": True}


async def _process_message(
    *,
    telegram_link_id: uuid.UUID,
    chat_id: int,
    user_id: int,
    text: str,
) -> None:
    """Gọi Dify và gửi câu trả lời về đúng Telegram bot."""

    telegram_client: TelegramClient | None = None

    try:
        async with session_scope() as session:
            link = await session.get(
                TelegramBotLink,
                telegram_link_id,
            )

            if link is None or link.status != "connected":
                return

            bot = await session.get(
                Bot,
                link.bot_id,
                options=[
                    joinedload(Bot.customer).joinedload(Customer.plan)
                ],
            )

            if bot is None or bot.status != "active":
                return

            telegram_token = decrypt(link.bot_token_enc)
            telegram_client = TelegramClient(telegram_token)

            conversation_key = _conversation_key(
                link.id,
                chat_id,
                user_id,
            )

            if text == "/start":
                await telegram_client.send_message(
                    chat_id,
                    WELCOME_MESSAGE,
                )
                return

            if text in {"/reset", "/clear"}:
                await delete_conversation_mapping(
                    session,
                    PLATFORM,
                    conversation_key,
                )
                await telegram_client.send_message(
                    chat_id,
                    "Đã tạo cuộc trò chuyện mới.",
                )
                return

            conversation_id = await get_conversation_id(
                session,
                PLATFORM,
                conversation_key,
            )

            if bot.dify_app_api_key_enc:
                dify_api_key = decrypt(
                    bot.dify_app_api_key_enc
                )
                dify_inputs = None
            else:
                dify_api_key = None
                dify_inputs = bot.dify_inputs

        await telegram_client.send_typing(chat_id)

        # Ảnh chỉ được resolve từ connector CRM ở backend. Dify chỉ
        # nhận facts để soạn câu chữ;
        crm_facts = await gather_crm_facts(bot, text)
        result: ChatResult | None = None

        if crm_facts is not None and not settings.crm_llm_enrich:
            # Chế độ template: trả facts CRM trực tiếp, không gọi Dify.
            answer = render_fallback(crm_facts) or ERROR_MESSAGE
        else:
            query = text
            if crm_facts is not None:
                query = f"{render_facts_for_llm(crm_facts)}\n\n{text}"

            try:
                if True:
                    async with session_scope() as session:
                        native = await native_answer(session, bot, query)
                    result = ChatResult(
                        answer=native["answer"],
                        conversation_id=(
                            conversation_id or native["conversation_id"]
                        ),
                        message_id=str(uuid.uuid4()),
                        prompt_tokens=native["prompt_tokens"],
                        completion_tokens=native["completion_tokens"],
                        total_tokens=native["total_tokens"],
                        usage_received=True,
                    )
                else:
                    result = await native_llm_client.chat(
                        user_message=query,
                        user_id=(
                            f"telegram:{telegram_link_id}:{user_id}"
                        ),
                        inputs=dify_inputs,
                        conversation_id=conversation_id,
                        api_key=dify_api_key,
                    )
            except Exception:
                if crm_facts is None:
                    raise
                # CRM đã có dữ liệu thật: Dify lỗi vẫn trả template và ảnh CRM.
                logger.exception(
                    "Dify lỗi, dùng template CRM cho Telegram link=%s user=%s",
                    telegram_link_id,
                    user_id,
                )
                answer = render_fallback(crm_facts) or ERROR_MESSAGE
            else:
                answer = result.answer.strip()
                if crm_facts is not None and (
                    not answer or not numbers_ok(answer, crm_facts)
                ):
                    logger.info(
                        "CRM guardrail Telegram kích hoạt bot=%s user=%s",
                        bot.id,
                        user_id,
                    )
                    answer = render_fallback(crm_facts)
                answer = answer or ERROR_MESSAGE

        if (
            result is not None
            and result.conversation_id
            and result.conversation_id != conversation_id
        ):
            async with session_scope() as session:
                await save_conversation_id(
                    session,
                    PLATFORM,
                    conversation_key,
                    result.conversation_id,
                )

        text_sent = False
        try:
            await telegram_client.send_message(
                chat_id,
                answer,
            )
            text_sent = True
        except Exception:
            # Dify đã tiêu token dù Telegram tạm thời gửi lỗi;
            # Ghi usage để dashboard thống kê đầy đủ.
            logger.exception(
                "Gửi câu trả lời Telegram thất bại "
                "link=%s user=%s",
                telegram_link_id,
                user_id,
            )

        if text_sent:
            await _send_crm_images(
                telegram_client,
                chat_id,
                crm_facts,
            )

        if result is not None:
            await _record_dify_usage(
                bot=bot,
                result=result,
                user_id=user_id,
            )

    except Exception:
        logger.exception(
            "Xử lý Telegram message thất bại link=%s user=%s",
            telegram_link_id,
            user_id,
        )

        if telegram_client is not None:
            try:
                await telegram_client.send_message(
                    chat_id,
                    ERROR_MESSAGE,
                )
            except Exception:
                logger.exception(
                    "Không gửi được thông báo lỗi Telegram"
                )


async def _record_dify_usage(
    *,
    bot: Bot,
    result: ChatResult,
    user_id: int,
) -> None:
    """Ghi chi phí Dify cho Telegram mà không chặn việc trả lời."""

    if not result.usage_received:
        logger.warning(
            "Không bắt được token Telegram "
            "(usage_received=False) — không ghi usage bot=%s",
            bot.id,
        )
        return

    try:
        async with session_scope() as session:
            await record_usage(
                session,
                bot_id=bot.id,
                message_id=result.message_id,
                # Cột giữ tên legacy từ Facebook; thêm prefix để
                # phân biệt người dùng Telegram trong monitoring.
                fb_sender_id=f"tg:{user_id}",
                prompt_tokens=result.prompt_tokens,
                completion_tokens=result.completion_tokens,
                total_tokens=result.total_tokens,
                dify_total_price=result.dify_total_price,
                customer_id=bot.customer_id,
            )
    except Exception:
        logger.exception(
            "Ghi usage Telegram thất bại bot=%s user=%s",
            bot.id,
            user_id,
        )
