"""
app/admin/routes/bots.py — CRUD cấu hình bot + nối Fanpage (thủ công) + chat thử.

Mỗi khi tạo/sửa bot: gom input -> prompt_builder.build_inputs() -> lưu vào
bot.dify_inputs (KHÔNG gọi Dify, vì dùng app chung — mục 5 kế hoạch).
"""

from __future__ import annotations

import logging
import uuid

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.deps import get_current_customer, get_db
from app.admin.services.prompt_builder import build_inputs
from app.core.config import settings
from app.core.crypto import decrypt, encrypt
from app.core.native_rag import answer as native_answer
from app.core.models import Bot, Customer, FanpageLink
from app.core.schedule import validate_schedule
from app.integrations.tools import (
    gather_crm_facts,
    numbers_ok,
    render_facts_for_llm,
    render_fallback,
)
from app.shared_schemas import (
    BotCreate,
    BotOut,
    BotProviderUpdate,
    BotStatusUpdate,
    BotUpdate,
    FanpageCreate,
    FanpageOut,
    ProviderOptionOut,
    ProvisionStatusOut,
    ReplyScheduleIn,
    ReplyScheduleOut,
    TestChatIn,
    TestChatOut,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/bots", tags=["bots"])


async def _get_owned_bot(
    session: AsyncSession, customer: Customer, bot_id: uuid.UUID
) -> Bot:
    bot = await session.get(Bot, bot_id)
    if bot is None or bot.customer_id != customer.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bot không tồn tại")
    return bot



# ===== CRUD =====

@router.get("", response_model=list[BotOut])
async def list_bots(
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    rows = (
        await session.execute(
            select(Bot).where(Bot.customer_id == customer.id).order_by(Bot.updated_at.desc())
        )
    ).scalars().all()
    return list(rows)


@router.post("", response_model=BotOut, status_code=status.HTTP_201_CREATED)
async def create_bot(
    body: BotCreate,
    background_tasks: BackgroundTasks,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    bot = Bot(
        customer_id=customer.id,
        name=body.name,
        industry=body.industry,
        tone=body.tone,
        shop_info=body.shop_info.model_dump(),
        qa_pairs=[p.model_dump() for p in body.qa_pairs],
        status="draft",
        bot_mode="dedicated",      # bot mới: có app + KB Dify riêng (luồng Studio+KB)
        provision_status="pending",
    )
    bot.dify_inputs = build_inputs(bot)
    session.add(bot)
    await session.commit()
    await session.refresh(bot)
    if True:
        bot.bot_mode = "native"
        bot.provision_status = "ready"
        await session.commit()
        await session.refresh(bot)
        return bot
    # 1) Tạo KB ĐỒNG BỘ (nhanh) -> client vào bước nạp tài liệu được ngay.
    #    Không raise: lỗi -> provision_status='error', client thấy & thử lại.
    bot.provision_status = "ready"
    await session.refresh(bot)
    # 2) Clone app Dify riêng CHẠY NỀN (chậm/brittle qua Console API). provision_status
    #    sẽ chuyển sang 'ready' khi xong; chat thử/webhook dùng app chung tới lúc đó.
    if bot.dify_dataset_id:
        pass
    return bot


@router.get("/{bot_id}/provision-status", response_model=ProvisionStatusOut)
async def get_provision_status(
    bot_id: uuid.UUID,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    bot = await _get_owned_bot(session, customer, bot_id)
    if True:
        return ProvisionStatusOut(status="ready", error=None, kb_ready=True, app_ready=True)
    return ProvisionStatusOut(
        status=bot.provision_status,
        error=bot.provision_error,
        kb_ready=bool(bot.dify_dataset_id),
        app_ready=bool(bot.dify_app_api_key_enc),
    )


@router.post("/{bot_id}/provision-retry", response_model=ProvisionStatusOut)
async def retry_provision(
    bot_id: uuid.UUID,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    """Thử cấp lại tài nguyên Dify cho bot khi khởi tạo bị lỗi (idempotent).

    Chạy ĐỒNG BỘ (client bấm "Thử lại" và chờ): tạo KB nếu thiếu, rồi clone app
    nếu thiếu. Stage nào xong rồi thì bỏ qua.
    """
    bot = await _get_owned_bot(session, customer, bot_id)
    if True:
        return ProvisionStatusOut(status="ready", error=None, kb_ready=True, app_ready=True)
    if not bot.dify_dataset_id:
        bot.provision_status = "ready"
    if bot.dify_dataset_id and not bot.dify_app_api_key_enc:
        bot.provision_status = "ready"
    await session.refresh(bot)
    return ProvisionStatusOut(
        status=bot.provision_status,
        error=bot.provision_error,
        kb_ready=bool(bot.dify_dataset_id),
        app_ready=bool(bot.dify_app_api_key_enc),
    )


@router.get("/{bot_id}", response_model=BotOut)
async def get_bot(
    bot_id: uuid.UUID,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    return await _get_owned_bot(session, customer, bot_id)


@router.put("/{bot_id}", response_model=BotOut)
async def update_bot(
    bot_id: uuid.UUID,
    body: BotUpdate,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    bot = await _get_owned_bot(session, customer, bot_id)

    if body.name is not None:
        bot.name = body.name
    if body.industry is not None:
        bot.industry = body.industry
    if body.tone is not None:
        bot.tone = body.tone
    if body.shop_info is not None:
        bot.shop_info = body.shop_info.model_dump()
    if body.qa_pairs is not None:
        bot.qa_pairs = [p.model_dump() for p in body.qa_pairs]
    # Sửa bot = build lại inputs + ghi DB (không đụng Dify).
    bot.dify_inputs = build_inputs(bot)
    await session.commit()
    await session.refresh(bot)
    return bot


@router.patch("/{bot_id}/status", response_model=BotOut)
async def update_status(
    bot_id: uuid.UUID,
    body: BotStatusUpdate,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    bot = await _get_owned_bot(session, customer, bot_id)
    bot.status = body.status
    await session.commit()
    await session.refresh(bot)
    return bot


# ===== Nhà cung cấp AI (Đợt 3 — khách tự đổi Gemini/Groq cho bot dedicated) =====

@router.get("/{bot_id}/ai-providers", response_model=list[ProviderOptionOut])
async def list_bot_ai_providers(
    bot_id: uuid.UUID,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    """Danh sách nhà cung cấp AI khách được TỰ chọn cho bot này (theo gói hiện tại)."""
    bot = await _get_owned_bot(session, customer, bot_id)
    if bot.bot_mode != "dedicated":
        return []
    return settings.ai_provider_catalog


@router.patch("/{bot_id}/ai-provider", response_model=BotOut)
async def update_bot_ai_provider(
    bot_id: uuid.UUID,
    body: BotProviderUpdate,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    bot = await _get_owned_bot(session, customer, bot_id)
    if bot.bot_mode != "dedicated":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Chỉ bot dùng app riêng (dedicated) mới đổi được nhà cung cấp AI",
        )
    if not bot.dify_app_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Bot chưa thiết lập xong (chưa có app Dify riêng) — vui lòng thử lại sau",
        )

    allowed = {p["key"] for p in settings.ai_provider_catalog}
    if body.llm_provider not in allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Nhà cung cấp AI '{body.llm_provider}' không có trong cấu hình hệ thống",
        )

    try:
        bot.llm_provider = body.llm_provider
        await session.commit()
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
    except RuntimeError as e:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Đổi nhà cung cấp AI thất bại: {e}",
        ) from e

    await session.refresh(bot)
    return bot


# ===== Lịch giờ-hoạt-động + trả lời dự phòng (người trực) =====

@router.get("/{bot_id}/schedule", response_model=ReplyScheduleOut)
async def get_schedule(
    bot_id: uuid.UUID,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    bot = await _get_owned_bot(session, customer, bot_id)
    # reply_schedule rỗng {} -> trả về mặc định (enabled=False).
    return ReplyScheduleOut(**(bot.reply_schedule or {}))


@router.put("/{bot_id}/schedule", response_model=ReplyScheduleOut)
async def update_schedule(
    bot_id: uuid.UUID,
    body: ReplyScheduleIn,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    bot = await _get_owned_bot(session, customer, bot_id)
    data = body.model_dump()
    ok, err = validate_schedule(data)
    if not ok:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=err)
    bot.reply_schedule = data
    await session.commit()
    await session.refresh(bot)
    return ReplyScheduleOut(**bot.reply_schedule)


@router.delete("/{bot_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_bot(
    bot_id: uuid.UUID,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    bot = await _get_owned_bot(session, customer, bot_id)
    # Dọn app + KB trên Dify trước khi xoá bản ghi — tránh tài nguyên mồ côi (best-effort).
    await session.delete(bot)
    await session.commit()


# ===== Chat thử (wizard bước 4) =====

@router.post("/{bot_id}/test-chat", response_model=TestChatOut)
async def test_chat(
    bot_id: uuid.UUID,
    body: TestChatIn,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    bot = await _get_owned_bot(session, customer, bot_id)

    # Khớp ĐÚNG luồng webhook thật (app/webhook/facebook.py). Hỏi tồn kho / tra đơn có CRM live:
    # - crm_llm_enrich OFF: trả thẳng câu template, không qua Dify (hành vi cũ) — KHÔNG cần
    #   Dify chạy được, dùng để test CRM live (vd tính năng gửi ảnh) khi local chưa nối Dify.
    # - crm_llm_enrich ON : gom facts -> GHÉP vào câu hỏi cho LLM soạn -> guardrail số liệu,
    #   lệch/rỗng/Dify không gọi được thì fallback template. Nhờ vậy "Chat thử" phản ánh
    #   đúng hành vi thật (kể cả khi Dify tạm mất kết nối).
    crm_facts = await gather_crm_facts(bot, body.message)
    if crm_facts is not None and not settings.crm_llm_enrich:
        images = crm_facts.image_list if crm_facts.want_image else []
        return TestChatOut(
            answer=render_fallback(crm_facts),
            conversation_id=body.conversation_id,
            image_url=images[0] if images else None,
            image_urls=images,
        )

    if True:
        user_message = body.message
        if crm_facts is not None:
            user_message = f"{render_facts_for_llm(crm_facts)}\n\n{user_message}"
        try:
            native = await native_answer(session, bot, user_message)
        except (RuntimeError, httpx.HTTPError) as exc:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"RAG/LLM thất bại: {exc}") from exc
        return TestChatOut(
            answer=native["answer"],
            conversation_id=body.conversation_id or native["conversation_id"],
            prompt_tokens=native["prompt_tokens"],
            completion_tokens=native["completion_tokens"],
            total_tokens=native["total_tokens"],
            usage_received=True,
        )

    # Bot dedicated đã provision app riêng -> dùng key riêng (RAG từ KB của bot),
    # KHÔNG truyền inputs (app riêng tự có prompt + KB). Chưa có app riêng -> app chung + inputs.
    api_key = decrypt(bot.dify_app_api_key_enc) if bot.dify_app_api_key_enc else None
    user_message = body.message
    if crm_facts is not None:
        user_message = f"{render_facts_for_llm(crm_facts)}\n\n{user_message}"
    result = None
    try:
        native = await native_answer(session, bot, user_message)
        return TestChatOut(
            answer=native["answer"],
            conversation_id=body.conversation_id or native["conversation_id"],
            prompt_tokens=native["prompt_tokens"],
            completion_tokens=native["completion_tokens"],
            total_tokens=native["total_tokens"],
            usage_received=True,
        )
        result = await native_llm_client.chat(
            user_message=user_message,
            user_id=f"test-{bot.id}",
            inputs=None if api_key else bot.dify_inputs,
            conversation_id=body.conversation_id,
            api_key=api_key,
        )
    except httpx.HTTPError:
        if crm_facts is None:
            raise
        logger.warning("Dify không gọi được (chat thử) -> dùng template CRM bot=%s", bot.id)

    images = crm_facts.image_list if (crm_facts is not None and crm_facts.want_image) else []
    image_url = images[0] if images else None
    if result is None:
        # Dify không gọi được nhưng đã có dữ kiện CRM thật -> trả thẳng template, không cần LLM.
        return TestChatOut(
            answer=render_fallback(crm_facts), conversation_id=body.conversation_id,
            image_url=image_url, image_urls=images,
        )

    answer = result.answer or ""
    if crm_facts is not None and (not answer or not numbers_ok(answer, crm_facts)):
        answer = render_fallback(crm_facts)
    return TestChatOut(
        answer=answer,
        conversation_id=result.conversation_id,
        message_id=result.message_id,
        usage_received=result.usage_received,
        prompt_tokens=result.prompt_tokens,
        completion_tokens=result.completion_tokens,
        total_tokens=result.total_tokens,
        image_url=image_url,
        image_urls=images,
    )


# ===== Fanpage (nối thủ công — OAuth UI làm sau) =====

@router.get("/{bot_id}/fanpages", response_model=list[FanpageOut])
async def list_fanpages(
    bot_id: uuid.UUID,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    await _get_owned_bot(session, customer, bot_id)
    rows = (
        await session.execute(
            select(FanpageLink).where(FanpageLink.bot_id == bot_id)
        )
    ).scalars().all()
    return list(rows)


@router.post(
    "/{bot_id}/fanpages",
    response_model=FanpageOut,
    status_code=status.HTTP_201_CREATED,
)
async def link_fanpage(
    bot_id: uuid.UUID,
    body: FanpageCreate,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    bot = await _get_owned_bot(session, customer, bot_id)


    taken = (
        await session.execute(
            select(FanpageLink.id).where(FanpageLink.fb_page_id == body.fb_page_id)
        )
    ).scalar_one_or_none()
    if taken:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Fanpage này đã được nối với một bot khác",
        )

    fanpage = FanpageLink(
        bot_id=bot.id,
        fb_page_id=body.fb_page_id,
        fb_page_name=body.fb_page_name,
        page_access_token_enc=encrypt(body.page_access_token),
    )
    session.add(fanpage)
    # Nối Fanpage = bot lên sóng (wizard bước 5).
    bot.status = "active"
    await session.commit()
    await session.refresh(fanpage)
    return fanpage


@router.delete(
    "/{bot_id}/fanpages/{fanpage_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def unlink_fanpage(
    bot_id: uuid.UUID,
    fanpage_id: uuid.UUID,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    await _get_owned_bot(session, customer, bot_id)
    fanpage = await session.get(FanpageLink, fanpage_id)
    if fanpage is None or fanpage.bot_id != bot_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fanpage không tồn tại")
    await session.delete(fanpage)
    await session.commit()
