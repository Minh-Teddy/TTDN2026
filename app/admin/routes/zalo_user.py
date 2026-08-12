"""
app/admin/routes/zalo_user.py — nối tài khoản Zalo CÁ NHÂN bằng QR (qua Gateway zca-js).

Khác nối OA (OAuth PKCE ở app/admin/routes/zalo.py): tài khoản cá nhân không có OAuth.
Luồng:
  1) POST /zalo-user/login/start?bot_id  -> nhờ Gateway mở phiên đăng nhập, trả login_id.
  2) GET  /zalo-user/login/status?login_id&bot_id  (SPA poll)
        -> Gateway trả {status, qr_image, account, credential}.
        -> khi status='success': MÃ HOÁ credential + lưu zalo_user_accounts, bot=active.
  3) GET    /zalo-user/accounts?bot_id   -> liệt kê TK đã nối.
  4) DELETE /zalo-user/accounts/{id}     -> gỡ (xoá DB + bảo Gateway dừng listener).

Credential Zalo chỉ nằm ở server (mã hoá Fernet); Gateway giữ bản sống trong RAM.
"""

from __future__ import annotations

import json
import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.deps import get_current_customer, get_db
from app.clients.zalo_user_gateway import zalo_user_gateway_client
from app.core.crypto import encrypt
from app.core.models import Bot, Customer, ZaloUserAccount
from app.core.repository import upsert_zalo_user_account
from app.shared_schemas import (
    ZaloUserAccountOut,
    ZaloUserLoginStartOut,
    ZaloUserLoginStatusOut,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/zalo-user", tags=["zalo-user"])


async def _owned_bot(session: AsyncSession, bot_id: uuid.UUID, customer: Customer) -> Bot:
    bot = await session.get(Bot, bot_id)
    if bot is None or bot.customer_id != customer.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bot không tồn tại")
    return bot


@router.post("/login/start", response_model=ZaloUserLoginStartOut)
async def login_start(
    bot_id: uuid.UUID,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    if not zalo_user_gateway_client.enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Chưa cấu hình Zalo User Gateway (ZALO_USER_GATEWAY_URL/SECRET)",
        )
    await _owned_bot(session, bot_id, customer)
    login_id = await zalo_user_gateway_client.start_login(str(bot_id))
    if not login_id:
        raise HTTPException(status_code=502, detail="Không khởi tạo được đăng nhập QR")
    return ZaloUserLoginStartOut(login_id=login_id)


@router.get("/login/status", response_model=ZaloUserLoginStatusOut)
async def login_status(
    login_id: str,
    bot_id: uuid.UUID,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    bot = await _owned_bot(session, bot_id, customer)
    data = await zalo_user_gateway_client.login_status(login_id)
    if data is None:
        raise HTTPException(status_code=502, detail="Không lấy được trạng thái đăng nhập")

    status_ = str(data.get("status") or "pending")
    account = data.get("account") or {}
    account_id = account.get("account_id")
    display_name = account.get("display_name")

    # Đăng nhập xong -> mã hoá credential + lưu DB + bật bot.
    if status_ == "success" and account_id and data.get("credential") is not None:
        credential_enc = encrypt(json.dumps(data["credential"]))
        bot.status = "active"
        await upsert_zalo_user_account(
            session,
            bot_id=bot_id,
            account_id=str(account_id),
            credential_enc=credential_enc,
            display_name=display_name,
        )

    return ZaloUserLoginStatusOut(
        status=status_,
        qr_image=data.get("qr_image"),
        account_id=account_id,
        display_name=display_name,
        error=data.get("error"),
    )


@router.get("/accounts", response_model=list[ZaloUserAccountOut])
async def list_accounts(
    bot_id: uuid.UUID,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    await _owned_bot(session, bot_id, customer)
    rows = (
        await session.execute(
            select(ZaloUserAccount).where(ZaloUserAccount.bot_id == bot_id)
        )
    ).scalars().all()
    return list(rows)


@router.delete("/accounts/{account_pk}", status_code=status.HTTP_204_NO_CONTENT)
async def unlink_account(
    account_pk: uuid.UUID,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    acc = await session.get(ZaloUserAccount, account_pk)
    if acc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tài khoản không tồn tại")
    bot = await session.get(Bot, acc.bot_id)
    if bot is None or bot.customer_id != customer.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tài khoản không tồn tại")
    account_id = acc.account_id
    await session.delete(acc)
    await session.commit()
    # Bảo Gateway dừng listener (best-effort).
    await zalo_user_gateway_client.logout(account_id)
