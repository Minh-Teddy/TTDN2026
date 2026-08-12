"""
app/admin/routes/notifications.py — Chuông thông báo (AppLayout): khách xem +
đánh dấu đã đọc cảnh báo hạn mức tin nhắn (70/85/95/100%, tạo trong record_usage()).
"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin import notification_bus
from app.admin.deps import get_current_customer, get_db
from app.core.models import Customer, CustomerNotification
from app.shared_schemas import MarkReadOut, NotificationOut, UnreadCountOut

router = APIRouter(prefix="/notifications", tags=["notifications"])

_SSE_HEARTBEAT_SEC = 25


@router.get("", response_model=list[NotificationOut])
async def list_notifications(
    limit: int = 20,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    rows = (
        await session.execute(
            select(CustomerNotification)
            .where(CustomerNotification.customer_id == customer.id)
            .order_by(CustomerNotification.created_at.desc())
            .limit(min(limit, 100))
        )
    ).scalars().all()
    return list(rows)


@router.get("/unread-count", response_model=UnreadCountOut)
async def unread_count(
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    count = (
        await session.execute(
            select(func.count()).where(
                CustomerNotification.customer_id == customer.id,
                CustomerNotification.is_read.is_(False),
            ).select_from(CustomerNotification)
        )
    ).scalar_one()
    return UnreadCountOut(count=int(count))


@router.get("/stream")
async def stream_notifications(
    request: Request,
    customer: Customer = Depends(get_current_customer),
):
    """SSE: đẩy notification mới ngay khi có, thay vì FE phải poll.

    `customer` chỉ dùng để lấy customer_id lúc mở kết nối — dependency get_db
    bên trong get_current_customer đóng session NGAY sau khi hàm này được gọi
    (FastAPI đóng AsyncExitStack của dependency trước khi bắt đầu stream body),
    nên KHÔNG giữ 1 DB connection suốt vòng đời kết nối SSE (có thể kéo dài
    hàng giờ) — an toàn cho connection pool dù nhiều tab mở cùng lúc.
    """
    customer_id = customer.id
    queue = notification_bus.subscribe(customer_id)

    async def event_generator():
        try:
            while True:
                if await request.is_disconnected():
                    break
                try:
                    payload = await asyncio.wait_for(queue.get(), timeout=_SSE_HEARTBEAT_SEC)
                    yield f"data: {payload}\n\n"
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            notification_bus.unsubscribe(customer_id, queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/read-all", response_model=MarkReadOut)
async def mark_all_read(
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    result = await session.execute(
        update(CustomerNotification)
        .where(
            CustomerNotification.customer_id == customer.id,
            CustomerNotification.is_read.is_(False),
        )
        .values(is_read=True)
    )
    await session.commit()
    return MarkReadOut(updated=result.rowcount or 0)
