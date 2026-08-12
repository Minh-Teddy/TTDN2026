"""Webhook Zalo OA — MULTI-TENANT.

Luồng:
  Zalo gửi tin -> lấy `oa_id` từ payload
    -> tra zalo_oa_links -> ra bot + access_token của OA (giải mã/refresh)
    -> (CRM live nếu bật) / (lịch giờ-hoạt-động nếu bật) / trả lời ngay
    -> native AI/RAG pipeline -> response
    -> zalo_oa_client.send_message(user_id, câu trả lời, access_token=token OA)

Tương thích ngược: OA chưa nối trong DB nhưng .env có token Zalo -> chạy kiểu
legacy (1 OA chung) nhưng vẫn sử dụng pipeline AI native.

Người-trực (takeover): Zalo KHÔNG có echo/app_id như Meta. Ta đánh dấu mọi message_id
BOT gửi (prefix `sent:` trong processed_messages); khi Zalo bắn event `oa_send_text`
mà message_id KHÔNG nằm trong tập đó -> tin do nhân viên gõ tay trên Zalo OA Manager.
"""

import hashlib
import hmac
import json
import logging
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from app.clients.zalo_oa import zalo_oa_client
from app.core.config import settings
from app.core.crypto import decrypt
from app.core.database import get_session, session_scope
from app.core.native_rag import NativeChatResult as ChatResult
from app.core.native_llm import native_llm_client
from app.core.schedule import (
    fallback_minutes,
    is_autonomous_now,
    is_enabled,
    takeover_window_minutes,
)
from app.integrations.tools import (
    gather_crm_facts,
    numbers_ok,
    render_facts_for_llm,
    render_fallback,
)
from app.core.repository import (
    append_customer_turn,
    cancel_pending_reply,
    clear_conversation_runtime,
    clear_recent_turns,
    delete_conversation_mapping,
    get_conversation_id,
    get_human_last_reply,
    get_recent_turns,
    get_zalo_oa_by_id,
    is_message_processed,
    mark_human_reply,
    mark_message_processed,
    record_usage,
    save_conversation_id,
    upsert_pending_reply,
)
from app.services.zalo_token import zalo_token_manager

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/webhook/zalo", tags=["zalo_oa"])

PLATFORM = "zalo_oa"
ERROR_MSG = "⚠️ Có lỗi xảy ra, thử lại sau giúp mình."
TIMEOUT_MSG = "⏳ Hệ thống đang xử lý lâu, thử lại sau giúp mình."
DB_ERROR_MSG = "⚠️ Lỗi kết nối hệ thống, thử lại sau giúp mình."
NON_TEXT_MSG = "Hiện mình chỉ hỗ trợ tin nhắn văn bản. Bạn nhập nội dung giúp mình nhé!"
RESET_WORDS = ("/reset", "reset")


def _verify_signature(raw_body: bytes, signature_header: str | None) -> bool:
    """
    Verify X-ZEvent-Signature.

    Algorithm (theo docs Zalo OA hiện hành):
        mac = SHA256(app_id + raw_body_str + timestamp + oa_secret_key)
    Header có thể có prefix 'mac=' hoặc không.
    """
    if not signature_header:
        return False
    if not settings.zalo_oa_secret_key:
        logger.warning("ZALO_OA_SECRET_KEY not configured — skipping verify (DEV ONLY)")
        return True

    try:
        body = json.loads(raw_body)
    except json.JSONDecodeError:
        return False

    app_id = body.get("app_id", "")
    timestamp = body.get("timestamp", "")
    base_string = (
        f"{app_id}{raw_body.decode('utf-8')}{timestamp}{settings.zalo_oa_secret_key}"
    )
    expected = hashlib.sha256(base_string.encode("utf-8")).hexdigest()
    received = signature_header.removeprefix("mac=").strip()
    return hmac.compare_digest(expected, received)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@router.post("")
