"""
app/admin/routes/intake.py — KB Intake: wizard phỏng vấn -> AI sinh KB.

Khách non-IT trả lời bộ câu hỏi theo NGÀNH (config JSON ở app/studios/intake_schemas),
lưu nháp (answers JSONB). Bấm "Tạo tri thức" -> AI biên tập thành tài liệu Q&A sạch
-> nạp vào KB riêng của bot qua Dataset API (create-by-text). Tài liệu AI sinh được
đánh dấu source_type="generated" để sinh lại không đụng tài liệu khách tự thêm tay.

Xem KE_HOACH_KB_INTAKE.md. Tuân thủ §9 (không bịa / xoá doc generated cũ trước khi
sinh lại / fallback khi chưa cấu hình AI / KB phải có trước khi nạp).
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.deps import get_current_customer, get_db
from app.admin.services import intake_store
from app.admin.services.prompt_builder import build_inputs
from app.core import kb_generator
from app.core.database import session_scope
from app.core.models import Bot, Customer, KbIntake, KnowledgeDocument
from app.core.config import settings
from app.core.native_rag import index_document
from app.shared_schemas import (
    IndustryOut,
    IntakeGenerateOut,
    IntakeIn,
    IntakeOut,
    KnowledgeDocOut,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/bots/{bot_id}/intake", tags=["kb-intake"])

# Map tone của bot (enum) -> nhãn tiếng Việt cho prompt AI khi câu hỏi giọng văn trống.
_TONE_LABEL = {
    "than_thien": "Thân thiện",
    "chuyen_nghiep": "Chuyên nghiệp",
    "nhe_nhang": "Nhẹ nhàng",
    "tre_trung": "Trẻ trung",
}
# Nhãn phong cách (khảo sát cũ) -> enum bot.tone. Giữ để tương thích intake đã lưu
# trước đây; phong cách giờ chọn ở bước Cơ bản của wizard (card), không hỏi ở phỏng vấn.
_TONE_FROM_LABEL = {
    "Thân thiện": "than_thien",
    "Chuyên nghiệp": "chuyen_nghiep",
    "Nhẹ nhàng": "nhe_nhang",
    "Trẻ trung": "tre_trung",
}


def _apply_intake_to_bot(bot: Bot, answers: dict, schema: dict) -> None:
    """Map câu trả lời khảo sát -> bot.tone/industry/shop_info + dựng lại dify_inputs.

    Nhờ vậy KHÔNG phải hỏi lại giọng văn / ngành / thông tin cửa hàng ở bước Cơ bản/Shop
    (gộp trùng — khảo sát là nguồn chính). Chỉ ghi đè khi câu trả lời có giá trị.
    """
    a = answers or {}
    tone = a.get("tone")
    if isinstance(tone, str) and tone in _TONE_FROM_LABEL:
        bot.tone = _TONE_FROM_LABEL[tone]
    label = schema.get("label")
    if isinstance(label, str) and label and label != "_common":
        bot.industry = label
    info = dict(bot.shop_info or {})
    for src, dst in (("hours", "hours"), ("address", "address"), ("hotline", "phone"), ("website", "website")):
        v = a.get(src)
        if isinstance(v, str) and v.strip():
            info[dst] = v.strip()
    bot.shop_info = info
    bot.dify_inputs = build_inputs(bot)


async def _get_owned_bot(session: AsyncSession, customer: Customer, bot_id: uuid.UUID) -> Bot:
    bot = await session.get(Bot, bot_id)
    if bot is None or bot.customer_id != customer.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bot không tồn tại")
    return bot


async def _ensure_kb(bot: Bot, session: AsyncSession) -> str:
    """Đảm bảo bot có KB (tự tạo nếu chưa). Trả dataset_id hoặc 503."""
    if not bot.dify_dataset_id:
        return str(bot.id)
    if not bot.dify_dataset_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=bot.provision_error or "Chưa tạo được kho tri thức cho bot. Thử lại sau.",
        )
    return bot.dify_dataset_id


def _has_answer(q: dict, value) -> bool:
    """Câu hỏi đã được trả lời thực chất chưa (repeater cần ≥1 dòng có dữ liệu)."""
    if kb_generator._is_blank(value):
        return False
    if q.get("type") == "repeater":
        rows = value if isinstance(value, list) else []
        for row in rows:
            if isinstance(row, dict) and any(
                not kb_generator._is_blank(v) for v in row.values()
            ):
                return True
        return False
    return True


def _missing_required(schema: dict, answers: dict) -> list[str]:
    """Nhãn các câu hỏi BẮT BUỘC còn thiếu (section required + question required)."""
    missing: list[str] = []
    for section in schema.get("sections", []):
        if not section.get("required"):
            continue
        for q in section.get("questions", []):
            if q.get("required") and not _has_answer(q, answers.get(q.get("id"))):
                missing.append(q.get("label", q.get("id")))
    return missing


def _to_out(intake: KbIntake, schema: dict) -> IntakeOut:
    return IntakeOut(
        industry_key=intake.industry_key,
        answers=intake.answers or {},
        status=intake.status,
        generate_error=intake.generate_error,
        generated_at=intake.generated_at,
        missing_required=_missing_required(schema, intake.answers or {}),
    )


async def _load_intake(session: AsyncSession, bot_id: uuid.UUID) -> KbIntake | None:
    return (
        await session.execute(select(KbIntake).where(KbIntake.bot_id == bot_id))
    ).scalar_one_or_none()


# ===== Schema / danh sách ngành =====

@router.get("/industries", response_model=list[IndustryOut])
async def list_industries(
    bot_id: uuid.UUID,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    await _get_owned_bot(session, customer, bot_id)
    return [IndustryOut(**x) for x in await intake_store.list_industries(session, active_only=True)]


@router.get("/schema")
async def get_schema(
    bot_id: uuid.UUID,
    industry: str = Query(..., max_length=50),
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    await _get_owned_bot(session, customer, bot_id)
    return await intake_store.get_effective_schema(session, industry)


# ===== Lấy / lưu nháp =====

@router.get("", response_model=IntakeOut)
async def get_intake(
    bot_id: uuid.UUID,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    await _get_owned_bot(session, customer, bot_id)
    intake = await _load_intake(session, bot_id)
    if intake is None:
        # chưa bắt đầu -> stub rỗng để FE hiện bước chọn ngành
        return IntakeOut(industry_key="", answers={}, status="draft", missing_required=[])
    schema = await intake_store.get_effective_schema(session, intake.industry_key)
    return _to_out(intake, schema)


@router.put("", response_model=IntakeOut)
async def save_intake(
    bot_id: uuid.UUID,
    body: IntakeIn,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    bot = await _get_owned_bot(session, customer, bot_id)
    schema = await intake_store.get_effective_schema(session, body.industry_key)
    resolved_key = body.industry_key
    answers = body.answers or {}
    new_status = "draft" if _missing_required(schema, answers) else "completed"

    intake = await _load_intake(session, bot_id)
    if intake is None:
        intake = KbIntake(
            bot_id=bot_id,
            industry_key=resolved_key,
            schema_version=int(schema.get("version", 1)),
            answers=answers,
            status=new_status,
        )
        session.add(intake)
    else:
        intake.industry_key = resolved_key
        intake.schema_version = int(schema.get("version", 1))
        intake.answers = answers
        # giữ "generated" nếu trước đó đã sinh và vẫn còn đủ phần bắt buộc;
        # nếu thiếu -> draft; nếu đủ mà chưa từng sinh -> completed.
        if intake.status == "generated" and new_status == "completed":
            pass
        else:
            intake.status = new_status

    # Gộp-trùng: đồng bộ giọng văn / ngành / thông tin cửa hàng sang bot (nguồn = khảo sát).
    _apply_intake_to_bot(bot, answers, schema)

    await session.commit()
    await session.refresh(intake)
    return _to_out(intake, schema)


# ===== Sinh KB =====

async def _delete_generated_docs(bot: Bot, session: AsyncSession) -> None:
    """§9 risk #2: xoá tài liệu AI sinh cũ (Dify + DB) trước khi sinh lại.
    KHÔNG đụng tài liệu khách tự thêm tay (file/text/qa)."""
    rows = (
        await session.execute(
            select(KnowledgeDocument).where(
                KnowledgeDocument.bot_id == bot.id,
                KnowledgeDocument.source_type == "generated",
            )
        )
    ).scalars().all()
    for kd in rows:
        if kd.dify_document_id and kd.dify_dataset_id:
            try:
                pass
            except Exception:
                pass  # best-effort
        await session.delete(kd)
    if rows:
        await session.commit()


async def _record_generated_doc(
    session: AsyncSession, bot: Bot, dify_resp: dict, *, title: str, char_count: int,
    content: str | None = None,
) -> KnowledgeDocument:
    doc = dify_resp.get("document") or {}
    kd = KnowledgeDocument(
        bot_id=bot.id,
        dify_dataset_id=bot.dify_dataset_id,
        dify_document_id=doc.get("id"),
        batch=dify_resp.get("batch"),
        source_type="generated",
        title=title[:255],
        char_count=char_count,
        content=content,  # lưu để xem/sửa trong trang quản lý KB
        status="indexing",
    )
    session.add(kd)
    await session.commit()
    await session.refresh(kd)
    return kd


async def _record_generated_native(
    session: AsyncSession, bot: Bot, *, title: str, content: str,
) -> KnowledgeDocument:
    kd = KnowledgeDocument(
        bot_id=bot.id,
        source_type="generated",
        title=title[:255],
        char_count=len(content),
        content=content,
        status="indexing",
    )
    session.add(kd)
    await session.flush()
    await index_document(session, kd, content)
    await session.refresh(kd)
    return kd


async def _run_generation(bot_id: uuid.UUID) -> None:
    """Chạy NỀN (BackgroundTasks): sinh tài liệu + nạp KB. Tự mở session riêng.

    Cập nhật kb_intake.status: generating -> generated | error. Lỗi gom vào
    generate_error để FE poll hiển thị. Không raise (chạy ngoài request).
    """
    async with session_scope() as session:
        bot = await session.get(Bot, bot_id)
        intake = await _load_intake(session, bot_id)
        if bot is None or intake is None:
            return
        try:
            schema = await intake_store.get_effective_schema(session, intake.industry_key)
            industry_label = schema.get("label", intake.industry_key)
            tone_label = (intake.answers or {}).get("tone") or _TONE_LABEL.get(bot.tone, "Thân thiện")

            docs = await kb_generator.generate_documents(
                schema, intake.answers or {},
                industry_label=industry_label, tone_label=str(tone_label),
            )
            if not docs:
                intake.status = "error"
                intake.generate_error = "Không tạo được tài liệu nào từ thông tin đã nhập."
                await session.commit()
                return

            # §9 risk #2: xoá tài liệu generated cũ trước (không đụng doc khách thêm tay).
            await _delete_generated_docs(bot, session)

            created = 0
            errors: list[str] = []
            for d in docs:
                content = (d.get("content") or "").strip()
                title = (d.get("title") or "Tài liệu").strip()
                if not content:
                    continue
                if True:
                    try:
                        await _record_generated_native(
                            session, bot, title=title, content=content
                        )
                        created += 1
                    except Exception as e:  # noqa: BLE001
                        await session.rollback()
                        errors.append(f"{title}: {e}")
                        logger.warning("_run_generation: index native '%s' lỗi: %s", title, e)
                    continue
                try:
                    resp = {}
                except Exception as e:
                    errors.append(f"{title}: {e}")
                    logger.warning("_run_generation: nạp doc '%s' lỗi: %s", title, e)
                    continue
                await _record_generated_doc(
                    session, bot, resp, title=title, char_count=len(content), content=content
                )
                created += 1

            if created == 0:
                intake.status = "error"
                intake.generate_error = ("Nạp tài liệu vào kho tri thức thất bại. " + " | ".join(errors))[:1000]
            else:
                intake.status = "generated"
                intake.generated_at = datetime.now(timezone.utc)
                intake.generate_error = " | ".join(errors)[:1000] if errors else None
            await session.commit()
        except Exception as e:  # noqa: BLE001 - chạy nền, gom lỗi vào trạng thái
            intake.status = "error"
            intake.generate_error = f"Sinh tài liệu thất bại: {type(e).__name__}: {e}"[:1000]
            await session.commit()
            logger.exception("_run_generation lỗi cho bot %s", bot_id)


@router.post("/generate", response_model=IntakeGenerateOut)
async def generate_kb(
    bot_id: uuid.UUID,
    background: BackgroundTasks,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    """Kiểm tra + khởi động sinh KB chạy NỀN. Trả ngay status='generating';
    FE poll GET /generate-status để biết khi xong."""
    bot = await _get_owned_bot(session, customer, bot_id)
    intake = await _load_intake(session, bot_id)
    if intake is None or not (intake.answers or {}):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Chưa có thông tin để tạo tri thức. Vui lòng điền phỏng vấn trước.",
        )

    schema = await intake_store.get_effective_schema(session, intake.industry_key)
    missing = _missing_required(schema, intake.answers or {})
    if missing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Còn thiếu thông tin bắt buộc: " + ", ".join(missing),
        )

    # Dify cần dataset; native RAG ghi thẳng knowledge_chunks/pgvector.
    if False:
        await _ensure_kb(bot, session)

    if intake.status == "generating":
        # đang chạy dở -> không kích thêm lần nữa.
        return IntakeGenerateOut(status="generating", documents=[])

    intake.status = "generating"
    intake.generate_error = None
    await session.commit()

    background.add_task(_run_generation, bot.id)
    return IntakeGenerateOut(status="generating", documents=[])


@router.get("/generate-status", response_model=IntakeGenerateOut)
async def generate_status(
    bot_id: uuid.UUID,
    customer: Customer = Depends(get_current_customer),
    session: AsyncSession = Depends(get_db),
):
    """Trạng thái sinh KB + danh sách tài liệu AI đã tạo (để FE poll)."""
    bot = await _get_owned_bot(session, customer, bot_id)
    intake = await _load_intake(session, bot_id)
    if intake is None:
        return IntakeGenerateOut(status="draft", documents=[])
    rows = (
        await session.execute(
            select(KnowledgeDocument)
            .where(
                KnowledgeDocument.bot_id == bot.id,
                KnowledgeDocument.source_type == "generated",
            )
            .order_by(KnowledgeDocument.created_at.desc())
        )
    ).scalars().all()
    return IntakeGenerateOut(
        status=intake.status,
        documents=[KnowledgeDocOut.model_validate(kd) for kd in rows],
        error=intake.generate_error,
    )
