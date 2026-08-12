"""
app/admin/services/prompt_builder.py

Biến cấu hình form của khách -> dict `inputs` truyền vào app Dify CHUNG.

QUAN TRỌNG: các khoá trong dict trả về (bot_persona, shop_name, shop_info,
qa_content) PHẢI TRÙNG TÊN BIẾN đã khai báo trong app Dify (mục 9 kế hoạch).

Gọi lại mỗi khi khách tạo/sửa bot, rồi lưu kết quả vào bot.dify_inputs.
Vì dùng app chung nên KHÔNG gọi Dify ở đây — chỉ dựng dict để lưu DB.
"""

from __future__ import annotations

from typing import Any

TONE_MAP = {
    "than_thien": "trợ lý bán hàng thân thiện, gần gũi, xưng shop-mình",
    "chuyen_nghiep": "trợ lý bán hàng lịch sự, chuyên nghiệp, chuẩn mực",
    "nhe_nhang": "trợ lý bán hàng nhẹ nhàng, điềm đạm, từ tốn, lịch sự",
    "tre_trung": "trợ lý bán hàng trẻ trung, dùng emoji vừa phải",
}


def build_inputs(bot: Any) -> dict[str, str]:
    """Nhận một Bot (ORM) -> dict inputs cho Dify."""
    qa_pairs = bot.qa_pairs or []
    qa_content = "\n".join(
        f"- Khi khách hỏi '{p.get('q', '')}', trả lời: '{p.get('a', '')}'"
        for p in qa_pairs
        if isinstance(p, dict)
    )

    info = bot.shop_info or {}
    shop_info = (
        f"Giờ mở cửa: {info.get('hours', '')}. "
        f"Địa chỉ: {info.get('address', '')}. "
        f"Hotline: {info.get('phone', '')}. "
        f"Website: {info.get('website', '')}"
    )

    persona = TONE_MAP.get(bot.tone, TONE_MAP["than_thien"])
    persona += f", cho cửa hàng kinh doanh {bot.industry or ''}"
    xung_ho = (info.get("persona") or "").strip()
    if xung_ho:
        persona += f". Tên/xưng hô của trợ lý: {xung_ho}"

    return {
        "bot_persona": persona,
        "shop_name": bot.name,
        "shop_info": shop_info,
        "qa_content": qa_content,
    }