async def zalo_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    x_zevent_signature: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
):
    raw_body = await request.body()

    if not _verify_signature(raw_body, x_zevent_signature):
        logger.warning("Zalo signature verification failed")
        raise HTTPException(status_code=401, detail="Invalid signature")

    payload = await request.json()
    event_name = payload.get("event_name", "")

    # ----- OA gửi tin (BOT tự gửi HOẶC người-trực gõ tay trên Zalo OA Manager) -----
    if event_name == "oa_send_text":
        await _handle_oa_send(payload, background_tasks, session)
        return {"ok": True}

    # ----- Chỉ xử lý tin do KHÁCH gửi -----
    if not event_name.startswith("user_send_"):
        logger.info("Skipping Zalo event: %s", event_name)
        return {"ok": True, "skipped": event_name}

    # OA nhận tin nằm ở recipient.id (event user_send_*). Zalo KHÔNG để oa_id ở cấp
    # cao nhất cho event này -> đọc recipient.id, fallback oa_id nếu có.
    oa_id = str(
        payload.get("oa_id") or payload.get("recipient", {}).get("id") or ""
    )
    sender_id = payload.get("sender", {}).get("id")
    msg = payload.get("message", {})
    text = (msg.get("text") or "").strip()
    msg_id = str(msg.get("msg_id", ""))

    if not sender_id:
        return {"ok": True, "skipped": "no-user"}

    # Idempotency: kèm oa_id để 2 OA khác nhau không đụng msg_id của nhau.
    dedup_id = f"{oa_id}:{msg_id}" if oa_id and msg_id else msg_id
    if dedup_id and await is_message_processed(session, PLATFORM, dedup_id):
        return {"ok": True, "skipped": "duplicate"}

    # Tin không phải text (ảnh/sticker/file/location/gif...): nudge lịch sự, không đẩy Dify.
    if event_name != "user_send_text" or not text:
        if dedup_id:
            await mark_message_processed(session, PLATFORM, dedup_id)
        background_tasks.add_task(_reply_simple, oa_id, sender_id, NON_TEXT_MSG)
        return {"ok": True, "skipped": "non-text"}

    conv_key = f"{oa_id}:{sender_id}" if oa_id else sender_id

    if text.lower() in RESET_WORDS:
        await delete_conversation_mapping(session, PLATFORM, conv_key)
        await clear_conversation_runtime(session, PLATFORM, conv_key)
        if dedup_id:
            await mark_message_processed(session, PLATFORM, dedup_id)
        background_tasks.add_task(
            _reply_simple, oa_id, sender_id, "Đã reset cuộc hội thoại."
        )
        return {"ok": True}

    if dedup_id:
        await mark_message_processed(session, PLATFORM, dedup_id)

    background_tasks.add_task(
        _process_message, oa_id=oa_id, user_id=sender_id, text=text
    )
    return {"ok": True}


# ===== Người-trực (takeover) =====

async def _handle_oa_send(
    payload: dict, background_tasks: BackgroundTasks, session: AsyncSession
) -> None:
    """Event `oa_send_text`: OA vừa gửi 1 tin. Phân biệt BOT vs người-trực.

    Với oa_send_text: sender.id = OA, recipient.id = KHÁCH (ngược với user_send_*).
    """
    msg = payload.get("message", {})
    message_id = str(msg.get("msg_id") or "")
    # BOT tự gửi -> loop guard (đã đánh dấu `sent:<id>` khi gửi).
    if message_id and await is_message_processed(session, PLATFORM, f"sent:{message_id}"):
        return

    oa_id = str(payload.get("oa_id") or payload.get("sender", {}).get("id") or "")
    customer_id = str(payload.get("recipient", {}).get("id") or "")
    if not customer_id:
        return
    conv_key = f"{oa_id}:{customer_id}" if oa_id else customer_id
    human_text = msg.get("text") or ""
    background_tasks.add_task(_record_human_reply, conv_key, human_text)


async def _record_human_reply(conv_key: str, text: str) -> None:
    """Người-trực vừa trả lời: ghi mốc + nội dung (Hybrid) + huỷ job chờ."""
    try:
        async with session_scope() as session:
            await mark_human_reply(
                session, PLATFORM, conv_key, _utcnow(),
                text_=text, max_turns=settings.transcript_max_turns,
            )
            await cancel_pending_reply(session, PLATFORM, conv_key)
    except Exception:
        logger.exception("Lỗi ghi nhận người-trực key=%s", conv_key)


# ===== Gửi tin (mọi đường gửi phải đánh dấu message_id là của-bot) =====

async def _mark_bot_sent(message_ids: list[str]) -> None:
    """Đánh dấu các message_id BOT vừa gửi (loop guard cho event oa_send_text)."""
    ids = [m for m in message_ids if m]
    if not ids:
        return
    try:
        async with session_scope() as session:
            for mid in ids:
                await mark_message_processed(session, PLATFORM, f"sent:{mid}")
    except Exception:
        logger.exception("Không đánh dấu message_id bot đã gửi")


async def _send(user_id: str, text: str, token: str | None) -> None:
    """Gửi text + đánh dấu message_id là của-bot. Lỗi -> nuốt (đã log)."""
    if not token or not text:
        return
    try:
        ids = await zalo_oa_client.send_message(user_id, text, access_token=token)
    except Exception:
        logger.exception("Zalo send failed user=%s", user_id)
        return
    await _mark_bot_sent(ids)


