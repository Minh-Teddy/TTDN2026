"""Webhook Lazada IM chat."""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Mapping

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from app.clients.lazada import lazada_client
from app.core.config import settings
from app.core.crypto import decrypt
from app.core.database import get_session, session_scope
from app.core.native_rag import NativeChatResult as ChatResult
from app.core.native_llm import native_llm_client
from app.core.repository import (
    append_customer_turn,
    cancel_pending_reply,
    clear_conversation_runtime,
    clear_recent_turns,
    delete_conversation_mapping,
    get_conversation_id,
    get_human_last_reply,
    get_lazada_shop_by_seller_id,
    get_recent_turns,
    is_message_processed,
    mark_human_reply,
    mark_message_processed,
    record_usage,
    save_conversation_id,
    upsert_pending_reply,
)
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
from app.services.lazada_token import lazada_token_manager

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/webhook/lazada", tags=["lazada"])

PLATFORM = "lazada"
IM_SEND_MESSAGE_TYPE = "2"

ERROR_MSG = "Co loi xay ra, ban vui long thu lai sau."
TIMEOUT_MSG = "He thong dang xu ly lau, ban vui long thu lai sau."
DB_ERROR_MSG = "Loi ket noi he thong, ban vui long thu lai sau."
NON_TEXT_MSG = "Hien minh chi ho tro tin nhan van ban. Ban nhap noi dung giup minh nhe!"
RESET_WORDS = ("/reset", "reset")


@router.post("")
async def lazada_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
):
    raw_body = await request.body()
    if not raw_body:
        return {"ok": True, "service": "lazada_webhook"}

    if not _verify_signature(raw_body, authorization):
        logger.warning("Lazada signature verification failed")
        raise HTTPException(status_code=401, detail="Invalid signature")

    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError:
        logger.warning("Lazada webhook received invalid JSON")
        return {"ok": True, "skipped": "invalid-json"}

    message_type = _top_level_message_type(payload)
    if message_type and message_type != IM_SEND_MESSAGE_TYPE:
        logger.info("Skipping Lazada push message_type=%s", message_type)
        return {"ok": True, "skipped": f"message_type:{message_type}"}

    event = _extract_im_event(payload)
    if not event.seller_id or not event.session_id:
        logger.info("Skipping Lazada push without seller/session: %s", event.redacted())
        return {"ok": True, "skipped": "missing-route"}

    dedup_id = _dedup_id(event.seller_id, event.message_id)
    if dedup_id and await is_message_processed(session, PLATFORM, dedup_id):
        return {"ok": True, "skipped": "duplicate"}
    if dedup_id and await is_message_processed(session, PLATFORM, f"sent:{dedup_id}"):
        return {"ok": True, "skipped": "bot-echo"}

    if event.is_seller_side:
        if event.text:
            await _handle_seller_reply(event.seller_id, event.session_id, event.text)
        if dedup_id:
            await mark_message_processed(session, PLATFORM, dedup_id)
        return {"ok": True, "skipped": "seller-side"}

    if not event.text:
        if dedup_id:
            await mark_message_processed(session, PLATFORM, dedup_id)
        background_tasks.add_task(
            _reply_simple, event.seller_id, event.session_id, NON_TEXT_MSG
        )
        return {"ok": True, "skipped": "non-text"}

    if event.text.lower() in RESET_WORDS:
        conv_key = _conv_key(event.seller_id, event.session_id)
        await delete_conversation_mapping(session, PLATFORM, conv_key)
        await clear_conversation_runtime(session, PLATFORM, conv_key)
        if dedup_id:
            await mark_message_processed(session, PLATFORM, dedup_id)
        background_tasks.add_task(
            _reply_simple,
            event.seller_id,
            event.session_id,
            "Da reset cuoc hoi thoai.",
        )
        return {"ok": True}

    if dedup_id:
        await mark_message_processed(session, PLATFORM, dedup_id)

    background_tasks.add_task(
        _process_message,
        seller_id=event.seller_id,
        session_id=event.session_id,
        text=event.text,
    )
    return {"ok": True}


@router.api_route("", methods=["GET", "HEAD"], include_in_schema=False)
async def lazada_webhook_health():
    return {"ok": True, "service": "lazada_webhook"}


class LazadaIMEvent:
    def __init__(
        self,
        *,
        seller_id: str,
        session_id: str,
        message_id: str,
        text: str,
        sender_role: str,
        from_id: str,
    ) -> None:
        self.seller_id = seller_id
        self.session_id = session_id
        self.message_id = message_id
        self.text = text
        self.sender_role = sender_role
        self.from_id = from_id

    @property
    def is_seller_side(self) -> bool:
        role = self.sender_role.lower()
        if any(word in role for word in ("seller", "shop", "operator", "agent")):
            return True
        if self.seller_id and self.from_id and self.from_id == self.seller_id:
            return True
        return False

    def redacted(self) -> dict[str, str]:
        return {
            "seller_id": self.seller_id,
            "session_id": self.session_id,
            "message_id": self.message_id,
            "sender_role": self.sender_role,
        }


