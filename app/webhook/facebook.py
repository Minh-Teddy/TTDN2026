"""
app/webhook/facebook.py

Webhook Facebook Messenger — MULTI-TENANT.

Luồng (mục 7 + 8 của kế hoạch):
  FB gửi tin -> lấy fb_page_id từ payload
    -> tra fanpage_links -> ra bot -> ra dify_inputs + page token (giải mã)
    -> native AI/RAG pipeline -> response
    -> facebook.send_message(page_token, câu trả lời)
    -> ghi usage_logs (bot_id, total_tokens... từ message_end) — KHÔNG chặn trả lời.

Tương thích ngược: nếu page chưa có trong fanpage_links nhưng .env có
FB_PAGE_ACCESS_TOKEN -> chạy kiểu legacy (1 page, không inputs, không ghi usage).
"""

import hashlib
import hmac
import logging
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy.ext.asyncio import AsyncSession
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from app.clients.facebook import facebook_client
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
    get_fanpage_by_page_id,
    get_human_last_reply,
    get_recent_turns,
    is_message_processed,
    mark_human_reply,
    mark_message_processed,
    record_usage,
    save_conversation_id,
    upsert_pending_reply,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/webhook/facebook", tags=["facebook"])

PLATFORM = "facebook"
ERROR_MSG = "⚠️ Có lỗi xảy ra, thử lại sau giúp mình."
TIMEOUT_MSG = "⏳ Hệ thống đang xử lý lâu, thử lại sau giúp mình."
DB_ERROR_MSG = "⚠️ Lỗi kết nối hệ thống, thử lại sau giúp mình."
RESET_WORDS = ("/reset", "reset")


def _verify_signature(raw_body: bytes, signature_header: str | None) -> bool:
    """Verify X-Hub-Signature-256: HMAC-SHA256(raw_body, app_secret)."""
    if not settings.fb_app_secret:
        logger.warning("FB_APP_SECRET not configured — skipping verify (DEV ONLY)")
        return True
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = hmac.new(
        settings.fb_app_secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    received = signature_header.removeprefix("sha256=")
    return hmac.compare_digest(expected, received)


# ----- GET handshake (FB verify webhook URL) -----
@router.get("")
async def fb_verify(
    hub_mode: str = Query(default="", alias="hub.mode"),
    hub_verify_token: str = Query(default="", alias="hub.verify_token"),
    hub_challenge: str = Query(default="", alias="hub.challenge"),
):
    if hub_mode == "subscribe" and hub_verify_token == settings.fb_verify_token:
        return PlainTextResponse(content=hub_challenge)
    raise HTTPException(status_code=403, detail="Verification failed")


# ----- POST events -----
@router.post("")
async def fb_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    x_hub_signature_256: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
):
    raw_body = await request.body()

    if not _verify_signature(raw_body, x_hub_signature_256):
        logger.warning("Facebook signature verification failed")
        raise HTTPException(status_code=401, detail="Invalid signature")

    payload = await request.json()

    if payload.get("object") != "page":
        return {"ok": True, "skipped": "not-page-event"}

    for entry in payload.get("entry", []):
        # `entry.id` = page thật. Với event ECHO (page là người gửi) thì
        # recipient.id LÀ KHÁCH, không phải page -> phải dùng entry.id cho page.
        entry_page_id = str(entry.get("id") or "")
        for event in entry.get("messaging", []):
            await _ack_and_schedule(entry_page_id, event, background_tasks, session)

    return {"ok": True}