async def _reply_simple(oa_id: str, user_id: str, message: str) -> None:
    """Gửi 1 câu ngắn (nudge / ack reset) trong background task."""
    token = await _safe_token(oa_id)
    await _send(user_id, message, token)


async def _send_crm_image(crm_facts, user_id: str, token: str | None) -> None:
    """Khách hỏi rõ muốn xem hình (want_image) -> gửi kèm ảnh sản phẩm (tối đa 3).
    Không có ảnh / không hỏi -> bỏ qua. 1 ảnh lỗi không chặn các ảnh còn lại."""
    if crm_facts is None or not crm_facts.want_image or crm_facts.needs_clarification:
        return
    for image_url in crm_facts.image_list[:3]:
        try:
            mid = await zalo_oa_client.send_image(user_id, image_url, access_token=token)
        except Exception:
            logger.exception("Zalo send_image (CRM) failed user=%s url=%s", user_id, image_url)
        else:
            await _mark_bot_sent([mid] if mid else [])


async def _safe_token(oa_id: str) -> str | None:
    """Lấy access_token của OA (multi-tenant) hoặc token legacy. Lỗi -> None."""
    try:
        if oa_id:
            async with session_scope() as session:
                link = await get_zalo_oa_by_id(session, oa_id)
            if link is not None:
                return await zalo_token_manager.get_access_token_for_oa(oa_id)
        return await zalo_token_manager.get_access_token()
    except Exception:
        logger.exception("Không lấy được access_token Zalo oa_id=%s", oa_id)
        return None


async def _resolve_routing(oa_id: str):
    """Trả (bot, access_token, inputs, api_key). bot=None nếu chạy kiểu legacy.

    - Bot dedicated (có app Dify riêng): dùng api_key riêng + KHÔNG inputs.
    - Bot shared: dùng app chung qua dify_inputs.
    - OA chưa nối DB: fallback legacy (token .env, không inputs).
    """
    if oa_id:
        async with session_scope() as session:
            link = await get_zalo_oa_by_id(session, oa_id)
        if link is not None:
            bot = link.bot
            try:
                token = await zalo_token_manager.get_access_token_for_oa(oa_id)
            except Exception:
                logger.exception("Lấy token OA thất bại oa_id=%s", oa_id)
                token = None
            if bot is None:
                return None, token, None, None
            api_key = None
            if bot.dify_app_api_key_enc:
                try:
                    api_key = decrypt(bot.dify_app_api_key_enc)
                except Exception:
                    logger.exception("Giải mã app key thất bại bot=%s", bot.id)
            inputs = None if api_key else bot.dify_inputs
            return bot, token, inputs, api_key

    # Fallback legacy: 1 OA chung qua .env
    try:
        token = await zalo_token_manager.get_access_token()
    except Exception:
        logger.warning("OA chưa nối + không có token legacy oa_id=%s — bỏ qua", oa_id)
        return None, None, None, None
    return None, token, None, None


async def _crm_router_history(conv_key: str, text: str) -> list[str] | None:
    """Đọc vài lượt khách TRƯỚC đó (cũ→mới) cho LLM-router (anaphora), rồi ghi tin hiện tại
    vào buffer cho lượt sau. Chỉ gọi khi router bật + bot bật CRM. Lỗi -> None."""
    try:
        async with session_scope() as session:
            turns = await get_recent_turns(session, PLATFORM, conv_key)  # đọc TRƯỚC khi ghi
            await append_customer_turn(
                session, PLATFORM, conv_key, text, _utcnow(),
                max_turns=settings.transcript_max_turns,
            )
    except Exception:
        logger.exception("CRM router history lỗi key=%s", conv_key)
        return None
    hist = [t.get("text", "") for t in turns if t.get("role") == "customer" and t.get("text")]
    return hist[-3:] or None


def _build_context_preamble(turns: list) -> str:
    """Dựng đoạn bối cảnh ngắn từ vài lượt gần nhất (khách + nhân viên) — Hybrid."""
    lines = []
    for t in turns:
        txt = (t.get("text") or "").strip()
        if not txt:
            continue
        who = "Khách" if t.get("role") == "customer" else "Nhân viên"
        lines.append(f"{who}: {txt}")
    if not lines:
        return ""
    body = "\n".join(lines)
    return (
        "[Bối cảnh — nhân viên đã trao đổi với khách trước đó]\n"
        f"{body}\n"
        "[Hãy tiếp nối tự nhiên, đừng hỏi lại những điều đã rõ ở trên]\n\n"
    )


