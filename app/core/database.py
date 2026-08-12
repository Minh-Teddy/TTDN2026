import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.core.config import settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    """Base chung cho TẤT CẢ models (multi-tenant + legacy webhook).

    Mọi bảng phải kế thừa Base này để cùng một `metadata` -> Alembic và
    create_all nhìn thấy đầy đủ schema.
    """


engine = create_async_engine(
    settings.database_url,
    echo=False,
    pool_pre_ping=True,
    pool_size=10,
    max_overflow=20,
)

SessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


async def init_db() -> None:
    """Tạo bảng cho môi trường dev. Production dùng `alembic upgrade head`
    và đặt AUTO_CREATE_TABLES=false."""
    from app.core import models  # noqa: F401 - đăng ký models vào metadata

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    logger.info("Database initialized (create_all)")


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency."""
    async with SessionLocal() as session:
        yield session


@asynccontextmanager
async def session_scope() -> AsyncIterator[AsyncSession]:
    """Dùng ngoài request (background task, loop)."""
    async with SessionLocal() as session:
        yield session
