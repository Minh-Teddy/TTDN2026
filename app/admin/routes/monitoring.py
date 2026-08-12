"""
app/admin/routes/monitoring.py — dashboard token theo shop (mục 8 kế hoạch).

Query thẳng PostgreSQL từ usage_logs (đủ nhanh ở quy mô 10-50 khách).
- /monitoring/me            : khách xem token/tiền của chính mình (tháng này).
- /monitoring/bots/{bot_id} : chi tiết 1 bot (khách chỉ xem bot của mình).
- /monitoring/overview      : tổng quan toàn hệ thống (CHỈ admin).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.deps import get_current_customer, get_db, require_admin
from app.core.models import Bot, Customer, UsageLog
from app.shared_schemas import (
    AdminDashboardOut,
    BotUsageDetail,
    BotUsageRow,
    DashboardKpiOut,
    OverviewOut,
)

router = APIRouter(prefix="/monitoring", tags=["monitoring"])


def _month_start_and_label() -> tuple[datetime, str]:
    now = datetime.now(timezone.utc)
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return start, now.strftime("%Y-%m")


async def _aggregate(
    session: AsyncSession,
    month_start: datetime,
    bot_ids: list[uuid.UUID] | None = None,
) -> dict[uuid.UUID, dict]:
    """Gom (total_tokens, chat_count, dify_cost) theo bot_id trong tháng."""
    stmt = (
        select(
            UsageLog.bot_id,
            func.coalesce(func.sum(UsageLog.total_tokens), 0).label("tokens"),
            func.count(UsageLog.id).label("chats"),
            func.coalesce(func.sum(UsageLog.dify_total_price), 0).label("cost"),
        )
        .where(UsageLog.created_at >= month_start)
        .group_by(UsageLog.bot_id)
    )
    if bot_ids is not None:
        if not bot_ids:
            return {}
        stmt = stmt.where(UsageLog.bot_id.in_(bot_ids))

    rows = (await session.execute(stmt)).all()
    return {
        r.bot_id: {
            "tokens": int(r.tokens or 0),
            "chats": int(r.chats or 0),
            "cost": float(r.cost or 0),
        }
        for r in rows
    }


async def _conversations_and_users(
    session: AsyncSession,
    month_start: datetime,
    bot_ids: list[uuid.UUID],
) -> tuple[int, int]:
    """(số hội thoại, số người dùng) trong tháng.

    - người dùng = số fb_sender_id khác nhau (bỏ NULL).
    - hội thoại  = số cặp (bot, người dùng) khác nhau — mỗi người chat 1 bot = 1 hội thoại.
    """
    if not bot_ids:
        return 0, 0
    base = (
        UsageLog.created_at >= month_start,
        UsageLog.bot_id.in_(bot_ids),
        UsageLog.fb_sender_id.is_not(None),
    )
    users = (
        await session.execute(
            select(func.count(func.distinct(UsageLog.fb_sender_id))).where(*base)
        )
    ).scalar() or 0
    conv_subq = (
        select(UsageLog.bot_id, UsageLog.fb_sender_id)
        .where(*base)
        .distinct()
        .subquery()
    )
    conversations = (
        await session.execute(select(func.count()).select_from(conv_subq))
    ).scalar() or 0
    return int(conversations), int(users)


@router.get("/me", response_model=OverviewOut)
async def my_usage(
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    month_start, period = _month_start_and_label()

    bots = (
        await session.execute(
            select(Bot.id, Bot.name).where(Bot.customer_id == customer.id)
        )
    ).all()
    bot_ids = [b.id for b in bots]
    names = {b.id: b.name for b in bots}

    agg = await _aggregate(session, month_start, bot_ids)

    rows: list[BotUsageRow] = []
    total_tokens = total_chats = 0
    total_cost = 0.0
    for bid in bot_ids:
        a = agg.get(bid, {"tokens": 0, "chats": 0, "cost": 0.0})
        total_tokens += a["tokens"]
        total_chats += a["chats"]
        total_cost += a["cost"]
        rows.append(
            BotUsageRow(
                bot_id=bid,
                bot_name=names.get(bid),
                total_tokens=a["tokens"],
                chat_count=a["chats"],
                dify_cost=round(a["cost"], 7) or None,
            )
        )
    rows.sort(key=lambda r: r.total_tokens, reverse=True)

    conversations, users = await _conversations_and_users(session, month_start, bot_ids)

    return OverviewOut(
        period=period,
        total_tokens=total_tokens,
        total_chats=total_chats,
        total_conversations=conversations,
        total_users=users,
        total_dify_cost=round(total_cost, 7) or None,
        bots=rows,
    )


@router.get("/bots/{bot_id}", response_model=BotUsageDetail)
async def bot_usage(
    bot_id: uuid.UUID,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    bot = await session.get(Bot, bot_id)
    if bot is None or (bot.customer_id != customer.id and not customer.is_admin):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bot không tồn tại")

    month_start, period = _month_start_and_label()
    agg = await _aggregate(session, month_start, [bot_id])
    a = agg.get(bot_id, {"tokens": 0, "chats": 0, "cost": 0.0})

    return BotUsageDetail(
        bot_id=bot_id,
        bot_name=bot.name,
        period=period,
        total_tokens=a["tokens"],
        chat_count=a["chats"],
        dify_cost=round(a["cost"], 7) or None,
    )


@router.get("/overview", response_model=OverviewOut)
async def system_overview(
    _: Customer = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
):
    month_start, period = _month_start_and_label()
    agg = await _aggregate(session, month_start, bot_ids=None)

    name_rows = (
        await session.execute(
            select(Bot.id, Bot.name).where(Bot.id.in_(list(agg.keys())))
        )
    ).all() if agg else []
    names = {r.id: r.name for r in name_rows}

    rows: list[BotUsageRow] = []
    total_tokens = total_chats = 0
    total_cost = 0.0
    for bid, a in agg.items():
        total_tokens += a["tokens"]
        total_chats += a["chats"]
        total_cost += a["cost"]
        rows.append(
            BotUsageRow(
                bot_id=bid,
                bot_name=names.get(bid),
                total_tokens=a["tokens"],
                chat_count=a["chats"],
                dify_cost=round(a["cost"], 7) or None,
            )
        )
    rows.sort(key=lambda r: r.total_tokens, reverse=True)

    return OverviewOut(
        period=period,
        total_tokens=total_tokens,
        total_chats=total_chats,
        total_dify_cost=round(total_cost, 7) or None,
        bots=rows,
    )


@router.get("/dashboard", response_model=AdminDashboardOut)
async def admin_dashboard(
    _: Customer = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
):
    """Dashboard admin: KPI tổng toàn hệ thống."""
    total_customers = (
        await session.execute(
            select(func.count(Customer.id)).where(Customer.is_admin == False)  # noqa: E712
        )
    ).scalar_one()
    total_bots = (await session.execute(select(func.count(Bot.id)))).scalar_one()
    total_conversations = (
        await session.execute(select(func.count(UsageLog.id)))
    ).scalar_one()
    total_tokens = (
        await session.execute(
            select(func.coalesce(func.sum(UsageLog.total_tokens), 0))
        )
    ).scalar_one()

    return AdminDashboardOut(
        overview=DashboardKpiOut(
            total_customers=int(total_customers or 0),
            total_bots=int(total_bots or 0),
            total_conversations=int(total_conversations or 0),
            total_tokens=int(total_tokens or 0),
        ),
    )