def _verify_signature(raw_body: bytes, authorization_header: str | None) -> bool:
    if not settings.lazada_app_key or not settings.lazada_app_secret:
        logger.warning("Lazada app credentials not configured; skipping verify")
        return True
    return lazada_client.verify_push_signature(raw_body, authorization_header)


def _top_level_message_type(payload: Mapping[str, Any]) -> str:
    value = payload.get("message_type", payload.get("messageType"))
    if value is not None:
        return str(value)
    return _first_text(payload, ("message_type", "messageType"))


def _extract_im_event(payload: Mapping[str, Any]) -> LazadaIMEvent:
    seller_id = _first_text(
        payload,
        (
            "seller_id",
            "sellerId",
            "seller_account_id",
            "sellerAccountId",
            "shop_id",
            "shopId",
        ),
    )
    session_id = _first_text(
        payload,
        ("session_id", "sessionId", "chat_id", "chatId", "conversation_id"),
    )
    message_id = _first_text(
        payload,
        (
            "message_id",
            "messageId",
            "msg_id",
            "msgId",
            "message_code",
            "messageCode",
        ),
    )
    sender_role = _first_text(
        payload,
        (
            "sender_type",
            "senderType",
            "from_account_type",
            "fromAccountType",
            "account_type",
            "accountType",
            "role",
        ),
    )
    from_id = _first_text(
        payload,
        (
            "from_account_id",
            "fromAccountId",
            "sender_id",
            "senderId",
            "from_id",
            "fromId",
        ),
    )
    return LazadaIMEvent(
        seller_id=seller_id,
        session_id=session_id,
        message_id=message_id,
        text=_extract_text(payload),
        sender_role=sender_role,
        from_id=from_id,
    )


def _first_text(payload: Any, keys: Iterable[str]) -> str:
    key_set = {_norm_key(key) for key in keys}
    for node in _walk_nodes(payload):
        if not isinstance(node, Mapping):
            continue
        for key, value in node.items():
            if _norm_key(str(key)) in key_set and value is not None:
                text = str(value).strip()
                if text:
                    return text
    return ""


def _extract_text(payload: Any) -> str:
    for node in _walk_nodes(payload):
        if not isinstance(node, Mapping):
            continue
        for key, value in node.items():
            normalized = _norm_key(str(key))
            if normalized in {"content", "messagecontent"}:
                text = lazada_client.parse_text_content(value)
                if text:
                    return text
            if normalized in {"txt", "text"} and value is not None:
                text = str(value).strip()
                if text:
                    return text
    return ""


def _walk_nodes(value: Any) -> Iterable[Any]:
    parsed = _maybe_json(value)
    yield parsed
    if isinstance(parsed, Mapping):
        for child in parsed.values():
            yield from _walk_nodes(child)
    elif isinstance(parsed, list):
        for child in parsed:
            yield from _walk_nodes(child)


def _maybe_json(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    stripped = value.strip()
    if not stripped or stripped[0] not in "[{":
        return value
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        return value


def _norm_key(key: str) -> str:
    return key.replace("_", "").replace("-", "").lower()


def _dedup_id(seller_id: str, message_id: str) -> str:
    return f"{seller_id}:{message_id}" if seller_id and message_id else ""


def _conv_key(seller_id: str, session_id: str) -> str:
    key = f"{seller_id}:{session_id}"
    if len(key) <= 100:
        return key
    digest = hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:32]
    return f"{seller_id}:{digest}"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


async def _handle_seller_reply(seller_id: str, session_id: str, text: str) -> None:
    conv_key = _conv_key(seller_id, session_id)
    try:
        async with session_scope() as session:
            await mark_human_reply(
                session,
                PLATFORM,
                conv_key,
                _utcnow(),
                text_=text,
                max_turns=settings.transcript_max_turns,
            )
            await cancel_pending_reply(session, PLATFORM, conv_key)
    except Exception:
        logger.exception("Cannot record Lazada seller reply key=%s", conv_key)


async def _mark_bot_sent(seller_id: str, message_ids: list[str]) -> None:
    ids = [message_id for message_id in message_ids if message_id]
    if not ids:
        return
    try:
        async with session_scope() as session:
            for message_id in ids:
                await mark_message_processed(
                    session,
                    PLATFORM,
                    f"sent:{_dedup_id(seller_id, message_id)}",
                )
    except Exception:
        logger.exception("Cannot mark Lazada bot-sent messages")


