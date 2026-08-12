"""
app/admin/routes/admin_intake_schemas.py — Admin quản lý bộ câu hỏi Intake.

CHỈ admin hệ thống (require_admin). Quản lý KHỐI CHUNG (`_common`, có placement
lead/trail) + KHỐI NGÀNH (đặc thù). Validate cấu trúc + CHẶN trùng id câu hỏi giữa
ngành và khối chung (tránh đè câu trả lời). AI gợi ý phần đặc thù (admin duyệt rồi lưu).
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.deps import get_db, require_admin
from app.admin.services import intake_store
from app.core import intake_schema_generator
from app.core.models import Customer, IntakeSchema
from app.shared_schemas import (
    CommonSchemaIn,
    CommonSchemaOut,
    IntakeSchemaIn,
    IntakeSchemaOut,
    IntakeSchemaUpdate,
    SchemaGenerateIn,
    SchemaGenerateOut,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin/intake-schemas", tags=["admin-intake-schemas"])


def _bad(msg: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=msg)


# ----- Khối chung -----

@router.get("/common", response_model=CommonSchemaOut)
async def get_common(
    _admin: Customer = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
):
    row = await intake_store.get_common(session)
    if row is None:
        return CommonSchemaOut(label="Khối câu hỏi chung", sections=[])
    return CommonSchemaOut(label=row.label, sections=row.sections)


@router.put("/common", response_model=CommonSchemaOut)
async def update_common(
    body: CommonSchemaIn,
    _admin: Customer = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
):
    try:
        intake_store.validate_sections(body.sections)
    except ValueError as e:
        raise _bad(str(e))
    # placement hợp lệ
    for s in body.sections:
        if s.get("placement") not in (None, "lead", "trail"):
            raise _bad(f"Mục '{s.get('title')}': vị trí (placement) phải là đầu hoặc cuối.")
    row = await intake_store.get_common(session)
    if row is None:
        row = IntakeSchema(industry_key=intake_store.COMMON_KEY, label="Khối câu hỏi chung")
        session.add(row)
    if body.label:
        row.label = body.label
    row.sections = body.sections
    await session.commit()
    await session.refresh(row)
    return CommonSchemaOut(label=row.label, sections=row.sections)


# ----- Khối ngành -----

@router.get("", response_model=list[IntakeSchemaOut])
async def list_industries(
    _admin: Customer = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
):
    return await intake_store.list_admin(session)


@router.get("/{key}", response_model=IntakeSchemaOut)
async def get_industry(
    key: str,
    _admin: Customer = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
):
    row = await intake_store.get_industry(session, key)
    if row is None or row.industry_key == intake_store.COMMON_KEY:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ngành không tồn tại")
    return row


async def _common_ids(session: AsyncSession) -> set[str]:
    common = await intake_store.get_common(session)
    return intake_store.collect_question_ids(common.sections) if common else set()


@router.post("", response_model=IntakeSchemaOut, status_code=status.HTTP_201_CREATED)
async def create_industry(
    body: IntakeSchemaIn,
    _admin: Customer = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
):
    key = body.industry_key.strip()
    if not key or key == intake_store.COMMON_KEY:
        raise _bad("Mã ngành không hợp lệ.")
    if await intake_store.get_industry(session, key) is not None:
        raise _bad(f"Ngành '{key}' đã tồn tại.")
    try:
        intake_store.validate_sections(body.sections, existing_ids=await _common_ids(session))
    except ValueError as e:
        raise _bad(str(e))
    row = IntakeSchema(
        industry_key=key, label=body.label, sections=body.sections,
        is_active=body.is_active, sort_order=body.sort_order,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row


@router.put("/{key}", response_model=IntakeSchemaOut)
async def update_industry(
    key: str,
    body: IntakeSchemaUpdate,
    _admin: Customer = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
):
    row = await intake_store.get_industry(session, key)
    if row is None or row.industry_key == intake_store.COMMON_KEY:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ngành không tồn tại")
    if body.sections is not None:
        try:
            intake_store.validate_sections(body.sections, existing_ids=await _common_ids(session))
        except ValueError as e:
            raise _bad(str(e))
        row.sections = body.sections
    if body.label is not None:
        row.label = body.label
    if body.is_active is not None:
        row.is_active = body.is_active
    if body.sort_order is not None:
        row.sort_order = body.sort_order
    await session.commit()
    await session.refresh(row)
    return row


@router.delete("/{key}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_industry(
    key: str,
    _admin: Customer = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
):
    row = await intake_store.get_industry(session, key)
    if row is None or row.industry_key == intake_store.COMMON_KEY:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ngành không tồn tại")
    await session.delete(row)
    await session.commit()


# ----- AI gợi ý phần đặc thù -----

@router.post("/generate", response_model=SchemaGenerateOut)
async def generate(
    body: SchemaGenerateIn,
    _admin: Customer = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
):
    if not intake_schema_generator.configured():
        return SchemaGenerateOut(sections=[], note="Chưa bật AI (thiếu khóa Gemini hoặc Groq).")
    sections = await intake_schema_generator.generate_industry_sections(body.industry_name, body.hint)
    if not sections:
        return SchemaGenerateOut(sections=[], note="AI chưa tạo được gợi ý, vui lòng thử lại hoặc nhập tay.")
    # Lọc bỏ section AI lỡ sinh trùng id khối chung (giữ phần còn lại để admin duyệt).
    common_ids = await _common_ids(session)
    try:
        intake_store.validate_sections(sections, existing_ids=common_ids)
    except ValueError as e:
        return SchemaGenerateOut(sections=sections, note=f"Gợi ý có điểm cần sửa: {e}")
    return SchemaGenerateOut(sections=sections, note=None)
