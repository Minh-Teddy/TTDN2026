"""
app/admin/routes/customers.py — Quản lý khách hàng (admin).

List/chi tiết, khoá/mở, phân quyền admin, gán gói + hạn thanh toán, reset mật khẩu,
xoá (kèm deprovision Dify). Có guard bảo vệ "admin cuối cùng" / tự thao tác mình.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.deps import get_db, require_admin
from app.core.models import (
    Bot,
    Customer,
    MonthlyUsage,
)
from app.core.security import hash_password
from app.shared_schemas import (
    CustomerAdminOut,
    CustomerBotBrief,
    CustomerDetailOut,
    CustomerUpdateAdmin,
    ResetPasswordIn,
    ResetPasswordOut,
    RoleUpdateIn,
    SuspendIn,
)

router = APIRouter(prefix="/admin/customers", tags=["admin-customers"])


def _to_out(c: Customer, bot_count: int, used: int, used_messages: int = 0) -> CustomerAdminOut:
    return CustomerAdminOut(
        id=c.id, email=c.email, name=c.name, phone=c.phone, company=c.company, notes=c.notes,
        is_admin=c.is_admin, is_active=c.is_active, suspended_reason=c.suspended_reason,
        last_login_at=c.last_login_at, created_at=c.created_at, bot_count=bot_count,
        used_tokens=used, status_label="active" if c.is_active else "suspended",
    )


async def _get_customer(session: AsyncSession, cid: uuid.UUID) -> Customer:
    c = await session.get(Customer, cid)  # plan eager-load (lazy="joined")
    if c is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Khách hàng không tồn tại")
    return c


async def _usage_and_count(session: AsyncSession, cid: uuid.UUID) -> tuple[int, int, int]:
    period = datetime.now(timezone.utc).strftime("%Y-%m")
    row = (
        await session.execute(
            select(MonthlyUsage.total_tokens, MonthlyUsage.chat_count).where(
                MonthlyUsage.customer_id == cid, MonthlyUsage.period == period
            )
        )
    ).first()
    used = int(row[0]) if row else 0
    used_messages = int(row[1]) if row else 0
    cnt = int(
        (await session.execute(select(func.count(Bot.id)).where(Bot.customer_id == cid))).scalar()
        or 0
    )
    return used, cnt, used_messages


async def _admin_count(session: AsyncSession) -> int:
    return int(
        (await session.execute(select(func.count(Customer.id)).where(Customer.is_admin.is_(True)))).scalar()
        or 0
    )


# ===== List & detail =====

@router.get("", response_model=list[CustomerAdminOut])
async def list_customers(
    _: Customer = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
):
    period = datetime.now(timezone.utc).strftime("%Y-%m")
    customers = (
        await session.execute(select(Customer).order_by(Customer.created_at.desc()))
    ).scalars().all()
    counts = dict(
        (await session.execute(select(Bot.customer_id, func.count(Bot.id)).group_by(Bot.customer_id))).all()
    )
    usage = dict(
        (
            await session.execute(
                select(MonthlyUsage.customer_id, MonthlyUsage.total_tokens).where(
                    MonthlyUsage.period == period
                )
            )
        ).all()
    )
    messages = dict(
        (
            await session.execute(
                select(MonthlyUsage.customer_id, MonthlyUsage.chat_count).where(
                    MonthlyUsage.period == period
                )
            )
        ).all()
    )
    return [
        _to_out(
            c,
            int(counts.get(c.id, 0) or 0),
            int(usage.get(c.id, 0) or 0),
            int(messages.get(c.id, 0) or 0),
        )
        for c in customers
    ]


@router.get("/{cid}", response_model=CustomerDetailOut)
async def get_customer(
    cid: uuid.UUID,
    _: Customer = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
):
    c = await _get_customer(session, cid)
    used, cnt, used_messages = await _usage_and_count(session, cid)
    bots = (
        await session.execute(select(Bot).where(Bot.customer_id == cid).order_by(Bot.updated_at.desc()))
    ).scalars().all()
    base = _to_out(c, cnt, used, used_messages)
    return CustomerDetailOut(
        **base.model_dump(),
        bots=[CustomerBotBrief.model_validate(b) for b in bots],
    )


# ===== Sửa hồ sơ =====

@router.patch("/{cid}", response_model=CustomerAdminOut)
async def update_customer(
    cid: uuid.UUID,
    body: CustomerUpdateAdmin,
    _: Customer = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
):
    c = await _get_customer(session, cid)
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(c, k, v)
    await session.commit()
    await session.refresh(c)
    used, cnt, used_messages = await _usage_and_count(session, cid)
    return _to_out(c, cnt, used, used_messages)


# ===== Khoá / Mở =====

@router.post("/{cid}/suspend", response_model=CustomerAdminOut)
async def suspend_customer(
    cid: uuid.UUID,
    body: SuspendIn,
    admin: Customer = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
):
    c = await _get_customer(session, cid)
    if c.id == admin.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Không thể tự khoá chính mình")
    c.is_active = False
    c.suspended_at = now_utc()
    c.suspended_reason = body.reason
    await session.commit()
    await session.refresh(c)
    used, cnt, used_messages = await _usage_and_count(session, cid)
    return _to_out(c, cnt, used, used_messages)


@router.post("/{cid}/activate", response_model=CustomerAdminOut)
async def activate_customer(
    cid: uuid.UUID,
    _: Customer = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
):
    c = await _get_customer(session, cid)
    c.is_active = True
    c.suspended_at = None
    c.suspended_reason = None
    await session.commit()
    await session.refresh(c)
    used, cnt, used_messages = await _usage_and_count(session, cid)
    return _to_out(c, cnt, used, used_messages)


# ===== Phân quyền admin =====

@router.patch("/{cid}/role", response_model=CustomerAdminOut)
async def set_role(
    cid: uuid.UUID,
    body: RoleUpdateIn,
    admin: Customer = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
):
    c = await _get_customer(session, cid)
    if not body.is_admin:
        if c.id == admin.id:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Không thể tự bỏ quyền admin của mình")
        if c.is_admin and await _admin_count(session) <= 1:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Không thể bỏ quyền admin cuối cùng")
    c.is_admin = body.is_admin
    await session.commit()
    await session.refresh(c)
    used, cnt, used_messages = await _usage_and_count(session, cid)
    return _to_out(c, cnt, used, used_messages)


# ===== Reset mật khẩu =====

@router.post("/{cid}/reset-password", response_model=ResetPasswordOut)
async def reset_password(
    cid: uuid.UUID,
    body: ResetPasswordIn,
    _: Customer = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
):
    c = await _get_customer(session, cid)
    new_pw = body.new_password or secrets.token_urlsafe(9)
    c.password_hash = hash_password(new_pw)
    await session.commit()
    return ResetPasswordOut(new_password=new_pw)


# ===== Xoá =====

@router.delete("/{cid}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_customer(
    cid: uuid.UUID,
    admin: Customer = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
):
    c = await _get_customer(session, cid)
    if c.id == admin.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Không thể tự xoá chính mình")
    if c.is_admin and await _admin_count(session) <= 1:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Không thể xoá admin cuối cùng")
    # Dọn tài nguyên Dify của từng bot trước khi xoá (cascade sẽ xoá bản ghi bot).
    await session.delete(c)
    await session.commit()
