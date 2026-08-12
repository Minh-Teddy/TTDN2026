"""
app/admin/routes/auth.py — đăng ký / đăng nhập khách (chủ shop) tự phục vụ.
"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.deps import get_current_customer, get_db
from app.core.models import Customer
from app.core.security import create_access_token, hash_password, verify_password
from app.shared_schemas import (
    CustomerLogin,
    CustomerOut,
    CustomerProfileUpdate,
    CustomerRegister,
    TokenOut,
)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=TokenOut, status_code=status.HTTP_201_CREATED)
async def register(
    body: CustomerRegister,
    session: AsyncSession = Depends(get_db),
):
    email = body.email.strip().lower()
    exists = (
        await session.execute(select(Customer.id).where(Customer.email == email))
    ).scalar_one_or_none()
    if exists:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email đã được đăng ký",
        )

    now = datetime.now(timezone.utc)
    customer = Customer(
        email=email,
        password_hash=hash_password(body.password),
        name=body.name,
        phone=body.phone.strip(),
        last_login_at=now,
    )
    session.add(customer)
    await session.commit()
    await session.refresh(customer)

    token = create_access_token(str(customer.id))
    return TokenOut(access_token=token)


@router.post("/login", response_model=TokenOut)
async def login(
    body: CustomerLogin,
    session: AsyncSession = Depends(get_db),
):
    email = body.email.strip().lower()
    customer = (
        await session.execute(select(Customer).where(Customer.email == email))
    ).scalar_one_or_none()

    if customer is None or not verify_password(body.password, customer.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Email hoặc mật khẩu không đúng",
        )
    if not customer.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Tài khoản đã bị khoá"
        )

    customer.last_login_at = datetime.now(timezone.utc)
    await session.commit()

    token = create_access_token(str(customer.id))
    return TokenOut(access_token=token)


@router.get("/me", response_model=CustomerOut)
async def me(customer: Customer = Depends(get_current_customer)):
    return customer


@router.patch("/me", response_model=CustomerOut)
async def update_me(
    body: CustomerProfileUpdate,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    """Khách tự cập nhật số điện thoại nhận cảnh báo hạn mức qua Zalo."""
    customer.phone = body.phone.strip()
    await session.commit()
    await session.refresh(customer)
    return customer