async def _ack_and_schedule(
    entry_page_id: str,
    event: dict,
    background_tasks: BackgroundTasks,
    session: AsyncSession,
) -> None:
    msg = event.get("message", {})

    # ----- Echo: page vừa gửi đi 1 tin (bot tự gửi HOẶC người trực gõ tay) -----
    if msg.get("is_echo"):
        app_id = str(msg.get("app_id") or "")
        if app_id and app_id == str(settings.fb_app_id):
            return  # tin do app của BOT gửi -> loop guard (như cũ)
        # còn lại = NGƯỜI TRỰC gõ tay (Page Inbox / Business Suite / app khác)
        customer_psid = str(event.get("recipient", {}).get("id") or "")
        if not customer_psid:
            return
        conv_key = f"{entry_page_id}:{customer_psid}"
        human_text = msg.get("text") or ""
        background_tasks.add_task(_record_human_reply, conv_key, human_text)
        return

    # ----- Tin thường từ khách: recipient.id = page -----
    page_id = str(event.get("recipient", {}).get("id") or entry_page_id)
    sender_psid = event.get("sender", {}).get("id")
    if not sender_psid:
        return

    text = (msg.get("text") or "").strip()
    if not text and "postback" in event:
        text = (event["postback"].get("payload") or "").strip()
    if not text:
        return

    # Idempotency (key kèm page_id để 2 page khác nhau không đụng nhau)
    raw_mid = msg.get("mid") or event.get("postback", {}).get("mid")
    msg_id = f"{page_id}:{raw_mid}" if raw_mid else None
    if msg_id and await is_message_processed(session, PLATFORM, msg_id):
        return

    if msg_id:
        await mark_message_processed(session, PLATFORM, msg_id)

    background_tasks.add_task(
        _process_message, page_id=page_id, sender_psid=sender_psid, text=text
    )


async def _record_human_reply(conv_key: str, text: str) -> None:
    """Người trực vừa trả lời (echo): ghi mốc + nội dung (Hybrid) + huỷ job chờ."""
    try:
        async with session_scope() as session:
            await mark_human_reply(
                session, PLATFORM, conv_key, _utcnow(),
                text_=text, max_turns=settings.transcript_max_turns,
            )
            await cancel_pending_reply(session, PLATFORM, conv_key)
    except Exception:
        logger.exception("Lỗi ghi nhận người-trực key=%s", conv_key)


async def _crm_router_history(conv_key: str, text: str) -> list[str] | None:
    """V2-5 anaphora: đọc vài lượt khách TRƯỚC đó (cũ→mới) cho LLM-router, rồi ghi tin hiện
    tại vào buffer cho lượt sau. Chỉ gọi khi router bật + bot bật CRM. Lỗi -> None (router
    vẫn chạy không history). Tái dùng buffer recent_turns của human_takeover (dedup ở repo)."""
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


@retry(
    stop=stop_after_attempt(2),
    wait=wait_exponential(multiplier=1, max=5),
    retry=retry_if_exception_type((httpx.TimeoutException, httpx.ConnectError)),
    reraise=True,
)
async def _call_dify(
    text: str, sender_psid: str, conv_id: str | None, inputs: dict | None, api_key: str | None
) -> ChatResult:
    return await native_llm_client.chat(
        user_message=text,
        user_id=f"fb-{sender_psid}",
        inputs=inputs,
        conversation_id=conv_id,
        api_key=api_key,
    )


async def _send_error(sender_psid: str, msg: str, token: str | None) -> None:
    try:
        await facebook_client.send_message(sender_psid, msg, access_token=token)
    except Exception:
        logger.exception("Cannot send error message to FB psid=%s", sender_psid)


async def _send_crm_image(crm_facts, sender_psid: str, token: str | None) -> None:
    """Khách hỏi rõ muốn xem hình (want_image) -> gửi kèm ảnh sản phẩm riêng (tối đa 3, theo
    thứ tự CRM trả về), sau câu trả lời text. Không có ảnh / không hỏi -> bỏ qua lặng lẽ.
    1 ảnh lỗi không chặn các ảnh còn lại."""
    if crm_facts is None or not crm_facts.want_image or crm_facts.needs_clarification:
        return
    for image_url in crm_facts.image_list[:3]:
        try:
            await facebook_client.send_image(sender_psid, image_url, access_token=token)
        except Exception:
            logger.exception("FB send_image (CRM) failed psid=%s url=%s", sender_psid, image_url)