async def _send(
    seller_id: str,
    session_id: str,
    text: str,
    token: str | None,
) -> None:
    if not token or not text:
        return
    try:
        message_ids = await lazada_client.send_text_message(
            session_id=session_id,
            text=text,
            access_token=token,
        )
    except Exception:
        logger.exception("Lazada send failed seller=%s session=%s", seller_id, session_id)
        return
    await _mark_bot_sent(seller_id, message_ids)


async def _reply_simple(seller_id: str, session_id: str, message: str) -> None:
    token = await _safe_token(seller_id)
    await _send(seller_id, session_id, message, token)


async def _safe_token(seller_id: str) -> str | None:
    try:
        return await lazada_token_manager.get_access_token_for_seller(seller_id)
    except Exception:
        logger.exception("Cannot get Lazada access token seller=%s", seller_id)
        return None


async def _resolve_routing(seller_id: str):
    async with session_scope() as session:
        link = await get_lazada_shop_by_seller_id(session, seller_id)

    if link is None:
        logger.warning("Lazada seller %s is not linked", seller_id)
        return None, None, None, None

    bot = link.bot
    try:
        token = await lazada_token_manager.get_access_token_for_seller(seller_id)
    except Exception:
        logger.exception("Cannot get Lazada token seller=%s", seller_id)
        token = None

    if bot is None:
        return None, token, None, None

    api_key = None
    if bot.dify_app_api_key_enc:
        try:
            api_key = decrypt(bot.dify_app_api_key_enc)
        except Exception:
            logger.exception("Cannot decrypt Dify app key bot=%s", bot.id)
    inputs = None if api_key else bot.dify_inputs
    return bot, token, inputs, api_key


async def _crm_router_history(conv_key: str, text: str) -> list[str] | None:
    try:
        async with session_scope() as session:
            turns = await get_recent_turns(session, PLATFORM, conv_key)
            await append_customer_turn(
                session,
                PLATFORM,
                conv_key,
                text,
                _utcnow(),
                max_turns=settings.transcript_max_turns,
            )
    except Exception:
        logger.exception("CRM router history failed key=%s", conv_key)
        return None
    hist = [turn.get("text", "") for turn in turns if turn.get("role") == "customer"]
    return hist[-3:] or None


def _build_context_preamble(turns: list) -> str:
    lines = []
    for turn in turns:
        text = (turn.get("text") or "").strip()
        if not text:
            continue
        who = "Khach" if turn.get("role") == "customer" else "Nhan vien"
        lines.append(f"{who}: {text}")
    if not lines:
        return ""
    return (
        "[Boi canh - nhan vien da trao doi voi khach truoc do]\n"
        + "\n".join(lines)
        + "\n[Hay tiep noi tu nhien, dung hoi lai nhung dieu da ro o tren]\n\n"
    )


@retry(
    stop=stop_after_attempt(2),
    wait=wait_exponential(multiplier=1, max=5),
    retry=retry_if_exception_type((httpx.TimeoutException, httpx.ConnectError)),
    reraise=True,
)
async def _call_dify(
    text: str,
    session_id: str,
    conv_id: str | None,
    inputs: dict | None,
    api_key: str | None,
) -> ChatResult:
    return await native_llm_client.chat(
        user_message=text,
        user_id=f"lazada-{session_id}",
        inputs=inputs,
        conversation_id=conv_id,
        api_key=api_key,
    )


async def _send_error(
    seller_id: str,
    session_id: str,
    msg: str,
    token: str | None,
) -> None:
    await _send(seller_id, session_id, msg, token)


