"""
app/integrations/router_llm.py

Định tuyến CRM v2 — nhận diện ý định bằng LLM thay cho keyword
(KE_HOACH_CRM_ROUTER_AGENT_V2.md). Gọi app Dify "CRM Router" (Chatflow trả JSON), parse
`{intent, product, order_code, phone}`. Mọi lỗi/parse-fail -> None để caller (tools._detect)
fallback keyword v1.

Cô lập tenant: router CHỈ nhận văn bản khách, KHÔNG nhận `customer_id` (resolve ở backend).
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass

from app.core.config import settings
from app.core.native_llm import native_llm_client

logger = logging.getLogger(__name__)

_FENCE = re.compile(r"```(?:json)?\s*(.+?)\s*```", re.DOTALL)
_VALID_INTENTS = {"inventory", "order", "none"}


@dataclass
class RouterResult:
    intent: str                       # inventory | order | none
    product: str | None = None        # tên/đặc điểm sản phẩm (intent=inventory)
    order_code: str | None = None     # mã đơn (intent=order)
    phone: str | None = None          # SĐT hoặc email (intent=order)


def router_configured() -> bool:
    return bool(settings.groq_api_key or settings.gemini_api_key)


def build_router_prompt(text: str, history: list[str] | None = None) -> str:
    """Tin nhắn gửi app router. Chỉ thị phân loại đã baked trong app (build_crm_router_dsl).

    history: vài lượt khách nhắn TRƯỚC ĐÓ (cũ→mới) — chỉ để resolve anaphora
    ("cái áo lúc nãy", "còn cái kia không"). Bộ phân loại KHÔNG trả lời, chỉ phân loại
    TIN HIỆN TẠI; history là ngữ cảnh phụ.
    """
    if history:
        ctx = "\n".join(f"- {h}" for h in history[-3:] if h)
        if ctx:
            return (
                "Vài lượt khách nhắn TRƯỚC ĐÓ (cũ→mới), CHỈ để hiểu ngữ cảnh "
                "(vd 'cái áo lúc nãy'):\n"
                f"{ctx}\n\n"
                f"TIN HIỆN TẠI cần phân loại, CHỈ trả JSON:\n{text}"
            )
    return f"Phân loại tin nhắn khách sau và CHỈ trả JSON:\n{text}"


def _clean(v) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return s or None


def parse_router(raw: str) -> RouterResult | None:
    """Bóc JSON từ output LLM (lỏng lẻo: cắt ```fence``` hoặc từ dấu '{'). Fail -> None."""
    text = (raw or "").strip()
    if not text:
        return None
    m = _FENCE.search(text)
    if m:
        text = m.group(1).strip()
    else:
        i = text.find("{")
        if i > 0:
            text = text[i:]
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    intent = str(data.get("intent") or "none").strip().lower()
    if intent not in _VALID_INTENTS:
        intent = "none"
    return RouterResult(
        intent=intent,
        product=_clean(data.get("product")),
        order_code=_clean(data.get("order_code")),
        phone=_clean(data.get("phone")),
    )


async def classify(text: str, history: list[str] | None = None) -> RouterResult | None:
    """Gọi app CRM Router. None nếu chưa cấu hình/lỗi/parse-fail -> caller fallback keyword.

    history: các lượt khách nhắn trước đó (cũ→mới) cho anaphora (V2-5). Không bắt buộc.
    """
    if not router_configured():
        return None
    try:
        res = await native_llm_client.chat(
            user_message=build_router_prompt(text, history),
            user_id="crm-router",
            inputs=None,
            api_key=None,
        )
        return parse_router(res.answer)
    except Exception:  # noqa: BLE001 - lỗi router không chặn luồng (fallback keyword)
        logger.exception("CRM router lỗi -> fallback keyword")
        return None