async def _resolve_routing(page_id: str):
    """Trả về (bot, page_token, inputs, api_key). bot=None nếu chạy kiểu legacy.

    - Bot dedicated (đã có app riêng): dùng api_key riêng + KHÔNG inputs (app tự có prompt+KB).
    - Bot shared / chưa provision app: dùng app chung qua dify_inputs.
    Raise nếu DB lỗi (caller xử lý).
    """
    async with session_scope() as session:
        fanpage = await get_fanpage_by_page_id(session, page_id)

    if fanpage is not None:
        bot = fanpage.bot
        try:
            token = decrypt(fanpage.page_access_token_enc)
        except Exception:
            logger.exception("Giải mã page token thất bại page_id=%s", page_id)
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

    # Fallback legacy: 1 page chung qua .env
    if settings.fb_page_access_token:
        logger.info("page_id=%s chưa map trong DB — chạy legacy (token .env)", page_id)
        return None, settings.fb_page_access_token, None, None

    logger.warning("page_id=%s không có mapping và không có token fallback — bỏ qua", page_id)
    return None, None, None, None


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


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


async def _process_message(
    page_id: str, sender_psid: str, text: str, *, from_poller: bool = False
) -> None:
    # conversation key gắn page để bot khác nhau không trộn ngữ cảnh
    conv_user_key = f"{page_id}:{sender_psid}"

    # 1. Resolve bot + token
    try:
        bot, page_token, inputs, api_key = await _resolve_routing(page_id)
    except Exception:
        logger.exception("DB error resolving routing page_id=%s", page_id)
        return

    if page_token is None:
        return  # không gửi được, bỏ qua

    # Bot tạm dừng -> không trả lời
    if bot is not None and bot.status == "paused":
        logger.info("Bot %s đang paused — bỏ qua tin từ psid=%s", bot.id, sender_psid)
        return

    # 2. Lệnh reset (chỉ với tin thật từ khách)
    if not from_poller and text.lower() in RESET_WORDS:
        try:
            async with session_scope() as session:
                await delete_conversation_mapping(session, PLATFORM, conv_user_key)
                await clear_conversation_runtime(session, PLATFORM, conv_user_key)
        except Exception:
            logger.exception("DB error reset conversation key=%s", conv_user_key)
        await _send_error(sender_psid, "Đã reset cuộc hội thoại.", page_token)
        return

    # 2b. Tích hợp CRM (live): nếu bot này bật CRM (bot.crm_enabled), tenant đã nối CRM,
    #     và tin nhắn hỏi tồn kho / tra đơn / xem hình -> trả lời trực tiếp từ CRM, không
    #     qua Dify. Bot tắt CRM hoặc tenant CHƯA nối CRM -> bỏ qua hoàn toàn (gather_crm_facts
    #     trả None). Mọi lỗi -> None -> tiếp tục luồng Dify.
    if bot is not None:
        # V2-5: lịch sử lượt khách trước đó cho LLM-router (anaphora). Chỉ tốn 1 read+write
        # buffer khi router BẬT + bot bật CRM; router tắt -> None, không đụng DB.
        crm_history = None
        if settings.crm_router_llm and bot.crm_enabled:
            crm_history = await _crm_router_history(conv_user_key, text)
        if settings.crm_llm_enrich:
            # Mới: chỉ GOM dữ kiện rồi để LLM (Dify) soạn câu tư vấn/bán hàng, có guardrail.
            # Hỏi tồn/đơn + bot bật CRM + đã nối CRM -> trả lời ngay (bỏ qua lịch), như cũ.
            crm_facts = await gather_crm_facts(bot, text, history=crm_history)
            if crm_facts is not None:
                await _reply_now(
                    bot, page_token, inputs, api_key, sender_psid, conv_user_key, text,
                    use_context=False, crm_facts=crm_facts,
                )
                return
        else:
            # Cũ: trả thẳng câu template từ CRM, không qua Dify.
            crm_facts_tpl = await gather_crm_facts(bot, text, history=crm_history)
            if crm_facts_tpl is not None:
                try:
                    await facebook_client.send_message(
                        sender_psid, render_fallback(crm_facts_tpl), access_token=page_token
                    )
                except Exception:
                    logger.exception("FB send_message (CRM) failed psid=%s", sender_psid)
                else:
                    await _send_crm_image(crm_facts_tpl, sender_psid, page_token)
                return

    # 2c. Chế độ theo lịch giờ-hoạt-động (chỉ áp với tin thật; poller luôn trả lời ngay).
    sched = bot.reply_schedule if bot is not None else None
    if not from_poller and is_enabled(sched):
        now = _utcnow()
        if is_autonomous_now(sched, now):
            # CHỦ LỰC: né nếu người trực vừa hoạt động trong cửa sổ takeover.
            try:
                async with session_scope() as session:
                    last = await get_human_last_reply(session, PLATFORM, conv_user_key)
            except Exception:
                logger.exception("DB error get_human_last_reply key=%s", conv_user_key)
                last = None
            if last is not None and last > now - timedelta(minutes=takeover_window_minutes(sched)):
                # Bot im, nhưng đệm tin khách để nạp lại khi tiếp quản (Hybrid).
                try:
                    async with session_scope() as session:
                        await append_customer_turn(
                            session, PLATFORM, conv_user_key, text, now,
                            max_turns=settings.transcript_max_turns,
                        )
                except Exception:
                    logger.exception("DB error append_customer_turn key=%s", conv_user_key)
                logger.info("Bot né người-trực (autonomous) key=%s", conv_user_key)
                return
            # không có người trực -> trả lời ngay (rơi xuống _reply_now)
        else:
            # DỰ PHÒNG: đệm tin + hẹn job sau N phút. KHÔNG gọi Dify, KHÔNG gửi gì.
            n = fallback_minutes(sched)
            try:
                async with session_scope() as session:
                    await append_customer_turn(
                        session, PLATFORM, conv_user_key, text, now,
                        max_turns=settings.transcript_max_turns,
                    )
                    await upsert_pending_reply(
                        session,
                        platform=PLATFORM,
                        conversation_key=conv_user_key,
                        page_id=page_id,
                        sender_psid=sender_psid,
                        trigger_text=text,
                        customer_msg_at=now,
                        due_at=now + timedelta(minutes=n),
                    )
            except Exception:
                logger.exception("DB error enqueue pending key=%s", conv_user_key)
            logger.info("Hẹn trả lời sau %d phút (standby) key=%s", n, conv_user_key)
            return

    # 3. Trả lời (autonomous tức thì HOẶC poller fire sau N phút).
    #    Chỉ nạp lại context (Hybrid) khi bot CÓ bật lịch, hoặc từ poller — bot legacy
    #    (chưa bật lịch) giữ nguyên hành vi cũ + khỏi tốn query thừa mỗi tin.
    await _reply_now(
        bot, page_token, inputs, api_key, sender_psid, conv_user_key, text,
        use_context=from_poller or is_enabled(sched),
    )