async def _process_message(
    seller_id: str,
    session_id: str,
    text: str,
    *,
    from_poller: bool = False,
) -> None:
    conv_key = _conv_key(seller_id, session_id)

    bot, access_token, inputs, api_key = await _resolve_routing(seller_id)
    if access_token is None:
        return

    if bot is not None and bot.status == "paused":
        logger.info("Bot %s paused; skip Lazada session=%s", bot.id, session_id)
        return

    if bot is not None:
        crm_history = None
        if settings.crm_router_llm and bot.crm_enabled:
            crm_history = await _crm_router_history(conv_key, text)
        if settings.crm_llm_enrich:
            crm_facts = await gather_crm_facts(bot, text, history=crm_history)
            if crm_facts is not None:
                await _reply_now(
                    bot,
                    access_token,
                    inputs,
                    api_key,
                    seller_id,
                    session_id,
                    conv_key,
                    text,
                    use_context=False,
                    crm_facts=crm_facts,
                )
                return
        else:
            crm_facts_tpl = await gather_crm_facts(bot, text, history=crm_history)
            if crm_facts_tpl is not None:
                await _send(seller_id, session_id, render_fallback(crm_facts_tpl), access_token)
                return

    sched = bot.reply_schedule if bot is not None else None
    if not from_poller and is_enabled(sched):
        now = _utcnow()
        if is_autonomous_now(sched, now):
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
                            session,
                            PLATFORM,
                            conv_key,
                            text,
                            now,
                            max_turns=settings.transcript_max_turns,
                        )
                except Exception:
                    logger.exception("DB error append_customer_turn key=%s", conv_key)
                logger.info("Lazada bot yields to seller key=%s", conv_key)
                return
        else:
            delay_minutes = fallback_minutes(sched)
            try:
                async with session_scope() as session:
                    await append_customer_turn(
                        session,
                        PLATFORM,
                        conv_key,
                        text,
                        now,
                        max_turns=settings.transcript_max_turns,
                    )
                    await upsert_pending_reply(
                        session,
                        platform=PLATFORM,
                        conversation_key=conv_key,
                        page_id=seller_id,
                        sender_psid=session_id,
                        trigger_text=text,
                        customer_msg_at=now,
                        due_at=now + timedelta(minutes=delay_minutes),
                    )
            except Exception:
                logger.exception("DB error enqueue pending key=%s", conv_key)
            logger.info("Scheduled Lazada delayed reply %d minutes key=%s", delay_minutes, conv_key)
            return

    await _reply_now(
        bot,
        access_token,
        inputs,
        api_key,
        seller_id,
        session_id,
        conv_key,
        text,
        use_context=from_poller or is_enabled(sched),
    )


async def _reply_now(
    bot,
    access_token,
    inputs,
    api_key,
    seller_id: str,
    session_id: str,
    conv_key: str,
    text: str,
    *,
    use_context: bool = True,
    crm_facts=None,
) -> None:
    turns: list = []
    if use_context:
        try:
            async with session_scope() as session:
                turns = await get_recent_turns(session, PLATFORM, conv_key)
        except Exception:
            logger.exception("DB error get_recent_turns key=%s", conv_key)
            turns = []

    has_agent = any(turn.get("role") == "agent" for turn in turns)
    preamble = _build_context_preamble(turns) if has_agent else ""
    query = f"{preamble}{text}" if preamble else text

    try:
        async with session_scope() as session:
            conv_id = await get_conversation_id(session, PLATFORM, conv_key)
    except Exception:
        logger.exception("DB error fetching conversation key=%s", conv_key)
        await _send_error(seller_id, session_id, DB_ERROR_MSG, access_token)
        return

    if crm_facts is not None:
        query = f"{render_facts_for_llm(crm_facts)}\n\n{query}"

    result = None
    try:
        result = await _call_dify(query, session_id, conv_id, inputs, api_key)
    except httpx.TimeoutException:
        logger.warning("Dify timeout for Lazada session=%s", session_id)
        if crm_facts is None:
            await _send_error(seller_id, session_id, TIMEOUT_MSG, access_token)
            return
    except httpx.HTTPStatusError as exc:
        logger.exception("Dify HTTP %s for Lazada session=%s", exc.response.status_code, session_id)
        if crm_facts is None:
            await _send_error(seller_id, session_id, ERROR_MSG, access_token)
            return
    except Exception:
        logger.exception("Dify unexpected error Lazada session=%s", session_id)
        if crm_facts is None:
            await _send_error(seller_id, session_id, ERROR_MSG, access_token)
            return

    if result is None:
        answer = render_fallback(crm_facts)
        new_conv_id = None
    else:
        answer = result.answer or ""
        if crm_facts is not None:
            if not answer or not numbers_ok(answer, crm_facts):
                logger.info("CRM guardrail fallback Lazada session=%s", session_id)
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

    await _send(seller_id, session_id, answer, access_token)

    if turns:
        try:
            async with session_scope() as session:
                await clear_recent_turns(session, PLATFORM, conv_key)
        except Exception:
            logger.exception("DB error clearing recent_turns key=%s", conv_key)

    if result is None:
        return
    if bot is not None and result.usage_received:
        try:
            async with session_scope() as session:
                await record_usage(
                    session,
                    bot_id=bot.id,
                    message_id=result.message_id,
                    fb_sender_id=session_id,
                    prompt_tokens=result.prompt_tokens,
                    completion_tokens=result.completion_tokens,
                    total_tokens=result.total_tokens,
                    dify_total_price=result.dify_total_price,
                    customer_id=bot.customer_id,
                )
        except Exception:
            logger.exception("Cannot record usage bot=%s", bot.id)
    elif bot is not None and not result.usage_received:
        logger.warning("Dify usage missing; skip usage log bot=%s", bot.id)
