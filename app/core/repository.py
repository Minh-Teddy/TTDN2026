"""
app/core/repository.py

Đọc/ghi DB dùng CHUNG cho cả webhook lẫn admin (nguyên tắc vàng mục 2:
mọi truy cập mapping/usage nằm ở core, không copy-paste giữa hai process).
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload


from app.core.models import (
    Bot,
    ConversationMapping,
    FanpageLink,
    HumanTakeover,
    LazadaShopLink,
    MonthlyUsage,
    OAToken,
    PendingReply,
    ProcessedMessage,
    UsageLog,
    ZaloOALink,
    ZaloUserAccount,
)

logger = logging.getLogger(__name__)

def current_period() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


# ===== Conversation mapping =====

async def get_conversation_id(
    session: AsyncSession, platform: str, user_id: str
) -> str | None:
    stmt = select(ConversationMapping.dify_conversation_id).where(
        ConversationMapping.platform == platform,
        ConversationMapping.platform_user_id == user_id,
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def save_conversation_id(
    session: AsyncSession,
    platform: str,
    user_id: str,
    conversation_id: str,
) -> None:
    existing = await session.get(
        ConversationMapping, {"platform": platform, "platform_user_id": user_id}
    )
    if existing:
        existing.dify_conversation_id = conversation_id
    else:
        session.add(
            ConversationMapping(
                platform=platform,
                platform_user_id=user_id,
                dify_conversation_id=conversation_id,
            )
        )
    await session.commit()


async def delete_conversation_mapping(
    session: AsyncSession, platform: str, user_id: str
) -> None:
    stmt = delete(ConversationMapping).where(
        ConversationMapping.platform == platform,
        ConversationMapping.platform_user_id == user_id,
    )
    await session.execute(stmt)
    await session.commit()


# ===== OA tokens =====

async def get_oa_token(session: AsyncSession, platform: str) -> OAToken | None:
    return await session.get(OAToken, platform)


async def upsert_oa_token(
    session: AsyncSession,
    platform: str,
    access_token: str,
    refresh_token: str,
    expires_at: datetime,
) -> None:
    existing = await session.get(OAToken, platform)
    if existing:
        existing.access_token = access_token
        existing.refresh_token = refresh_token
        existing.expires_at = expires_at
    else:
        session.add(
            OAToken(
                platform=platform,
                access_token=access_token,
                refresh_token=refresh_token,
                expires_at=expires_at,
            )
        )
    await session.commit()


# ===== Idempotency =====

async def is_message_processed(
    session: AsyncSession, platform: str, message_id: str
) -> bool:
    existing = await session.get(
        ProcessedMessage, {"platform": platform, "message_id": message_id}
    )
    return existing is not None


async def mark_message_processed(
    session: AsyncSession, platform: str, message_id: str
) -> None:
    session.add(ProcessedMessage(platform=platform, message_id=message_id))
    try:
        await session.commit()
    except Exception:
        await session.rollback()


# ===== Fanpage routing (multi-tenant) =====

async def get_fanpage_by_page_id(
    session: AsyncSession, fb_page_id: str
) -> FanpageLink | None:
    """Tra cứu Fanpage kèm Bot và Customer để route tin nhắn."""
    stmt = (
        select(FanpageLink)
        .options(
            joinedload(FanpageLink.bot)
            .joinedload(Bot.customer)
            .joinedload(Customer.plan)
        )
        .where(FanpageLink.fb_page_id == fb_page_id)
    )
    return (await session.execute(stmt)).scalar_one_or_none()





async def get_zalo_oa_by_id(
    session: AsyncSession, oa_id: str
) -> ZaloOALink | None:
    """Tra cứu Zalo OA kèm Bot và Customer để route tin nhắn."""
    stmt = (
        select(ZaloOALink)
        .options(
            joinedload(ZaloOALink.bot)
            .joinedload(Bot.customer)
            .joinedload(Customer.plan)
        )
        .where(ZaloOALink.oa_id == oa_id)
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def get_zalo_oa_plain(session: AsyncSession, oa_id: str) -> ZaloOALink | None:
    """Bản nhẹ (không join) cho token manager — chỉ cần token + hạn."""
    stmt = select(ZaloOALink).where(ZaloOALink.oa_id == oa_id)
    return (await session.execute(stmt)).scalar_one_or_none()


async def list_zalo_oas(session: AsyncSession) -> list[ZaloOALink]:
    """Tất cả OA đã nối — dùng cho vòng refresh token nền."""
    return list((await session.execute(select(ZaloOALink))).scalars().all())


async def update_zalo_oa_token(
    session: AsyncSession,
    link_id: uuid.UUID,
    access_token_enc: str,
    refresh_token_enc: str,
    token_expires_at: datetime,
) -> None:
    """Ghi lại token mới (đã mã hoá) sau khi refresh cho 1 OA."""
    link = await session.get(ZaloOALink, link_id)
    if link is None:
        return
    link.access_token_enc = access_token_enc
    link.refresh_token_enc = refresh_token_enc
    link.token_expires_at = token_expires_at
    await session.commit()


# ===== Lazada routing/token links =====

async def get_lazada_shop_by_seller_id(
    session: AsyncSession, seller_id: str
) -> LazadaShopLink | None:
    """Lookup Lazada seller link with Bot + Customer + Plan loaded."""
    stmt = (
        select(LazadaShopLink)
        .options(
            joinedload(LazadaShopLink.bot)
            .joinedload(Bot.customer)
            .joinedload(Customer.plan)
        )
        .where(LazadaShopLink.seller_id == seller_id)
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def get_lazada_shop_plain(
    session: AsyncSession, seller_id: str
) -> LazadaShopLink | None:
    """Lightweight Lazada link for token refresh."""
    stmt = select(LazadaShopLink).where(LazadaShopLink.seller_id == seller_id)
    return (await session.execute(stmt)).scalar_one_or_none()


async def list_lazada_shops(session: AsyncSession) -> list[LazadaShopLink]:
    """All connected Lazada seller links for the token refresh loop."""
    stmt = select(LazadaShopLink).where(LazadaShopLink.status == "connected")
    return list((await session.execute(stmt)).scalars().all())


async def update_lazada_shop_token(
    session: AsyncSession,
    link_id: uuid.UUID,
    access_token_enc: str,
    refresh_token_enc: str,
    token_expires_at: datetime,
    refresh_token_expires_at: datetime | None,
) -> None:
    """Persist a refreshed Lazada token pair."""
    link = await session.get(LazadaShopLink, link_id)
    if link is None:
        return
    link.access_token_enc = access_token_enc
    link.refresh_token_enc = refresh_token_enc
    link.token_expires_at = token_expires_at
    link.refresh_token_expires_at = refresh_token_expires_at
    link.status = "connected"
    link.last_error = None
    await session.commit()


async def mark_lazada_shop_error(
    session: AsyncSession,
    link_id: uuid.UUID,
    message: str,
    *,
    status: str = "error",
) -> None:
    """Store Lazada token/link error without exposing secrets."""
    link = await session.get(LazadaShopLink, link_id)
    if link is None:
        return
    link.status = status
    link.last_error = message[:1000]
    await session.commit()


# ===== Zalo User (tài khoản cá nhân — non-official) =====

async def get_zalo_user_by_account_id(
    session: AsyncSession, account_id: str
) -> ZaloUserAccount | None:
    """Tra tài khoản Zalo User kèm Bot và Customer để route tin nhắn."""
    stmt = (
        select(ZaloUserAccount)
        .options(
            joinedload(ZaloUserAccount.bot)
            .joinedload(Bot.customer)
            .joinedload(Customer.plan)
        )
        .where(ZaloUserAccount.account_id == account_id)
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def get_zalo_user_plain(
    session: AsyncSession, account_id: str
) -> ZaloUserAccount | None:
    """Bản nhẹ (không join) — chỉ cần credential/status."""
    stmt = select(ZaloUserAccount).where(ZaloUserAccount.account_id == account_id)
    return (await session.execute(stmt)).scalar_one_or_none()


async def list_active_zalo_user_accounts(
    session: AsyncSession,
) -> list[ZaloUserAccount]:
    """TK còn phiên sống — Gateway nạp lại khi khởi động / Session Keeper giám sát."""
    stmt = select(ZaloUserAccount).where(ZaloUserAccount.status == "active")
    return list((await session.execute(stmt)).scalars().all())


async def upsert_zalo_user_account(
    session: AsyncSession,
    *,
    bot_id: uuid.UUID,
    account_id: str,
    credential_enc: str,
    display_name: str | None = None,
    phone: str | None = None,
) -> ZaloUserAccount:
    """Sau khi quét QR thành công: tạo mới hoặc cập nhật (nối lại) TK Zalo User.

    account_id là unique -> nếu đã tồn tại thì ghi đè credential + set active.
    """
    acc = await get_zalo_user_plain(session, account_id)
    if acc is None:
        acc = ZaloUserAccount(bot_id=bot_id, account_id=account_id)
        session.add(acc)
    acc.bot_id = bot_id
    acc.credential_enc = credential_enc
    if display_name is not None:
        acc.display_name = display_name
    if phone is not None:
        acc.phone = phone
    acc.status = "active"
    acc.last_active_at = datetime.now(timezone.utc)
    await session.commit()
    await session.refresh(acc)
    return acc


async def update_zalo_user_status(
    session: AsyncSession,
    account_id: str,
    status: str,
    *,
    touch: bool = False,
) -> None:
    """Đổi trạng thái TK (vd. 'expired' khi mất phiên, 'active' khi WS lên lại).

    touch=True -> cập nhật last_active_at = now (đánh dấu vừa hoạt động).
    """
    acc = await get_zalo_user_plain(session, account_id)
    if acc is None:
        return
    acc.status = status
    if touch:
        acc.last_active_at = datetime.now(timezone.utc)
    await session.commit()


async def get_month_tokens(
    session: AsyncSession, customer_id: uuid.UUID, period: str | None = None
) -> tuple[int, int]:
    """(total_tokens, chat_count) khách đã dùng trong tháng (đọc bộ đếm monthly_usage — nhanh)."""
    period = period or current_period()
    row = await session.get(MonthlyUsage, {"customer_id": customer_id, "period": period})
    if row is None:
        return 0, 0
    return int(row.total_tokens), int(row.chat_count)


# ===== Usage logging (tính tiền theo token) =====

async def record_usage(
    session: AsyncSession,
    *,
    bot_id: uuid.UUID,
    message_id: str | None,
    fb_sender_id: str | None,
    prompt_tokens: int,
    completion_tokens: int,
    total_tokens: int,
    dify_total_price: str | float | Decimal | None = None,
    customer_id: uuid.UUID | None = None,
) -> bool:
    """
    Ghi 1 dòng usage_logs + CỘNG DỒN bộ đếm monthly_usage (theo khách/tháng).

    Cả hai trong 1 transaction: retry cùng message_id -> IntegrityError -> rollback
    cả hai (không đếm trùng) và trả False. customer_id=None -> chỉ ghi usage_logs.
    """
    price: Decimal | None = None
    if dify_total_price is not None:
        try:
            price = Decimal(str(dify_total_price))
        except Exception:
            price = None

    session.add(
        UsageLog(
            bot_id=bot_id,
            message_id=message_id,
            fb_sender_id=fb_sender_id,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            dify_total_price=price,
        )
    )

    if customer_id is not None:
        period = current_period()
        stmt = pg_insert(MonthlyUsage).values(
            customer_id=customer_id,
            period=period,
            total_tokens=total_tokens,
            chat_count=1,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=["customer_id", "period"],
            set_={
                "total_tokens": MonthlyUsage.total_tokens + total_tokens,
                "chat_count": MonthlyUsage.chat_count + 1,
                "updated_at": func.now(),
            },
        ).returning(MonthlyUsage.chat_count)
        await session.execute(stmt)

    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        logger.info("usage_logs đã có message_id=%s, bỏ qua ghi trùng", message_id)
        return False
    return True


# ===== Giờ hoạt động bot: người-trực (echo) + buffer transcript (Hybrid) =====

async def _upsert_turn(
    session: AsyncSession,
    platform: str,
    key: str,
    *,
    role: str,                 # "customer" | "agent"
    text_: str | None,
    at: datetime,
    max_turns: int,
    set_human_at: datetime | None = None,
) -> None:
    """Upsert human_takeover + append 1 lượt vào recent_turns (cap max_turns)."""
    row = await session.get(
        HumanTakeover, {"platform": platform, "conversation_key": key}
    )
    turn = {"role": role, "text": (text_ or "")[:1000], "at": at.isoformat()}
    if row is None:
        session.add(
            HumanTakeover(
                platform=platform,
                conversation_key=key,
                human_last_reply_at=set_human_at,
                recent_turns=[turn],
            )
        )
    else:
        existing = list(row.recent_turns or [])
        # Dedup: bỏ qua nếu lượt cuối trùng hệt (cùng role + text) — tránh nhân đôi khi
        # nhiều nhánh cùng ghi 1 tin (vd router-path ghi lịch sử rồi nhánh lịch ghi lại).
        is_dup = bool(existing) and existing[-1].get("role") == role and existing[-1].get("text") == turn["text"]
        if not is_dup:
            row.recent_turns = (existing + [turn])[-max_turns:]
        if set_human_at is not None:
            row.human_last_reply_at = set_human_at
    await session.commit()


async def mark_human_reply(
    session: AsyncSession,
    platform: str,
    key: str,
    ts: datetime,
    text_: str | None = None,
    max_turns: int = 8,
) -> None:
    """Ghi mốc người-trực trả lời gần nhất + lưu nội dung (để nạp lại context)."""
    await _upsert_turn(
        session, platform, key,
        role="agent", text_=text_, at=ts, max_turns=max_turns, set_human_at=ts,
    )


async def get_human_last_reply(
    session: AsyncSession, platform: str, key: str
) -> datetime | None:
    row = await session.get(
        HumanTakeover, {"platform": platform, "conversation_key": key}
    )
    return row.human_last_reply_at if row else None


async def append_customer_turn(
    session: AsyncSession,
    platform: str,
    key: str,
    text_: str,
    at: datetime,
    max_turns: int = 8,
) -> None:
    """Đệm tin khách ở chế độ dự phòng (autonomous Dify đã tự nhớ nên không gọi ở đó)."""
    await _upsert_turn(
        session, platform, key,
        role="customer", text_=text_, at=at, max_turns=max_turns,
    )


async def get_recent_turns(
    session: AsyncSession, platform: str, key: str
) -> list:
    row = await session.get(
        HumanTakeover, {"platform": platform, "conversation_key": key}
    )
    return list(row.recent_turns or []) if row else []


async def clear_recent_turns(
    session: AsyncSession, platform: str, key: str
) -> None:
    row = await session.get(
        HumanTakeover, {"platform": platform, "conversation_key": key}
    )
    if row is not None and row.recent_turns:
        row.recent_turns = []
        await session.commit()


async def clear_conversation_runtime(
    session: AsyncSession, platform: str, key: str
) -> None:
    """/reset: xoá mốc người-trực + buffer + huỷ job đang chờ (về trạng thái sạch)."""
    await session.execute(
        delete(HumanTakeover).where(
            HumanTakeover.platform == platform,
            HumanTakeover.conversation_key == key,
        )
    )
    await session.execute(
        update(PendingReply)
        .where(
            PendingReply.platform == platform,
            PendingReply.conversation_key == key,
            PendingReply.status == "pending",
        )
        .values(status="cancelled", updated_at=func.now())
    )
    await session.commit()


# ===== Giờ hoạt động bot: hàng đợi trả lời hẹn-giờ (pending_replies) =====

async def upsert_pending_reply(
    session: AsyncSession,
    *,
    platform: str,
    conversation_key: str,
    page_id: str,
    sender_psid: str,
    trigger_text: str,
    customer_msg_at: datetime,
    due_at: datetime,
) -> None:
    """Tạo / gia hạn (debounce) job chờ. Nếu đã có job 'pending' cho hội thoại ->
    GỘP tin (nối xuống dòng) + dời due_at (theo unique partial index status='pending')."""
    stmt = pg_insert(PendingReply).values(
        platform=platform,
        conversation_key=conversation_key,
        page_id=page_id,
        sender_psid=sender_psid,
        trigger_text=trigger_text,
        customer_msg_at=customer_msg_at,
        due_at=due_at,
        status="pending",
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=["platform", "conversation_key"],
        index_where=text("status = 'pending'"),
        set_={
            "trigger_text": func.concat(
                PendingReply.trigger_text, "\n", stmt.excluded.trigger_text
            ),
            "customer_msg_at": stmt.excluded.customer_msg_at,
            "due_at": stmt.excluded.due_at,
            "updated_at": func.now(),
        },
    )
    await session.execute(stmt)
    await session.commit()


async def cancel_pending_reply(
    session: AsyncSession, platform: str, key: str
) -> None:
    """QTV vừa trả lời -> huỷ job chờ của hội thoại (bot không chen ngang)."""
    await session.execute(
        update(PendingReply)
        .where(
            PendingReply.platform == platform,
            PendingReply.conversation_key == key,
            PendingReply.status == "pending",
        )
        .values(status="cancelled", updated_at=func.now())
    )
    await session.commit()


async def claim_due_replies(
    session: AsyncSession, now: datetime, limit: int = 20
) -> list[dict]:
    """Lấy & khoá (SKIP LOCKED) các job tới hạn -> đánh dấu 'processing'.

    Trả list dict (không giữ ORM object qua nhiều session). An toàn nhiều worker.
    """
    stmt = (
        select(PendingReply)
        .where(PendingReply.status == "pending", PendingReply.due_at <= now)
        .order_by(PendingReply.due_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    rows = (await session.execute(stmt)).scalars().all()
    claimed: list[dict] = []
    for r in rows:
        r.status = "processing"
        r.claimed_at = now
        r.attempts += 1
        claimed.append(
            {
                "id": r.id,
                "platform": r.platform,
                "conversation_key": r.conversation_key,
                "page_id": r.page_id,
                "sender_psid": r.sender_psid,
                "trigger_text": r.trigger_text,
                "customer_msg_at": r.customer_msg_at,
                "attempts": r.attempts,
            }
        )
    await session.commit()
    return claimed


async def finish_pending_reply(
    session: AsyncSession, pending_id: int, status: str
) -> None:
    """Đặt trạng thái cuối cho 1 job: sent | cancelled | skipped | failed | pending (retry)."""
    await session.execute(
        update(PendingReply)
        .where(PendingReply.id == pending_id)
        .values(status=status, updated_at=func.now())
    )
    await session.commit()


async def reset_stuck_processing(
    session: AsyncSession, older_than: datetime
) -> int:
    """Reaper: job 'processing' bị kẹt (worker chết) quá lâu -> đưa về 'pending'."""
    result = await session.execute(
        update(PendingReply)
        .where(
            PendingReply.status == "processing",
            PendingReply.claimed_at < older_than,
        )
        .values(status="pending", updated_at=func.now())
    )
    await session.commit()
    return result.rowcount or 0
