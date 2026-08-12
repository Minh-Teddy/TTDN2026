"""
app/admin/services/intake_store.py — nguồn bộ câu hỏi Intake (DB), tách CHUNG + NGÀNH.

- Hàng `_common` = khối chung; mỗi section có `placement` ("lead"/"trail").
- Hàng khác = khối ngành (chỉ phần đặc thù).
- `get_effective_schema` ghép: common.lead + industry + common.trail → trả về đúng
  format `sections→questions` cũ (đã bỏ `placement`) để wizard khách không đổi.

Seed lười từ 5 file `app/studios/intake_schemas/*.json` (tách sẵn chung/ngành).
"""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.models import IntakeSchema
from app.studios import intake_schemas as file_schemas

logger = logging.getLogger(__name__)

COMMON_KEY = "_common"
ALLOWED_TYPES = {"text", "textarea", "number", "tel", "select", "multiselect", "repeater"}
# id câu hỏi do KHỐI CHUNG sở hữu -> khi seed, loại khỏi shop section của ngành.
_COMMON_BASIC_IDS = {"shop_name", "founded_year", "staff_count", "address", "hours", "hotline", "intro"}

# Khối chung mặc định (seed). Section "shop" placement=lead; faq placement=trail.
# Phong cách trả lời + tên/xưng hô của trợ lý KHÔNG hỏi ở phỏng vấn nữa —
# khách chọn ngay ở bước Cơ bản của wizard (card phong cách + ô xưng hô).
_COMMON_SECTIONS = [
    {
        "id": "shop", "title": "Thông tin cơ sở", "required": True, "placement": "lead",
        "questions": [
            {"id": "shop_name", "label": "Tên cơ sở / cửa hàng", "type": "text", "required": True, "placeholder": "VD: Lotus Spa"},
            {"id": "founded_year", "label": "Năm thành lập", "type": "number", "required": False, "placeholder": "VD: 2018"},
            {"id": "staff_count", "label": "Số lượng nhân sự", "type": "number", "required": False},
            {"id": "address", "label": "Địa chỉ", "type": "text", "required": True},
            {"id": "hours", "label": "Giờ mở cửa / làm việc", "type": "text", "required": True},
            {"id": "hotline", "label": "Hotline liên hệ", "type": "tel", "required": True},
            {"id": "intro", "label": "Giới thiệu ngắn về cơ sở", "type": "textarea", "required": False},
            {"id": "website", "label": "Website / Fanpage (nếu có)", "type": "text", "required": False},
        ],
    },
    {
        "id": "faq", "title": "Câu hỏi khách hay hỏi", "required": False, "placement": "trail",
        "questions": [
            {"id": "faq", "label": "Câu hỏi & câu trả lời", "type": "repeater", "required": False,
             "fields": [{"id": "q", "label": "Khách hỏi", "type": "text"}, {"id": "a", "label": "Trả lời", "type": "textarea"}]},
        ],
    },
]


def _strip_placement(section: dict) -> dict:
    return {k: v for k, v in section.items() if k != "placement"}


def collect_question_ids(sections: list) -> set[str]:
    ids: set[str] = set()
    for s in sections or []:
        for q in s.get("questions", []) or []:
            if q.get("id"):
                ids.add(q["id"])
    return ids


def validate_sections(sections, *, existing_ids: set[str] | None = None) -> set[str]:
    """Kiểm tra cấu trúc + id duy nhất (và không trùng `existing_ids`). Sai -> ValueError.
    Trả về tập id câu hỏi trong `sections`."""
    existing_ids = existing_ids or set()
    if not isinstance(sections, list) or not sections:
        raise ValueError("Cần ít nhất một mục câu hỏi.")
    seen: set[str] = set()
    for s in sections:
        if not isinstance(s, dict) or not s.get("id") or not s.get("title"):
            raise ValueError("Mỗi mục cần có mã (id) và tiêu đề.")
        qs = s.get("questions")
        if not isinstance(qs, list):
            raise ValueError(f"Mục '{s.get('title')}' thiếu danh sách câu hỏi.")
        for q in qs:
            qid = q.get("id")
            if not qid:
                raise ValueError(f"Mục '{s.get('title')}' có câu hỏi thiếu mã (id).")
            if qid in existing_ids:
                raise ValueError(f"Mã câu hỏi '{qid}' trùng với khối câu hỏi chung — đổi mã khác.")
            if qid in seen:
                raise ValueError(f"Mã câu hỏi '{qid}' bị trùng trong cùng bộ.")
            seen.add(qid)
            t = q.get("type")
            if t not in ALLOWED_TYPES:
                raise ValueError(f"Câu '{qid}': loại '{t}' không hợp lệ.")
            if t in ("select", "multiselect") and not q.get("options"):
                raise ValueError(f"Câu '{qid}': cần danh sách lựa chọn (options).")
            if t == "repeater" and not q.get("fields"):
                raise ValueError(f"Câu '{qid}': cần danh sách trường (fields).")
    return seen


# ----- Seed -----

