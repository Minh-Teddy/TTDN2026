"""
app/core/intake_schema_generator.py — AI gợi ý câu hỏi ĐẶC THÙ theo ngành.

Sử dụng LLM native để sinh cấu trúc câu hỏi theo ngành.
phần ĐẶC THÙ ngành (Dịch vụ/giá, Chính sách, chuyên môn); KHÔNG sinh lại Thông tin
cơ sở / FAQ / Giọng nói (đã ở khối chung). Trả về list[section]; endpoint admin sẽ
validate + chặn trùng id với khối chung trước khi cho lưu. Parse JSON phòng thủ.
"""

from __future__ import annotations

import json
import logging
import re

from app.core.config import settings
from app.core.native_llm import native_llm_client

logger = logging.getLogger(__name__)

_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)


def configured() -> bool:
    return bool(settings.groq_api_key or settings.gemini_api_key)


def _build_prompt(industry_name: str, hint: str | None) -> str:
    extra = f"\nGợi ý thêm từ admin: {hint}" if hint else ""
    return (
        f"Sinh các câu hỏi ĐẶC THÙ cho cơ sở ngành \"{industry_name}\" để hệ thống "
        "onboarding chatbot chăm sóc khách hàng. Trả về JSON là MẢNG các 'section':\n"
        '[{"id":"...","title":"...","required":false,"questions":['
        '{"id":"...","label":"...","type":"text|textarea|number|tel|select|multiselect|repeater",'
        '"required":false,"placeholder":"...","options":["..."],'
        '"fields":[{"id":"...","label":"...","type":"text"}]}]}]\n'
        "Yêu cầu:\n"
        "- Gồm các nhóm: Sản phẩm/Dịch vụ & bảng giá (dùng repeater), Chính sách đặc thù, "
        "và câu chuyên môn của ngành (nếu có).\n"
        "- TUYỆT ĐỐI KHÔNG thêm: Thông tin cơ sở (tên/địa chỉ/giờ/hotline), FAQ, Giọng nói "
        "— các phần này đã có sẵn ở khối chung.\n"
        "- 'id' viết không dấu, snake_case, duy nhất. 'options' chỉ cho select/multiselect; "
        "'fields' chỉ cho repeater.\n"
        "- CHỈ trả JSON, không kèm lời dẫn."
        f"{extra}"
    )


def _parse_sections(raw: str) -> list:
    text = (raw or "").strip()
    if not text:
        return []
    m = _FENCE.search(text)
    if m:
        text = m.group(1).strip()
    else:
        i = text.find("[")
        j = text.rfind("]")
        if 0 <= i < j:
            text = text[i:j + 1]
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return []
    if isinstance(data, dict):
        data = data.get("sections") or data.get("data") or []
    return data if isinstance(data, list) else []


async def generate_industry_sections(industry_name: str, hint: str | None = None) -> list:
    """Trả list[section] gợi ý. Chưa cấu hình AI -> trả []. Lỗi -> trả []."""
    if not configured():
        return []
    try:
        res = await native_llm_client.chat(
            user_message=_build_prompt(industry_name, hint),
            user_id="schemagen",
            inputs=None,
            api_key=None,
        )
        return _parse_sections(res.answer)
    except Exception:  # noqa: BLE001 - lỗi AI không chặn (endpoint báo rỗng)
        logger.exception("generate_industry_sections lỗi")
        return []