@retry(
    stop=stop_after_attempt(2),
    wait=wait_exponential(multiplier=1, max=5),
    retry=retry_if_exception_type((httpx.TimeoutException, httpx.ConnectError)),
    reraise=True,
)
async def _call_dify(
    text: str, user_id: str, conv_id: str | None, inputs: dict | None, api_key: str | None
) -> ChatResult:
    return await native_llm_client.chat(
        user_message=text,
        user_id=f"zalo-{user_id}",
        inputs=inputs,
        conversation_id=conv_id,
        api_key=api_key,
    )


async def _send_error(user_id: str, msg: str, token: str | None) -> None:
    await _send(user_id, msg, token)


async def _process_message(
    oa_id: str, user_id: str, text: str, *, from_poller: bool = False
) -> None:
    conv_key = f"{oa_id}:{user_id}" if oa_id else user_id

    bot, access_token, inputs, api_key = await _resolve_routing(oa_id)
    if access_token is None:
        return  # không gửi được, bỏ qua

    # Bot tạm dừng -> không trả lời.
    if bot is not None and bot.status == "paused":
        logger.info("Bot %s đang paused — bỏ qua tin Zalo user=%s", bot.id, user_id)
        return

    # Tích hợp CRM (live): bot bật CRM + tenant đã nối CRM + tin hỏi tồn/đơn/xem hình ->
    # trả lời trực tiếp từ CRM. Bot tắt CRM / chưa nối CRM -> gather_crm_facts trả None -> bỏ qua.
    if bot is not None:
        crm_history = None
        if settings.crm_router_llm and bot.crm_enabled:
            crm_history = await _crm_router_history(conv_key, text)
        if settings.crm_llm_enrich:
            crm_facts = await gather_crm_facts(bot, text, history=crm_history)
            if crm_facts is not None:
                await _reply_now(
                    bot, access_token, inputs, api_key, user_id, conv_key, text,
                    use_context=False, crm_facts=crm_facts,
                )
                return
        else:
            crm_facts_tpl = await gather_crm_facts(bot, text, history=crm_history)
            if crm_facts_tpl is not None:
                await _send(user_id, render_fallback(crm_facts_tpl), access_token)
                await _send_crm_image(crm_facts_tpl, user_id, access_token)
                return

    # Chế độ theo lịch giờ-hoạt-động (chỉ áp với tin thật; poller luôn trả lời ngay).
    sched = bot.reply_schedule if bot is not None else None
    if not from_poller and is_enabled(sched):
        now = _utcnow()
        if is_autonomous_now(sched, now):
            # CHỦ LỰC: né nếu người-trực vừa hoạt động trong cửa sổ takeover.
            try:
                async with session_scope() as session:
                    last = await get_human_last_reply(session, PLATFORM, conv_key)
            except Exception:
                logger.exception("DB error get_human_last_reply key=%s", conv_key)
                last = None
            if last is not None and last > now - timedelta(minutes=takeover_window_minutes(sched)):
                try:
                    async with session_scope() as session:
                        await append_customer_turn(
                            session, PLATFORM, conv_key, text, now,
                            max_turns=settings.transcript_max_turns,
                        )
                except Exception:
                    logger.exception("DB error append_customer_turn key=%s", conv_key)
                logger.info("Bot né người-trực (autonomous) key=%s", conv_key)
                return
            # không có người trực -> trả lời ngay (rơi xuống _reply_now)
        else:
            # DỰ PHÒNG: đệm tin + hẹn job sau N phút. KHÔNG gọi Dify, KHÔNG gửi gì.
            n = fallback_minutes(sched)
            try:
                async with session_scope() as session:
                    await append_customer_turn(
                        session, PLATFORM, conv_key, text, now,
                        max_turns=settings.transcript_max_turns,
                    )
                    await upsert_pending_reply(
                        session,
                        platform=PLATFORM,
                        conversation_key=conv_key,
                        page_id=oa_id,
                        sender_psid=user_id,
                        trigger_text=text,
                        customer_msg_at=now,
                        due_at=now + timedelta(minutes=n),
                    )
            except Exception:
                logger.exception("DB error enqueue pending key=%s", conv_key)
            logger.info("Hẹn trả lời sau %d phút (standby) key=%s", n, conv_key)
            return

    # Trả lời (autonomous tức thì HOẶC poller fire sau N phút).
    await _reply_now(
        bot, access_token, inputs, api_key, user_id, conv_key, text,
        use_context=from_poller or is_enabled(sched),
    )