async def _reply_now(
    bot, page_token, inputs, api_key, sender_psid: str, conv_user_key: str, text: str,
    *, use_context: bool = True, crm_facts=None,
) -> None:
    """Sinh câu trả lời qua Dify + gửi + ghi usage. Dùng chung cho luồng tức thì lẫn poller.

    Hybrid: nếu buffer recent_turns có lượt người-trực -> nạp lại làm bối cảnh.
    crm_facts (CrmFacts|None): nếu có -> GHÉP facts vào câu hỏi cho LLM + guardrail số liệu,
    lệch/rỗng thì dùng câu template an toàn (render_fallback).
    """
    # 0. Nạp context (Hybrid) — chỉ khi tính năng lịch áp dụng cho bot này.
    turns: list = []
    if use_context:
        try:
            async with session_scope() as session:
                turns = await get_recent_turns(session, PLATFORM, conv_user_key)
        except Exception:
            logger.exception("DB error get_recent_turns key=%s", conv_user_key)
            turns = []
    has_agent = any(t.get("role") == "agent" for t in turns)
    preamble = _build_context_preamble(turns) if has_agent else ""
    query = f"{preamble}{text}" if preamble else text

    # 1. Typing indicator
    try:
        await facebook_client.send_typing(sender_psid, on=True, access_token=page_token)
    except Exception:
        logger.warning("FB send_typing failed", exc_info=True)

    # 2. Lấy conversation_id hiện có
    try:
        async with session_scope() as session:
            conv_id = await get_conversation_id(session, PLATFORM, conv_user_key)
    except Exception:
        logger.exception("DB error fetching conversation key=%s", conv_user_key)
        await _send_error(sender_psid, DB_ERROR_MSG, page_token)
        return

    # 3. Gọi Dify — GHÉP dữ kiện CRM (nếu có) vào ĐẦU câu hỏi (không cần khai biến phía Dify).
    if crm_facts is not None:
        query = f"{render_facts_for_llm(crm_facts)}\n\n{query}"
    result = None
    try:
        result = await _call_dify(query, sender_psid, conv_id, inputs, api_key)
    except httpx.TimeoutException:
        logger.warning("Dify timeout for psid=%s after retries", sender_psid)
        if crm_facts is None:
            await _send_error(sender_psid, TIMEOUT_MSG, page_token)
            return
    except httpx.HTTPStatusError as e:
        logger.exception("Dify HTTP %s for psid=%s", e.response.status_code, sender_psid)
        if crm_facts is None:
            await _send_error(sender_psid, ERROR_MSG, page_token)
            return
    except Exception:
        logger.exception("Dify unexpected error psid=%s", sender_psid)
        if crm_facts is None:
            await _send_error(sender_psid, ERROR_MSG, page_token)
            return

    if result is None:
        # Dify không gọi được (vd. timeout/mất kết nối) NHƯNG đã có dữ kiện CRM thật ->
        # khỏi cần LLM, trả thẳng câu template an toàn (cùng lưới an toàn guardrail dưới).
        logger.info("Dify không gọi được, dùng template CRM trực tiếp psid=%s", sender_psid)
        answer = render_fallback(crm_facts)
        new_conv_id = None
    else:
        answer = result.answer or ""
        # Guardrail: có dữ kiện CRM mà câu LLM trống hoặc số liệu lệch -> dùng câu template an toàn.
        if crm_facts is not None:
            if not answer or not numbers_ok(answer, crm_facts):
                logger.info("CRM guardrail kích hoạt (LLM trống/lệch số) -> fallback template psid=%s", sender_psid)
                answer = render_fallback(crm_facts)
        elif not answer:
            answer = "(empty)"
        new_conv_id = result.conversation_id

    # 4. Lưu conversation_id mới
    if new_conv_id and new_conv_id != conv_id:
        try:
            async with session_scope() as session:
                await save_conversation_id(session, PLATFORM, conv_user_key, new_conv_id)
        except Exception:
            logger.exception("DB error saving conversation key=%s", conv_user_key)

    # 5. Trả lời khách
    try:
        await facebook_client.send_message(sender_psid, answer, access_token=page_token)
    except Exception:
        logger.exception("FB send_message failed psid=%s", sender_psid)
    else:
        await _send_crm_image(crm_facts, sender_psid, page_token)

    # 6. Đã bàn giao context cho bot -> xoá buffer (no-op nếu rỗng).
    if turns:
        try:
            async with session_scope() as session:
                await clear_recent_turns(session, PLATFORM, conv_user_key)
        except Exception:
            logger.exception("DB error clearing recent_turns key=%s", conv_user_key)

    # 7. Ghi usage_logs — KHÔNG chặn việc trả lời (đã gửi xong ở bước 5).
    #    result=None (Dify không gọi được) -> không có token để ghi, bỏ qua.
    if result is None:
        pass
    elif bot is not None and result.usage_received:
        try:
            async with session_scope() as session:
                await record_usage(
                    session,
                    bot_id=bot.id,
                    message_id=result.message_id,
                    fb_sender_id=sender_psid,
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
