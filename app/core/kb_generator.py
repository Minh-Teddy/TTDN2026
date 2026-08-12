"""
app/core/kb_generator.py — sinh tài liệu KB từ câu trả lời phỏng vấn (KB Intake).

Hai chế độ (tự chọn theo cấu hình):
  1) AI (khuyến nghị): gọi app Dify "KB Generator" qua Service API
     qua provider native -> biên tập câu trả lời thô thành bộ tài liệu
     Q&A sạch + tự sinh thêm câu khách hay hỏi.
  2) Fallback ghép template (khi chưa cấu hình key, hoặc AI lỗi): ghép answers
     theo section thành tài liệu Markdown — KHÔNG bịa thêm gì.

Tuân thủ §9 KE_HOACH_KB_INTAKE.md:
  - Prompt CẤM bịa số liệu/giá; thiếu -> "liên hệ hotline".
  - Parse JSON từ LLM lỏng lẻo: bóc ```json fences + try/except; fail -> 1 document
    "Tổng hợp" (không vỡ luồng).
  - Không AI thì vẫn chạy được (fallback).

Đầu ra chung: list[dict] = [{"title": str, "content": str(markdown)}].
"""

from __future__ import annotations

import json
import logging
import re

from app.core.config import settings
from app.core.native_llm import native_llm_client

logger = logging.getLogger(__name__)


def kbgen_configured() -> bool:
    """Có cấu hình app KB Generator (AI) hay không."""
    return bool(settings.groq_api_key or settings.gemini_api_key)


# ---------------------------------------------------------------------------
# Render answers -> Markdown (dùng cho prompt AI và cho fallback template)
# ---------------------------------------------------------------------------


def _is_blank(v) -> bool:
    if v is None:
        return True
    if isinstance(v, str):
        return v.strip() == ""
    if isinstance(v, (list, dict)):
        return len(v) == 0
    return False


def _render_value(q: dict, value) -> str:
    """Render giá trị 1 câu trả lời thành text/markdown. Bỏ phần trống."""
    qtype = q.get("type", "text")

    if qtype == "repeater":
        rows = value if isinstance(value, list) else []
        fields = q.get("fields", [])
        field_ids = [f.get("id") for f in fields]
        # FAQ (có cả q + a) -> render dạng Hỏi/Đáp
        if "q" in field_ids and "a" in field_ids:
            parts = []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                ques = str(row.get("q", "")).strip()
                ans = str(row.get("a", "")).strip()
                if ques or ans:
                    parts.append(f"- Hỏi: {ques}\n  Đáp: {ans}")
            return "\n".join(parts)
        # repeater thường (bảng giá/dịch vụ) -> mỗi dòng 1 bullet
        labels = {f.get("id"): f.get("label", f.get("id")) for f in fields}
        parts = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            cells = [
                f"{labels.get(k, k)}: {str(v).strip()}"
                for k, v in row.items()
                if not _is_blank(v)
            ]
            if cells:
                parts.append("- " + "; ".join(cells))
        return "\n".join(parts)

    if qtype == "multiselect":
        items = value if isinstance(value, list) else [value]
        return ", ".join(str(x).strip() for x in items if not _is_blank(x))

    return str(value).strip()


def _render_section(section: dict, answers: dict) -> str:
    """Markdown 1 section (bỏ câu trống). Trả "" nếu section không có câu nào."""
    lines: list[str] = []
    for q in section.get("questions", []):
        qid = q.get("id")
        val = answers.get(qid)
        if _is_blank(val):
            continue
        rendered = _render_value(q, val)
        if _is_blank(rendered):
            continue
        if q.get("type") in ("repeater", "textarea", "multiselect"):
            lines.append(f"**{q.get('label', qid)}:**\n{rendered}")
        else:
            lines.append(f"**{q.get('label', qid)}:** {rendered}")
    if not lines:
        return ""
    return f"### {section.get('title', '')}\n" + "\n\n".join(lines)


def answers_to_markdown(schema: dict, answers: dict) -> str:
    """Toàn bộ answers -> Markdown dễ đọc (đưa vào prompt AI)."""
    blocks = [
        _render_section(s, answers)
        for s in schema.get("sections", [])
    ]
    return "\n\n".join(b for b in blocks if b)


# ---------------------------------------------------------------------------
# Chế độ AI — gọi app Dify "KB Generator"
# ---------------------------------------------------------------------------