async def _ensure_common_website(session: AsyncSession) -> None:
    """Bổ sung câu 'website' vào khối chung cho cài đặt đã seed trước đó (chỉ thêm nếu
    chưa có id 'website' ở đâu trong khối chung). Idempotent."""
    from sqlalchemy.orm.attributes import flag_modified

    row = await _get_row(session, COMMON_KEY)
    if row is None or "website" in collect_question_ids(row.sections):
        return
    secs = list(row.sections or [])
    target = next((s for s in secs if s.get("placement") != "trail"), secs[0] if secs else None)
    if target is None:
        return
    qs = list(target.get("questions", []))
    qs.append({"id": "website", "label": "Website / Fanpage (nếu có)", "type": "text", "required": False})
    target["questions"] = qs
    row.sections = secs
    flag_modified(row, "sections")
    await session.commit()


async def _ensure_no_voice_section(session: AsyncSession) -> None:
    """Gỡ section 'voice' (Giọng nói trợ lý) khỏi khối chung đã seed trước đó.
    Phong cách trả lời + tên/xưng hô nay chọn ở bước Cơ bản của wizard. Idempotent."""
    from sqlalchemy.orm.attributes import flag_modified

    row = await _get_row(session, COMMON_KEY)
    if row is None:
        return
    secs = list(row.sections or [])
    kept = [s for s in secs if s.get("id") != "voice"]
    if len(kept) == len(secs):
        return  # không có 'voice' -> bỏ qua
    row.sections = kept
    flag_modified(row, "sections")
    await session.commit()


async def ensure_seeded(session: AsyncSession) -> None:
    """Seed khối chung + 5 ngành (tách từ file) nếu bảng chưa có hàng `_common`."""
    exists = (
        await session.execute(select(IntakeSchema.id).where(IntakeSchema.industry_key == COMMON_KEY))
    ).first()
    if exists:
        await _ensure_common_website(session)  # vá field website cho bản seed cũ
        await _ensure_no_voice_section(session)  # gỡ mục 'Giọng nói trợ lý' khỏi bản seed cũ
        return

    session.add(IntakeSchema(industry_key=COMMON_KEY, label="Khối câu hỏi chung", sections=_COMMON_SECTIONS, sort_order=0))

    for i, ind in enumerate(file_schemas.list_industries()):
        key = ind["key"]
        try:
            fsch = file_schemas.load_schema(key)
        except Exception:  # noqa: BLE001
            continue
        ind_sections: list = []
        for s in fsch.get("sections", []):
            sid = s.get("id")
            if sid in ("shop", "faq", "voice"):
                if sid == "shop":
                    extra = [q for q in s.get("questions", []) if q.get("id") not in _COMMON_BASIC_IDS]
                    if extra:
                        ind_sections.insert(0, {"id": "shop_extra", "title": "Thông tin chuyên môn", "required": False, "questions": extra})
                continue
            ind_sections.append(s)
        session.add(IntakeSchema(industry_key=key, label=ind["label"], sections=ind_sections, sort_order=i + 1))

    await session.commit()
    logger.info("Đã seed intake_schema (khối chung + ngành).")


# ----- Đọc -----

async def _get_row(session: AsyncSession, key: str) -> IntakeSchema | None:
    return (
        await session.execute(select(IntakeSchema).where(IntakeSchema.industry_key == key))
    ).scalar_one_or_none()


async def get_common(session: AsyncSession) -> IntakeSchema | None:
    await ensure_seeded(session)
    return await _get_row(session, COMMON_KEY)


async def get_industry(session: AsyncSession, key: str) -> IntakeSchema | None:
    await ensure_seeded(session)
    return await _get_row(session, key)


async def list_admin(session: AsyncSession) -> list[IntakeSchema]:
    """Danh sách ngành cho admin (bỏ _common), gồm cả inactive."""
    await ensure_seeded(session)
    rows = (
        await session.execute(
            select(IntakeSchema)
            .where(IntakeSchema.industry_key != COMMON_KEY)
            .order_by(IntakeSchema.sort_order, IntakeSchema.label)
        )
    ).scalars().all()
    return list(rows)


async def list_industries(session: AsyncSession, *, active_only: bool = True) -> list[dict]:
    """{key,label} cho dropdown khách (bỏ _common)."""
    rows = await list_admin(session)
    return [
        {"key": r.industry_key, "label": r.label}
        for r in rows
        if (r.is_active or not active_only)
    ]


async def get_effective_schema(session: AsyncSession, industry_key: str) -> dict:
    """Ghép common.lead + ngành + common.trail (đã bỏ placement) cho wizard khách."""
    await ensure_seeded(session)
    common = await _get_row(session, COMMON_KEY)
    industry = await _get_row(session, industry_key)
    if industry is None or not industry.is_active:
        industry = await _get_row(session, "default")  # fallback (vẫn còn khối chung)

    lead, trail = [], []
    if common:
        for s in common.sections or []:
            (trail if s.get("placement") == "trail" else lead).append(_strip_placement(s))
    mid = list(industry.sections) if industry else []
    return {
        "industry_key": industry_key,
        "label": industry.label if industry else industry_key,
        "version": 1,
        "sections": lead + mid + trail,
    }
