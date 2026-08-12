"""
app/services/deferred_reply.py

Poller xử lý hàng đợi `pending_replies` (chế độ dự phòng — giờ hoạt động bot).
Xem KE_HOACH_GIO_HOAT_DONG_BOT.md §6.5.

Chạy như 1 vòng lặp nền trong lifespan của webhook (giống token_refresh_loop của Zalo).
An toàn nhiều worker nhờ claim bằng `FOR UPDATE SKIP LOCKED` (xem repository.claim_due_replies).

Mỗi lượt:
  1. Reaper: job 'processing' kẹt quá lâu (worker chết) -> đưa về 'pending'.
  2. Claim các job tới hạn (due_at <= now) -> 'processing'.
  3. Mỗi job:
     - quá hạn cửa sổ (customer_msg_at quá cũ) -> 'skipped' (khách đã đi).
     - QTV đã trả lời sau tin khách -> 'cancelled' (bot không chen ngang, 0 token).
     - còn lại -> gọi _process_message(from_poller=True) -> 'sent'; lỗi -> retry/'failed'.
"""

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from app.core.config import settings
from app.core.database import session_scope
from app.core.repository import (
    claim_due_replies,
    finish_pending_reply,
    get_human_last_reply,
    reset_stuck_processing,
)

logger = logging.getLogger(__name__)

_CLAIM_BATCH = 20


async def _dispatch_process(job: dict) -> None:
    """Gọi đúng _process_message theo nền tảng của job (lazy import tránh vòng)."""
    platform = job["platform"]
    if platform == "facebook":
        from app.webhook.facebook import _process_message
        await _process_message(
            job["page_id"], job["sender_psid"], job["trigger_text"], from_poller=True
        )
    elif platform == "zalo_oa":
        from app.webhook.zalo import _process_message
        await _process_message(
            oa_id=job["page_id"], user_id=job["sender_psid"],
            text=job["trigger_text"], from_poller=True,
        )
    elif platform == "lazada":
        from app.webhook.lazada import _process_message
        await _process_message(
            seller_id=job["page_id"],
            session_id=job["sender_psid"],
            text=job["trigger_text"],
            from_poller=True,
        )
    else:
        raise ValueError(f"Nền tảng không hỗ trợ poller: {platform!r}")


async def _finish(pending_id: int, status: str) -> None:
    try:
        async with session_scope() as session:
            await finish_pending_reply(session, pending_id, status)
    except Exception:
        logger.exception("finish_pending_reply thất bại id=%s status=%s", pending_id, status)


async def _handle_job(job: dict, now: datetime) -> None:
    pending_id = job["id"]
    key = job["conversation_key"]
    platform = job["platform"]

    # 1. Quá hạn cửa sổ -> bỏ (khách đã đi; tránh trả lời muộn vô duyên).
    if now - job["customer_msg_at"] > timedelta(minutes=settings.deferred_max_age_minutes):
        logger.info("Job %s quá hạn (%d phút) -> skipped", pending_id, settings.deferred_max_age_minutes)
        await _finish(pending_id, "skipped")
        return

    # 2. QTV đã trả lời SAU tin khách -> huỷ (bot không chen ngang).
    try:
        async with session_scope() as session:
            last = await get_human_last_reply(session, platform, key)
    except Exception:
        logger.exception("get_human_last_reply lỗi key=%s", key)
        last = None
    if last is not None and last >= job["customer_msg_at"]:
        logger.info("Job %s: QTV đã trả lời -> cancelled (0 token)", pending_id)
        await _finish(pending_id, "cancelled")
        return

    # 3. QTV vẫn im -> bot trả lời (nạp lại context trong _reply_now nếu cần).
    try:
        await _dispatch_process(job)
        await _finish(pending_id, "sent")
    except Exception:
        logger.exception("Job %s xử lý lỗi", pending_id)
        status = "failed" if job["attempts"] >= settings.deferred_max_attempts else "pending"
        await _finish(pending_id, status)


async def _process_due_once() -> None:
    now = datetime.now(timezone.utc)

    # Reaper: gỡ job processing bị kẹt (worker chết giữa chừng).
    try:
        async with session_scope() as session:
            stuck = await reset_stuck_processing(
                session, now - timedelta(minutes=settings.deferred_stuck_minutes)
            )
        if stuck:
            logger.info("Reaper: %d job 'processing' kẹt -> 'pending'", stuck)
    except Exception:
        logger.exception("reset_stuck_processing thất bại")

    # Claim các job tới hạn (an toàn nhiều worker nhờ SKIP LOCKED).
    try:
        async with session_scope() as session:
            claimed = await claim_due_replies(session, now, limit=_CLAIM_BATCH)
    except Exception:
        logger.exception("claim_due_replies thất bại")
        return

    for job in claimed:
        await _handle_job(job, now)


async def deferred_reply_loop(interval_seconds: int | None = None) -> None:
    """Vòng lặp nền: định kỳ xử lý hàng đợi trả lời hẹn-giờ."""
    interval = interval_seconds or settings.deferred_poll_interval_sec
    logger.info("Deferred reply loop started (interval=%ds)", interval)
    while True:
        try:
            await _process_due_once()
        except Exception:
            logger.exception("deferred_reply_loop iteration failed")
        await asyncio.sleep(interval)