def build_prompt(industry_label: str, tone_label: str, answers_md: str) -> str:
    return (
        "Bạn là biên tập viên tài liệu chăm sóc khách hàng. Dưới đây là thông tin "
        f"thô do chủ một cơ sở **{industry_label}** cung cấp. Hãy biên tập thành bộ "
        "tài liệu để chatbot dùng trả lời khách, theo đúng yêu cầu:\n"
        "1. Tách thành các tài liệu: \"Giới thiệu cơ sở\", \"Dịch vụ & bảng giá\", "
        "\"Chính sách\", \"Câu hỏi thường gặp (FAQ)\". Bỏ qua tài liệu nếu hoàn toàn "
        "không có dữ liệu liên quan.\n"
        "2. FAQ: viết dạng cặp \"Hỏi:/Đáp:\". TỰ SINH THÊM các câu khách hay hỏi suy "
        "ra từ thông tin ĐÃ CÓ (giá, thời gian, đặt lịch, địa chỉ, ưu đãi...), ít "
        "nhất 8 cặp.\n"
        f"3. Văn phong: {tone_label}, ngắn gọn, đúng thông tin được cung cấp. "
        "TUYỆT ĐỐI KHÔNG bịa số liệu/giá/chính sách không có trong dữ liệu; nếu "
        "thiếu thông tin thì ghi \"Vui lòng liên hệ hotline để được tư vấn\".\n"
        "4. CHỈ trả về JSON đúng định dạng sau, KHÔNG kèm lời dẫn, KHÔNG giải thích:\n"
        "[{\"title\": \"...\", \"content\": \"... (markdown)\"}]\n\n"
        "--- DỮ LIỆU THÔ ---\n"
        f"{answers_md}"
    )


_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)


def parse_documents(raw: str) -> list[dict]:
    """Bóc JSON [{title,content}] từ output LLM. Lỏng lẻo -> 1 document tổng hợp."""
    text = (raw or "").strip()
    if not text:
        return []
    m = _FENCE.search(text)
    if m:
        text = m.group(1).strip()
    else:
        # cắt từ dấu '[' đầu tiên (phòng khi model thêm lời dẫn)
        i = text.find("[")
        if i > 0:
            text = text[i:]

    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        data = None

    if isinstance(data, list):
        out: list[dict] = []
        for it in data:
            if isinstance(it, dict) and not _is_blank(it.get("content")):
                out.append(
                    {
                        "title": (str(it.get("title") or "Tài liệu")).strip()[:255],
                        "content": str(it["content"]).strip(),
                    }
                )
        if out:
            return out

    # §9 risk #4: parse fail -> giữ nguyên nội dung làm 1 document, không vỡ luồng.
    logger.warning("KB Generator: không parse được JSON, dùng nguyên văn làm 1 document.")
    return [{"title": "Tổng hợp thông tin", "content": (raw or "").strip()}]


# ---------------------------------------------------------------------------
# Chế độ fallback — ghép template (không AI, không bịa)
# ---------------------------------------------------------------------------


def build_template_documents(schema: dict, answers: dict) -> list[dict]:
    """Mỗi section có dữ liệu -> 1 document Markdown. Chỉ dùng đúng answers."""
    docs: list[dict] = []
    for section in schema.get("sections", []):
        body = _render_section(section, answers)
        if not body:
            continue
        # bỏ dòng "### Tiêu đề" đầu (đã thành title của doc)
        lines = body.split("\n", 1)
        content = lines[1] if len(lines) > 1 else body
        docs.append(
            {"title": (section.get("title") or "Thông tin").strip()[:255], "content": content.strip()}
        )
    return docs


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


async def generate_documents(
    schema: dict, answers: dict, *, industry_label: str, tone_label: str
) -> list[dict]:
    """Trả list[{title, content}]. Ưu tiên AI; lỗi/chưa cấu hình -> fallback template."""
    answers_md = answers_to_markdown(schema, answers)
    if not answers_md.strip():
        return []

    if True:
        try:
            from app.core.native_rag import generate_text

            raw = await generate_text(build_prompt(industry_label, tone_label, answers_md))
            docs = parse_documents(raw)
            if docs:
                return docs
            logger.warning("KB Generator native trả rỗng -> fallback template.")
        except Exception:  # noqa: BLE001 - fallback bảo toàn dữ liệu phỏng vấn
            logger.exception("KB Generator native lỗi -> fallback template.")
        return build_template_documents(schema, answers)

    if kbgen_configured():
        try:
            prompt = build_prompt(industry_label, tone_label, answers_md)
            res = await native_llm_client.chat(
                user_message=prompt,
                user_id="kbgen",
                inputs=None,
                api_key=None,
            )
            docs = parse_documents(res.answer)
            if docs:
                return docs
            logger.warning("KB Generator (AI) trả rỗng -> fallback template.")
        except Exception:  # noqa: BLE001 - lỗi AI không được chặn luồng (có fallback)
            logger.exception("KB Generator (AI) lỗi -> fallback template.")

    return build_template_documents(schema, answers)
