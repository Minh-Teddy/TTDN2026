"""Webhook nội bộ Zalo User (tài khoản cá nhân) — nhận tin từ Gateway (zca-js).

Khác `app/webhook/zalo.py` (OA, Zalo POST trực tiếp): ở đây **Gateway Node.js** giữ
WebSocket, chuẩn hoá tin rồi POST nội bộ vào 3 endpoint dưới (xác thực shared secret):

  POST /internal/zalo-user/inbound         -> Gateway đẩy tin khách; ta route + trả lời.
  GET  /internal/zalo-user/accounts        -> Gateway xin TK còn phiên + credential (giải mã)
                                              để nạp lại listener khi khởi động.
  POST /internal/zalo-user/account-status  -> Gateway báo phiên chết/sống (expired/active).

Từ khâu route -> Dify/CRM: tái sử dụng khối xử lý như OA, chỉ khác đường gửi
(gọi ngược Gateway qua zalo_user_gateway_client thay vì Zalo Send API) và khoá định
tuyến là `account_id` (uid TK) + `thread_id` (cuộc chat).
"""

import json
import logging

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException

from app.clients.zalo_user_gateway import zalo_user_gateway_client
from app.core.config import settings
from app.core.crypto import decrypt
from app.core.database import session_scope
from app.core.native_llm import native_llm_client
from app.core.repository import (
    get_conversation_id,
    get_zalo_user_by_account_id,
    is_message_processed,
    list_active_zalo_user_accounts,
    mark_message_processed,
    record_usage,
    save_conversation_id,
    update_zalo_user_status,
)
from app.integrations.tools import (
    gather_crm_facts,
    numbers_ok,
    render_facts_for_llm,
    render_fallback,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/internal/zalo-user", tags=["zalo_user"])

PLATFORM = "zalo_user"
ERROR_MSG = "⚠️ Có lỗi xảy ra, thử lại sau giúp mình."


def _auth(secret: str | None) -> None:
    """Chặn nếu sai/thiếu shared secret (không cấu hình secret -> khoá luôn cho an toàn)."""
    if not settings.zalo_user_gateway_secret or secret != settings.zalo_user_gateway_secret:
        raise HTTPException(status_code=401, detail="Invalid gateway secret")


# ===================================================================
# Endpoint Gateway gọi vào
# ===================================================================

@router.post("/inbound")
async def inbound(
    payload: dict,
    background_tasks: BackgroundTasks,
    x_gateway_secret: str | None = Header(default=None),
):
    _auth(x_gateway_secret)

    account_id = str(payload.get("account_id") or "")
    thread_id = str(payload.get("thread_id") or "")
    thread_type = int(payload.get("thread_type") or 0)
    message_id = str(payload.get("message_id") or "")
    text = (payload.get("text") or "").strip()

    if not account_id or not thread_id or not text:
        return {"ok": True, "skipped": "missing-fields"}

    # Idempotency: kèm account_id để 2 TK khác nhau không đụng message_id của nhau.
    dedup_id = f"{account_id}:{message_id}" if message_id else None
    if dedup_id:
        async with session_scope() as session:
            if await is_message_processed(session, PLATFORM, dedup_id):
                return {"ok": True, "skipped": "duplicate"}
            await mark_message_processed(session, PLATFORM, dedup_id)

    background_tasks.add_task(_process, account_id, thread_id, thread_type, text)
    return {"ok": True}


@router.get("/accounts")
async def list_accounts(x_gateway_secret: str | None = Header(default=None)):
    """Gateway nạp lại phiên khi khởi động: trả TK còn sống + credential ĐÃ GIẢI MÃ.

    Chỉ trả trong mạng nội bộ + kèm shared secret. credential không bao giờ ra ngoài.
    """
    _auth(x_gateway_secret)
    out: list[dict] = []
    async with session_scope() as session:
        rows = await list_active_zalo_user_accounts(session)
        for r in rows:
            if not r.credential_enc:
                continue
            try:
                credential = json.loads(decrypt(r.credential_enc))
            except Exception:
                logger.exception("Giải mã credential thất bại account=%s", r.account_id)
                continue
            out.append(
                {
                    "account_id": r.account_id,
                    "bot_id": str(r.bot_id),
                    "credential": credential,
                }
            )
    return out


@router.post("/account-status")
async def account_status(
    payload: dict, x_gateway_secret: str | None = Header(default=None)
):
    _auth(x_gateway_secret)
    account_id = str(payload.get("account_id") or "")
    status = str(payload.get("status") or "")
    if account_id and status:
        async with session_scope() as session:
            await update_zalo_user_status(session, account_id, status)
    return {"ok": True}


# ===================================================================
# Xử lý tin (tái dùng khối Dify/CRM như OA)
# ===================================================================

async def _send(account_id: str, thread_id: str, thread_type: int, text: str) -> None:
    if not text:
        return
    await zalo_user_gateway_client.send_message(account_id, thread_id, thread_type, text)


async def _process(
    account_id: str, thread_id: str, thread_type: int, text: str
) -> None:
    conv_key = f"{account_id}:{thread_id}"

    async with session_scope() as session:
        acc = await get_zalo_user_by_account_id(session, account_id)
    if acc is None:
        logger.info("Tin Zalo User cho account chưa nối: %s", account_id)
        return
    bot = acc.bot
    if bot is None or bot.status == "paused":
        return

    # App key riêng của bot (nếu có) -> không kèm inputs; ngược lại dùng app chung + inputs.
    api_key = None
    if bot.dify_app_api_key_enc:
        try:
            api_key = decrypt(bot.dify_app_api_key_enc)
        except Exception:
            logger.exception("Giải mã app key thất bại bot=%s", bot.id)
    inputs = None if api_key else bot.dify_inputs

    # CRM (live) — gather_crm_facts tự kiểm tra bot.crm_enabled + connection, None nếu không áp.
    crm_facts = None
    if settings.crm_llm_enrich:
        try:
            crm_facts = await gather_crm_facts(bot, text)
        except Exception:
            logger.exception("gather_crm_facts lỗi bot=%s", bot.id)

    await _reply_now(
        bot, account_id, thread_id, thread_type, conv_key, text, inputs, api_key, crm_facts
    )


async def _reply_now(
    bot,
    account_id: str,
    thread_id: str,
    thread_type: int,
    conv_key: str,
    text: str,
    inputs,
    api_key,
    crm_facts,
) -> None:
    try:
        async with session_scope() as session:
            conv_id = await get_conversation_id(session, PLATFORM, conv_key)
    except Exception:
        logger.exception("DB error fetching conversation key=%s", conv_key)
        await _send(account_id, thread_id, thread_type, ERROR_MSG)
        return

    query = text
    if crm_facts is not None:
        query = f"{render_facts_for_llm(crm_facts)}\n\n{query}"

    result = None
    try:
        result = await native_llm_client.chat(
            user_message=query,
            user_id=f"zalouser-{account_id}",
            inputs=inputs,
            conversation_id=conv_id,
            api_key=api_key,
        )
    except Exception:
        logger.exception("Dify lỗi account=%s", account_id)
        if crm_facts is None:
            await _send(account_id, thread_id, thread_type, ERROR_MSG)
            return

    if result is None:
        answer = render_fallback(crm_facts)
        new_conv_id = None
    else:
        answer = result.answer or ""
        if crm_facts is not None and (not answer or not numbers_ok(answer, crm_facts)):
            answer = render_fallback(crm_facts)
        elif not answer:
            answer = "(empty)"
        new_conv_id = result.conversation_id

    if new_conv_id and new_conv_id != conv_id:
        try:
            async with session_scope() as session:
                await save_conversation_id(session, PLATFORM, conv_key, new_conv_id)
        except Exception:
            logger.exception("DB error saving conversation key=%s", conv_key)

    await _send(account_id, thread_id, thread_type, answer)

    # Ảnh CRM khi khách hỏi rõ muốn xem hình.
    if crm_facts is not None and crm_facts.want_image and not crm_facts.needs_clarification:
        for image_url in crm_facts.image_list[:3]:
            try:
                await zalo_user_gateway_client.send_image(
                    account_id, thread_id, thread_type, image_url
                )
            except Exception:
                logger.exception("send_image (CRM) lỗi url=%s", image_url)

    # Ghi usage — không chặn việc trả lời.
    if result is not None and bot.customer is not None and result.usage_received:
        try:
            async with session_scope() as session:
                await record_usage(
                    session,
                    bot_id=bot.id,
                    message_id=result.message_id,
                    fb_sender_id=account_id,
                    prompt_tokens=result.prompt_tokens,
                    completion_tokens=result.completion_tokens,
                    total_tokens=result.total_tokens,
                    dify_total_price=result.dify_total_price,
                    customer_id=bot.customer_id,
                )
        except Exception:
            logger.exception("Ghi usage_logs thất bại bot=%s", bot.id)
