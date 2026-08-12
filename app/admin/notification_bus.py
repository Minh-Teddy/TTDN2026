"""
app/admin/notification_bus.py — Bus real-time cho chuông thông báo (SSE).

Nhận NOTIFY Postgres (channel app.core.realtime.NOTIFICATION_CHANNEL, được
bắn trong CÙNG transaction ghi CustomerNotification — xem
app.core.repository._create_usage_warnings_if_crossed) và forward tới các kết
nối SSE đang mở (endpoint GET /notifications/stream) của đúng customer đó.

Bắt buộc đi qua Postgres LISTEN/NOTIFY (không phải biến in-memory) vì:
- Notification được TẠO ở process webhook (port 8001), còn client SSE kết
  nối vào process admin (port 8002) — hai process khác bộ nhớ hoàn toàn.
- Admin cũng chạy nhiều worker (uvicorn --workers 2); mỗi worker tự mở 1
  connection LISTEN riêng và chỉ forward cho client đang gắn vào worker đó
  (registry `_subscribers` là in-memory, KHÔNG share giữa các worker).
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid

import asyncpg

from app.core.config import settings
from app.core.realtime import NOTIFICATION_CHANNEL

logger = logging.getLogger(__name__)

_subscribers: dict[uuid.UUID, set[asyncio.Queue]] = {}


def subscribe(customer_id: uuid.UUID) -> asyncio.Queue:
    """Đăng ký 1 kết nối SSE mới. maxsize nhỏ: khách chỉ cần biết "có cái mới"
    để gọi lại REST list/unread-count, không cần buffer dài nếu client chậm."""
    queue: asyncio.Queue = asyncio.Queue(maxsize=20)
    _subscribers.setdefault(customer_id, set()).add(queue)
    return queue


def unsubscribe(customer_id: uuid.UUID, queue: asyncio.Queue) -> None:
    queues = _subscribers.get(customer_id)
    if not queues:
        return
    queues.discard(queue)
    if not queues:
        _subscribers.pop(customer_id, None)


def _on_notify(_conn, _pid, _channel: str, payload: str) -> None:
    try:
        data = json.loads(payload)
        customer_id = uuid.UUID(data["customer_id"])
    except (KeyError, ValueError, TypeError, json.JSONDecodeError):
        logger.warning("notification_bus: NOTIFY payload không hợp lệ: %r", payload)
        return
    for queue in _subscribers.get(customer_id, ()):
        if queue.full():
            # Client đứng hình/rất chậm -> bỏ event mới thay vì chặn callback
            # (callback này chạy trong vòng LISTEN dùng chung cho MỌI khách).
            logger.warning("notification_bus: queue đầy, bỏ event customer_id=%s", customer_id)
            continue
        queue.put_nowait(payload)


def _asyncpg_dsn() -> str:
    """asyncpg.connect() cần DSN thuần postgresql://, không nhận driver suffix
    +asyncpg mà SQLAlchemy dùng trong settings.database_url."""
    return settings.database_url.replace("postgresql+asyncpg://", "postgresql://", 1)


async def listen_loop() -> None:
    """Vòng nền (1 task/worker process): giữ 1 connection asyncpg riêng NGOÀI
    pool SQLAlchemy để LISTEN, tự kết nối lại nếu rớt kết nối."""
    backoff = 1
    while True:
        conn: asyncpg.Connection | None = None
        try:
            conn = await asyncpg.connect(_asyncpg_dsn())
            await conn.add_listener(NOTIFICATION_CHANNEL, _on_notify)
            logger.info("notification_bus: đang LISTEN channel=%s", NOTIFICATION_CHANNEL)
            backoff = 1
            while not conn.is_closed():
                await asyncio.sleep(30)
            raise ConnectionError("asyncpg LISTEN connection đã đóng")
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning(
                "notification_bus: mất kết nối LISTEN, thử lại sau %ss", backoff, exc_info=True
            )
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 30)
        finally:
            if conn is not None and not conn.is_closed():
                await conn.close()
