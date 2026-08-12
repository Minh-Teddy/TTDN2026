"""
app/admin/deps.py — FastAPI dependencies cho admin (DB session + auth khách).
"""

from __future__ import annotations

import uuid

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.models import Customer
from app.core.security import decode_access_token

bearer_scheme = HTTPBearer(auto_error=True)


async def get_db() -> AsyncSession:  # pragma: no cover - thin wrapper
    async for session in get_session():
        yield session


async def get_current_customer(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    session: AsyncSession = Depends(get_db),
) -> Customer:
    subject = decode_access_token(credentials.credentials)
    if not subject:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token không hợp lệ hoặc đã hết hạn",
        )
    try:
        customer_id = uuid.UUID(subject)
    except (ValueError, TypeError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token sai định dạng")

    customer = await session.get(Customer, customer_id)
    if customer is None or not customer.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Tài khoản không tồn tại hoặc đã bị khoá",
        )
    return customer


async def require_admin(
    customer: Customer = Depends(get_current_customer),
) -> Customer:
    if not customer.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Chỉ quản trị hệ thống mới được phép",
        )
    return customer