async def _reply_now(
    bot, access_token, inputs, api_key, user_id: str, conv_key: str, text: str,
    *, use_context: bool = True, crm_facts=None,
) -> None:
    """Sinh câu trả lời qua Dify + gửi + ghi usage. Dùng chung cho luồng tức thì lẫn poller.

    Hybrid: nếu buffer recent_turns có lượt người-trực -> nạp lại làm bối cảnh.
    crm_facts (CrmFacts|None): nếu có -> GHÉP facts vào câu hỏi cho LLM + guardrail số liệu.
    """
    # 0. Nạp context (Hybrid) — chỉ khi tính năng lịch áp dụng cho bot này.
    turns: list = []
    if use_context:
        try:
            async with session_scope() as session:
                turns = await get_recent_turns(session, PLATFORM, conv_key)
        except Exception:
            logger.exception("DB error get_recent_turns key=%s", conv_key)
            turns = []
    has_agent = any(t.get("role") == "agent" for t in turns)
    preamble = _build_context_preamble(turns) if has_agent else ""
    query = f"{preamble}{text}" if preamble else text

    # 1. Lấy conversation_id hiện có
    try:
        async with session_scope() as session:
            conv_id = await get_conversation_id(session, PLATFORM, conv_key)
    except Exception:
        logger.exception("DB error fetching conversation key=%s", conv_key)
        await _send_error(user_id, DB_ERROR_MSG, access_token)
        return

    # 2. Gọi Dify — GHÉP dữ kiện CRM (nếu có) vào ĐẦU câu hỏi.
    if crm_facts is not None:
        query = f"{render_facts_for_llm(crm_facts)}\n\n{query}"
    result = None
    try:
        result = await _call_dify(query, user_id, conv_id, inputs, api_key)
    except httpx.TimeoutException:
        logger.warning("Dify timeout for user=%s after retries", user_id)
        if crm_facts is None:
            await _send_error(user_id, TIMEOUT_MSG, access_token)
            return
    except httpx.HTTPStatusError as e:
        logger.exception("Dify HTTP %s for user=%s", e.response.status_code, user_id)
        if crm_facts is None:
            await _send_error(user_id, ERROR_MSG, access_token)
            return
    except Exception:
        logger.exception("Dify unexpected error user=%s", user_id)
        if crm_facts is None:
            await _send_error(user_id, ERROR_MSG, access_token)
            return

    if result is None:
        # Dify không gọi được NHƯNG đã có dữ kiện CRM thật -> trả thẳng câu template an toàn.
        logger.info("Dify không gọi được, dùng template CRM trực tiếp user=%s", user_id)
        answer = render_fallback(crm_facts)
        new_conv_id = None
    else:
        answer = result.answer or ""
        # Guardrail: có dữ kiện CRM mà câu LLM trống hoặc số liệu lệch -> dùng câu template an toàn.
        if crm_facts is not None:
            if not answer or not numbers_ok(answer, crm_facts):
                logger.info("CRM guardrail kích hoạt -> fallback template user=%s", user_id)
                answer = render_fallback(crm_facts)
        elif not answer:
            answer = "(empty)"
        new_conv_id = result.conversation_id

    # 3. Lưu conversation_id mới
    if new_conv_id and new_conv_id != conv_id:
        try:
            async with session_scope() as session:
                await save_conversation_id(session, PLATFORM, conv_key, new_conv_id)
        except Exception:
            logger.exception("DB error saving conversation key=%s", conv_key)

    # 4. Trả lời khách (đánh dấu message_id của-bot) + ảnh CRM nếu có.
    await _send(user_id, answer, access_token)
    await _send_crm_image(crm_facts, user_id, access_token)

    # 5. Đã bàn giao context cho bot -> xoá buffer (no-op nếu rỗng).
    if turns:
        try:
            async with session_scope() as session:
                await clear_recent_turns(session, PLATFORM, conv_key)
        except Exception:
            logger.exception("DB error clearing recent_turns key=%s", conv_key)

    # 6. Ghi usage_logs — KHÔNG chặn việc trả lời (đã gửi xong ở bước 4).
    if result is None:
        pass
    elif bot is not None and result.usage_received:
        try:
            async with session_scope() as session:
                await record_usage(
                    session,
                    bot_id=bot.id,
                    message_id=result.message_id,
                    fb_sender_id=user_id,
                    prompt_tokens=result.prompt_tokens,
                    completion_tokens=result.completion_tokens,
                    total_tokens=result.total_tokens,
                    dify_total_price=result.dify_total_price,
                    customer_id=bot.customer_id,
                )
        except Exception:
            logger.exception("Ghi usage_logs thất bại bot=%s", bot.id)
    elif bot is not None and not result.usage_received:
        logger.warning(
            "Không bắt được token (usage_received=False) — KHÔNG ghi usage cho bot=%s",
            bot.id,
        )
