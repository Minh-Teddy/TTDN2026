"""
app/integrations/tools.py — lấy dữ liệu LIVE từ CRM cho luồng trả lời (B3/B4 + v2).

Cổng vào: `gather_crm_facts(bot, text)` — gom dữ kiện CRM nếu bot bật `crm_enabled`,
tenant có kết nối CRM active, và tin nhắn hỏi *tồn kho* / *tra đơn*. `try_crm_answer(bot,
text)` = gather + render template (tương thích ngược).

Nhận diện ý định:
- v2 (settings.crm_router_llm + app "CRM Router" cấu hình): LLM phân loại + trích entity
  (router_llm.classify). Lỗi/none -> fallback keyword v1.
- v1: keyword (`_INVENTORY_KW`/`_ORDER_KW` + regex).

Soạn câu trả lời:
- settings.crm_llm_enrich OFF: trả thẳng template (`render_fallback`), bỏ qua Dify.
- ON: webhook/test-chat GHÉP `render_facts_for_llm(facts)` vào đầu câu hỏi cho Dify soạn,
  rồi `numbers_ok()` đối chiếu số; lệch -> `render_fallback` (template) làm lưới an toàn.

Cô lập tenant: `customer_id` lấy từ `bot.customer_id`, KHÔNG nhận từ input LLM/router.
"""

from __future__ import annotations

import logging
import random
import re
import uuid
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import select

from app.core.config import settings
from app.core.database import session_scope
from app.core.models import Bot, CrmConnection, IntegrationProvider
from app.integrations.base import Capability, ConnectorError, OrderNotFound
from app.integrations.router_llm import classify
from app.integrations.schemas import InventoryItem, OrderInfo
from app.integrations.service import build_connector

logger = logging.getLogger(__name__)

# Từ khoá kích hoạt ý định (fallback v1; lower-case, bắt cả dạng có/không dấu phổ biến).
_INVENTORY_KW = (
    "còn hàng", "con hang", "còn không", "con khong", "còn ko", "tồn kho", "ton kho",
    "còn mấy", "con may", "còn bao nhiêu", "con bao nhieu", "hết hàng", "het hang",
    "còn cái nào", "còn sản phẩm", "còn số lượng",
)
_ORDER_KW = ("đơn", "don hang", "đơn hàng", "mã đơn", "ma don", "vận đơn", "van don", "tra đơn", "kiểm tra đơn")
# Cue khách MUỐN XEM ẢNH THẬT sản phẩm -> kích hoạt gửi kèm image_url (đính kèm ảnh riêng,
# tách khỏi câu trả lời text). Phrase-based (như _INVENTORY_KW) để tránh khớp nhầm từ đơn lẻ
# "hình"/"ảnh" (vd "hình như", "tình hình").
_IMAGE_KW = (
    # --- cho/gửi/show ---
    "cho xem hình", "cho xem ảnh", "cho xem hinh", "cho xem anh",
    "cho em xem hình", "cho em xem ảnh", "cho em xem hinh", "cho em xem anh",
    "cho coi hình", "cho coi ảnh", "coi hình", "coi ảnh",
    "cho xin hình", "cho xin ảnh", "xin hình sản phẩm", "xin ảnh sản phẩm",
    "gửi hình", "gửi ảnh", "gui hinh", "gui anh",
    "show hình", "show ảnh",
    # --- muốn/muon xem ---
    "muốn xem hình", "muốn xem ảnh", "muon xem hinh", "muon xem anh",
    # --- xem + hình/ảnh + bổ nghĩa ---
    "xem hình sản phẩm", "xem ảnh sản phẩm",
    "xem hình ảnh sản phẩm", "xem hinh anh san pham",
    "xem hình thực tế", "xem ảnh thực tế", "xem hinh thuc te", "xem anh thuc te",
    "xem hình thật", "xem ảnh thật", "xem hinh that", "xem anh that",
    "xem hinh",
    # --- hình/ảnh thật / thực tế / gốc (đứng độc lập, đủ cụ thể) ---
    "hình thật", "ảnh thật", "hinh that", "anh that",
    "hình thực tế", "ảnh thực tế",
    "hình gốc", "ảnh gốc",
    # --- hình/ảnh sản phẩm (không cần "xem" phía trước) ---
    "hình sản phẩm", "ảnh sản phẩm", "hình ảnh sản phẩm",
    # --- có hình/ảnh không ---
    "có hình không", "có ảnh không", "co hinh khong", "co anh khong",
    "có hình thật không", "có ảnh thật không",
)
_PHONE_RE = re.compile(r"(?:(?:\+?84)|0)\d{8,10}")
_ORDER_CODE_RE = re.compile(r"\b(?=[A-Za-z0-9-]{4,20}\b)(?=[^\s]*\d)[A-Za-z0-9-]+\b")


# ---------------------------------------------------------------------------
# Dữ kiện CRM (canonical) — đầu ra "gom facts", đầu vào cho LLM/fallback
# ---------------------------------------------------------------------------
@dataclass
class CrmFacts:
    """Dữ kiện sạch gom từ CRM cho 1 lượt hỏi. Số (giá/tồn) là sự thật, ghim cứng."""

    intent: str  # "inventory" | "order"
    # --- inventory ---
    product_name: str | None = None
    sku: str | None = None
    price: Decimal | None = None
    currency: str = "VND"
    usage: str | None = None
    available: bool | None = None
    quantity: int | None = None
    warehouse: str | None = None
    alternatives: list[tuple[str, int]] = field(default_factory=list)  # (tên, sl) — khi hết hàng
    crosssell: list[str] = field(default_factory=list)                 # tên món gợi mua kèm
    image_url: str | None = None   # ảnh sản phẩm (từ CRM) — chỉ gửi khi want_image
    image_urls: list[str] = field(default_factory=list)  # tối đa 3 ảnh (KiotViet); rỗng ở provider khác
    want_image: bool = False       # khách hỏi rõ "cho xem hình" -> gửi kèm ảnh riêng
    need_product_name: bool = False  # hỏi xem hình nhưng CHƯA nêu tên sp cụ thể -> hỏi lại
    needs_clarification: bool = False  # want_image + nhiều SP khớp -> hỏi lại thay vì gửi ảnh ngẫu nhiên
    product_list: list[str] = field(default_factory=list)  # tên các SP để liệt kê khi hỏi lại
    # --- order ---
    order_code: str | None = None
    status_text: str | None = None
    eta: str | None = None
    order_not_found: bool = False
    need_code: bool = False  # hỏi tra đơn nhưng chưa đủ mã + SĐT

    @property
    def image_list(self) -> list[str]:
        """Ảnh thực tế sẽ gửi (tối đa 3): ưu tiên image_urls (KiotViet); provider khác
        chỉ có image_url đơn -> fallback về danh sách 1 ảnh, giữ nguyên hành vi cũ."""
        if self.image_urls:
            return self.image_urls[:3]
        return [self.image_url] if self.image_url else []


async def try_crm_answer(bot: Bot, text: str, history: list[str] | None = None) -> str | None:
    """(Chế độ template) Trả 1 câu từ CRM nếu xử lý được, ngược lại None. Không raise."""
    facts = await gather_crm_facts(bot, text, history=history)
    if facts is None:
        return None
    return render_fallback(facts)


async def gather_crm_facts(
    bot: Bot, text: str, history: list[str] | None = None
) -> CrmFacts | None:
    """Gom dữ kiện CRM cho lượt hỏi. None nếu bot tắt CRM / không phải intent CRM / chưa
    nối CRM / không lấy được dữ liệu. KHÔNG bao giờ raise (fallback Dify).

    history: vài lượt khách nhắn trước đó (cũ→mới) cho anaphora của LLM-router (V2-5).
    """
    if not bot.crm_enabled:
        return None  # bot này đã tắt CRM live-answer -> luôn đi Dify
    try:
        return await _gather(bot.customer_id, text, history=history)
    except Exception:  # noqa: BLE001 — mọi lỗi đều fallback về luồng Dify
        logger.exception("gather_crm_facts lỗi (fallback Dify) customer=%s", bot.customer_id)
        return None


async def _gather(
    customer_id: uuid.UUID, text: str, history: list[str] | None = None
) -> CrmFacts | None:
    # R1: resolve kết nối CRM TRƯỚC. Tenant chưa nối CRM -> trả None NGAY, KHÔNG gọi
    # LLM-router (tránh tốn call cho bot bật crm_enabled nhưng chưa có connection — plan §3.5).
    async with session_scope() as session:
        row = (
            await session.execute(
                select(CrmConnection, IntegrationProvider)
                .join(IntegrationProvider, CrmConnection.provider_id == IntegrationProvider.id)
                .where(
                    CrmConnection.customer_id == customer_id,
                    CrmConnection.is_active.is_(True),
                    CrmConnection.status == "connected",
                )
            )
        ).first()
        if row is None:
            return None  # tenant chưa nối CRM -> Dify (không tốn call router)
        connection, provider = row
        caps = set(provider.capabilities or [])
        connector = build_connector(connection, provider)

    # Đã chắc có CRM -> giờ mới nhận diện ý định (router LLM nếu bật, else keyword).
    intent, product, code, phone = await _detect(text, history)
    if intent is None:
        await connector.aclose()
        return None  # không phải intent CRM -> để Dify trả lời

    try:
        await connector.ensure_token()
        if intent == "order" and Capability.ORDERS in caps:
            return await _gather_order(connector, text, code=code, phone=phone)
        if intent == "inventory" and Capability.INVENTORY in caps:
            want_img = _wants_image(text)
            query = product or _extract_product_query(text)
            # Khách hỏi xem hình nhưng CHƯA nêu tên sản phẩm -> hỏi lại tên thay vì
            # fallback Dify (Dify sẽ không biết cần gửi ảnh).
            if want_img and not query:
                return CrmFacts(
                    intent="inventory",
                    want_image=True,
                    need_product_name=True,
                )
            facts = await _gather_inventory(connector, query, want_image=want_img)
            if facts is not None:
                facts.want_image = want_img
            return facts
        return None
    finally:
        await connector.aclose()


async def _detect(
    text: str, history: list[str] | None = None
) -> tuple[str | None, str | None, str | None, str | None]:
    """Trả (intent, product, order_code, phone). intent ∈ {inventory, order, None}.
    Ưu tiên LLM-router (nếu bật + cấu hình); lỗi/none -> fallback keyword v1.
    history: lượt khách trước đó (cũ→mới) cho anaphora của router."""
    if settings.crm_router_llm:
        r = await classify(text, history)
        if r is not None:
            if r.intent in ("inventory", "order"):
                return r.intent, r.product, r.order_code, r.phone
            if r.intent == "none" and not _wants_image(text):
                return None, None, None, None
            # intent lạ, hoặc "none" nhưng có cue xem hình (router v2 chưa nhận diện
            # case này) -> rơi xuống keyword v1.
    low = text.lower()
    if any(k in low for k in _ORDER_KW) and bool(_PHONE_RE.search(text)):
        return "order", None, None, None
    if any(k in low for k in _INVENTORY_KW) or _wants_image(text):
        return "inventory", None, None, None
    return None, None, None, None


def _wants_image(text: str) -> bool:
    """True nếu khách hỏi RÕ muốn xem hình/ảnh thật sản phẩm (không suy diễn ngầm)."""
    low = text.lower()
    return any(k in low for k in _IMAGE_KW)


async def _gather_inventory(connector, query: str, *, want_image: bool = False) -> CrmFacts | None:
    query = (query or "").strip()
    if not query:
        return None
    # Khi want_image: fetch nhiều hơn để phát hiện nhiều SP khớp
    fetch_size = 5 if want_image else 1
    try:
        page = await connector.search_products(query, page_size=fetch_size)
    except ConnectorError:
        return None
    if not page.items:
        return None  # không khớp sản phẩm nào -> để Dify trả lời

    # Nhiều SP khớp + khách muốn xem ảnh -> hỏi lại thay vì chọn đại 1 cái
    if want_image and len(page.items) > 1:
        names = [p.name for p in page.items if p.name]
        return CrmFacts(intent="inventory", needs_clarification=True, product_list=names)

    p = page.items[0]
    try:
        inv = await connector.check_inventory(p.sku)
    except ConnectorError:
        return None
    facts = CrmFacts(
        intent="inventory",
        product_name=p.name or query,
        sku=p.sku,
        price=p.price,
        currency=p.currency or "VND",
        usage=p.usage or p.description,
        available=inv.available,
        quantity=inv.quantity,
        warehouse=inv.warehouse,
        image_url=p.image_url,
        image_urls=p.image_urls[:3],
    )
    await _attach_suggestions(connector, p, facts)
    return facts


async def _attach_suggestions(connector, product, facts: CrmFacts) -> None:
    """Còn hàng -> vài món cùng danh mục để cross-sell (chỉ tên). Hết hàng -> món thay thế
    CÒN hàng (tối đa 3 call check_inventory). Lỗi -> bỏ qua, không vỡ facts chính."""
    if not getattr(product, "category", None):
        return
    try:
        page = await connector.search_products("", category=product.category, page_size=5)
    except ConnectorError:
        return
    cands = [x for x in page.items if x.sku != product.sku][:3]
    if facts.available and (facts.quantity or 0) > 0:
        facts.crosssell = [x.name for x in cands if x.name][:3]
        return
    for x in cands:
        try:
            iv = await connector.check_inventory(x.sku)
        except ConnectorError:
            continue
        if iv.available and iv.quantity > 0 and x.name:
            facts.alternatives.append((x.name, iv.quantity))


async def _gather_order(connector, text: str, *, code: str | None = None, phone: str | None = None) -> CrmFacts | None:
    if not phone:
        m = _PHONE_RE.search(text)
        phone = m.group(0) if m else None
    if not code:
        for m in _ORDER_CODE_RE.finditer(text):
            token = m.group(0)
            if token != phone and not _PHONE_RE.fullmatch(token):
                code = token
                break
    if not (code and phone):
        return CrmFacts(intent="order", need_code=True)  # thiếu mã/SĐT -> mời cung cấp
    try:
        order = await connector.lookup_order(code, phone)
    except OrderNotFound:
        return CrmFacts(intent="order", order_not_found=True)
    except ConnectorError:
        return None  # lỗi hệ thống -> để Dify trả lời chung
    return CrmFacts(
        intent="order",
        order_code=order.order_code,
        status_text=order.status_text or order.status,
        eta=order.eta,
    )


def _extract_product_query(text: str) -> str:
    """Bỏ cụm từ khoá hỏi tồn kho, lấy phần còn lại làm tên sản phẩm cần tra (fallback v1)."""
    q = text.lower()
    for kw in _INVENTORY_KW + _IMAGE_KW:
        q = q.replace(kw, " ")
    for noise in ("shop ơi", "cho hỏi", "cho mình hỏi", "ạ", "vậy", "không", "ko", "?", "sản phẩm", "còn", "nha", "nhé"):
        q = q.replace(noise, " ")
    q = re.sub(r"\s+", " ", q).strip()
    return q


# ---------------------------------------------------------------------------
# Render facts -> khối chỉ thị + <live> để GHÉP vào đầu câu hỏi gửi Dify (cách B)
# ---------------------------------------------------------------------------
_LLM_INSTRUCTION = (
    "[Hệ thống cung cấp DỮ LIỆU LIVE giữa <live></live> bên dưới. Dùng ĐÚNG các con số "
    "(giá/tồn/tình trạng/ETA), TUYỆT ĐỐI không bịa hay làm tròn. Hãy tư vấn nhiệt tình, "
    "mời chào, gợi ý sản phẩm phù hợp/mua kèm; nếu hết hàng thì khéo léo giới thiệu sản "
    "phẩm thay thế; chốt mềm và mời khách để lại SĐT; KHÔNG tự tạo đơn.]"
)


def render_facts_for_llm(facts: CrmFacts) -> str:
    """Khối chỉ thị + <live> để GHÉP vào ĐẦU câu hỏi gửi Dify (không cần khai biến Dify)."""
    # Trường hợp đặc biệt: khách hỏi xem hình nhưng CHƯA nêu tên sản phẩm cụ thể.
    # Trả chỉ thị riêng để LLM hỏi lại — không render inventory rỗng.
    if facts.intent == "inventory" and facts.need_product_name:
        return (
            _LLM_INSTRUCTION
            + "\n<live>\n"
            + "Khách muốn xem hình sản phẩm nhưng CHƯA nêu tên sản phẩm cụ thể. "
            "Hãy hỏi lại tên sản phẩm một cách thân thiện, ngắn gọn. "
            "KHÔNG liệt kê sản phẩm đại trà, chỉ hỏi tên để tìm đúng ảnh."
            + "\n</live>"
        )
    lines: list[str] = []
    if facts.intent == "inventory":
        # Query khớp nhiều SP khi khách muốn xem ảnh -> yêu cầu LLM hỏi lại
        if facts.needs_clarification and facts.product_list:
            names = ", ".join(facts.product_list)
            lines.append(
                f"Khách muốn xem ảnh nhưng query khớp nhiều sản phẩm: {names}. "
                "Hãy liệt kê các tên sản phẩm trên và hỏi lại anh/chị muốn xem ảnh sản phẩm nào, "
                "KHÔNG tự chọn đại một sản phẩm."
            )
            return _LLM_INSTRUCTION + "\n<live>\n" + "\n".join(lines) + "\n</live>"
        head = f"Sản phẩm: {facts.product_name}"
        if facts.sku:
            head += f" (mã {facts.sku})"
        lines.append(head)
        if facts.price is not None:
            lines.append(f"Giá: {int(facts.price)} {facts.currency}")
        if facts.usage:
            lines.append(f"Công dụng/mô tả: {facts.usage}")
        if facts.available and (facts.quantity or 0) > 0:
            stock = f"Tồn kho: CÒN HÀNG, số lượng {facts.quantity}"
            if facts.warehouse:
                stock += f" (kho {facts.warehouse})"
            lines.append(stock)
        elif facts.available:
            lines.append("Tồn kho: CÒN HÀNG")
        else:
            lines.append("Tồn kho: HẾT HÀNG")
        if facts.alternatives:
            alt = "; ".join(f"{n} (còn {q})" for n, q in facts.alternatives)
            lines.append(f"Sản phẩm thay thế còn hàng: {alt}")
        if facts.crosssell:
            lines.append(f"Gợi ý mua kèm: {', '.join(facts.crosssell)}")
        if facts.want_image:
            if facts.image_list:
                lines.append(
                    "Khách hỏi xem hình — hệ thống sẽ TỰ ĐỘNG gửi kèm ảnh sản phẩm ngay "
                    "sau câu trả lời này. KHÔNG nói bạn không gửi được hình, KHÔNG cần mô tả "
                    "lại đây là ảnh gì."
                )
            else:
                lines.append(
                    "Khách hỏi xem hình nhưng sản phẩm này CHƯA có ảnh trong hệ thống — xin "
                    "lỗi khéo, mời khách ra cửa hàng/xem trực tiếp, KHÔNG bịa là đã gửi ảnh."
                )
    elif facts.intent == "order":
        if facts.need_code:
            lines.append("Khách muốn tra đơn nhưng CHƯA đủ mã đơn + SĐT. Hãy lịch sự xin "
                         "mã đơn kèm SĐT/email đặt hàng để tra giúp.")
        elif facts.order_not_found:
            lines.append("Kết quả: KHÔNG tìm thấy đơn khớp mã + SĐT. Mời khách kiểm tra lại.")
        else:
            lines.append(f"Đơn: {facts.order_code}")
            lines.append(f"Trạng thái: {facts.status_text}")
            if facts.eta:
                lines.append(f"Dự kiến giao: {facts.eta}")
    return _LLM_INSTRUCTION + "\n<live>\n" + "\n".join(lines) + "\n</live>"


# ---------------------------------------------------------------------------
# Guardrail: số trong câu LLM phải khớp facts (chống bịa giá/tồn)
# ---------------------------------------------------------------------------
_QTY_RE = re.compile(
    r"(\d{1,6})\s*(?:cái|chiếc|sản phẩm|sp|món|hộp|chai|lọ|tuýp|cuốn|đôi|bộ|gói)",
    re.IGNORECASE,
)
_PRICE_RE = re.compile(r"(\d[\d.,]*)\s*(₫|đ|vnd|đồng|k|nghìn|ngàn|tr|triệu)", re.IGNORECASE)


def _parse_price_token(num_str: str, unit: str) -> int | None:
    """Chuẩn hoá '250.000đ'/'250k'/'1,5 triệu' -> số nguyên VND. Không chắc -> None."""
    unit = unit.lower()
    s = num_str.strip()
    try:
        if unit in ("tr", "triệu"):
            has_dec = bool(re.search(r"[.,]\d{1,2}$", s))
            v = float(s.replace(".", "").replace(",", ".")) if has_dec else float(re.sub(r"[.,]", "", s))
            return int(round(v * 1_000_000))
        if unit in ("k", "nghìn", "ngàn"):
            return int(re.sub(r"[.,]", "", s)) * 1_000
        return int(re.sub(r"[.,]", "", s))  # đ/₫/vnd/đồng: dấu là phân tách nghìn
    except ValueError:
        return None


def numbers_ok(answer: str, facts: CrmFacts) -> bool:
    """True nếu câu LLM không mâu thuẫn số liệu facts. Bảo thủ: nghi ngờ -> False (fallback)."""
    if facts.intent != "inventory":
        return True  # order: chỉ có text/ngày, không có số tồn/giá để bịa

    allowed_qty: set[int] = set()
    if facts.quantity is not None:
        allowed_qty.add(int(facts.quantity))
    for _, q in facts.alternatives:
        allowed_qty.add(int(q))
    for m in _QTY_RE.finditer(answer):
        try:
            n = int(m.group(1))
        except ValueError:
            continue
        if n not in allowed_qty:
            return False

    if facts.price is not None:
        try:
            allowed_price = int(facts.price)
        except (TypeError, ValueError):
            allowed_price = None
        if allowed_price is not None:
            for m in _PRICE_RE.finditer(answer):
                v = _parse_price_token(m.group(1), m.group(2))
                if v is not None and v != allowed_price:
                    return False
    return True


# ---------------------------------------------------------------------------
# Fallback: câu template tĩnh (cũng là câu trả lời ở chế độ crm_llm_enrich OFF)
# ---------------------------------------------------------------------------
def render_fallback(facts: CrmFacts) -> str:
    """Câu trả lời an toàn từ template (số lấy thẳng từ facts, không qua LLM)."""
    if facts.intent == "inventory":
        # Khách hỏi xem hình nhưng chưa nêu tên SP -> hỏi lại tên
        if facts.need_product_name:
            return _pick(_ASK_PRODUCT_NAME_TEMPLATES)
        # Khách hỏi ảnh nhưng query khớp nhiều SP -> liệt kê, hỏi lại
        if facts.needs_clarification and facts.product_list:
            names = ", ".join(facts.product_list)
            return (
                f"Dạ bên em có các sản phẩm sau anh/chị có thể xem ảnh: {names}. "
                "Anh/chị muốn xem ảnh sản phẩm nào ạ? 😊"
            )
        inv = InventoryItem(
            sku=facts.sku or "",
            available=bool(facts.available),
            quantity=facts.quantity or 0,
            warehouse=facts.warehouse,
        )
        msg = _format_inventory(facts.product_name or "", inv)
        if facts.alternatives:
            names = ", ".join(n for n, _ in facts.alternatives)
            msg += f" Anh/chị tham khảo thêm {names} cũng đang còn hàng nha ạ 😊"
        if facts.want_image:
            if facts.image_list:
                msg += f" Dạ đây là ảnh {facts.product_name or 'sản phẩm'} bên em gửi anh/chị xem ạ 📸"
            else:
                msg += " Dạ sản phẩm này shop chưa có ảnh cập nhật, anh/chị thông cảm giúp em nha 🙏"
        return msg
    if facts.intent == "order":
        if facts.need_code:
            return _pick(_ASK_ORDER_CODE_TEMPLATES)
        if facts.order_not_found:
            return _pick(_ORDER_NOT_FOUND_TEMPLATES)
        o = OrderInfo(
            order_code=facts.order_code or "",
            status=facts.status_text or "unknown",
            status_text=facts.status_text,
            eta=facts.eta,
        )
        return _format_order(o)
    return ""


def _pick(templates: tuple[str, ...], **kwargs) -> str:
    """Chọn ngẫu nhiên 1 trong nhiều câu mẫu — tránh trả lời y nguyên mỗi lần."""
    return random.choice(templates).format(**kwargs)


# Văn phong: lịch sự + trẻ trung/năng động, có emoji nhẹ. Số liệu luôn lấy từ dữ liệu
# live — ở chế độ fallback KHÔNG để LLM diễn giải (lưới an toàn khi guardrail bắt LLM bịa).
_INVENTORY_IN_STOCK_QTY_TEMPLATES = (
    "Dạ {name} bên em còn {qty} sản phẩm nha, anh/chị chốt đơn sớm để giữ hàng ạ 📦",
    "{name} vẫn còn {qty} cái trong kho ạ, lấy luôn kẻo hết nha 😊",
    "Dạ còn {qty} sản phẩm {name} ạ, anh/chị muốn lấy mấy cái để em giữ hàng giúp nhé ✅",
    "{name} hiện còn {qty} sản phẩm, anh/chị inbox số lượng cần lấy em chốt đơn ngay ạ 🛍️",
    "Báo tin vui nè, {name} còn {qty} sản phẩm ạ, đặt sớm để không lỡ hàng đẹp nha 😉",
)
_INVENTORY_IN_STOCK_TEMPLATES = (
    "Dạ {name} hiện vẫn còn hàng ạ, anh/chị yên tâm đặt nha 😊",
    "{name} bên em vẫn còn nhé, anh/chị cứ chốt đơn em xử lý ngay ạ ✅",
    "Dạ còn hàng {name} ạ, lấy liền không lo hết hàng nha 🛍️",
)
_INVENTORY_OUT_OF_STOCK_TEMPLATES = (
    "Dạ {name} mình tạm hết hàng rồi ạ 😢 Anh/chị để lại thông tin, có hàng em báo ngay nha!",
    "Hic, {name} hết hàng tạm thời ạ. Anh/chị chờ shop nhập thêm, có là em ping liền 📦",
    "{name} đang hết hàng ạ, để lại SĐT giúp em, có hàng mới em nhắn ngay nha 🙏",
)

_ASK_PRODUCT_NAME_TEMPLATES = (
    "Bạn muốn xem hình sản phẩm nào ạ? Cho em tên sản phẩm để em tìm ảnh gửi liền nha 📸",
    "Dạ anh/chị muốn xem hình sản phẩm nào vậy ạ? Cho em biết tên là em gửi ngay 😊",
    "Shop có nhiều sản phẩm lắm, anh/chị cho em biết muốn xem hình món nào để em gửi ảnh thực tế nha 🛍️",
)
_ASK_ORDER_CODE_TEMPLATES = (
    "Anh/chị cho em xin mã đơn kèm số điện thoại đặt hàng để em kiểm tra giúp nha ạ 😊",
    "Dạ để em tra đơn nhanh, anh/chị gửi giúp em mã đơn + SĐT đặt hàng nhé 📦",
)
_ORDER_NOT_FOUND_TEMPLATES = (
    "Em chưa tìm thấy đơn khớp mã + SĐT ạ. Anh/chị xem lại giúp em nha 🙏",
    "Dạ không khớp được đơn nào với thông tin này, anh/chị kiểm tra lại mã đơn/SĐT giúp em ạ.",
)
_ORDER_STATUS_TEMPLATES = (
    "Dạ đơn {order_code} hiện đang: {status} ạ.",
    "Đơn {order_code} của anh/chị giờ đang ở bước: {status} nha 📦",
    "Cập nhật nhanh nè, đơn {order_code}: {status} ạ.",
)
_ORDER_ETA_TEMPLATES = (
    " Dự kiến giao {eta} ạ 🚚",
    " Em ước tính khoảng {eta} là tới tay anh/chị nha.",
)


def _format_inventory(name: str, inv: InventoryItem) -> str:
    if inv.available and inv.quantity > 0:
        return _pick(_INVENTORY_IN_STOCK_QTY_TEMPLATES, name=name, qty=inv.quantity)
    if inv.available:
        return _pick(_INVENTORY_IN_STOCK_TEMPLATES, name=name)
    return _pick(_INVENTORY_OUT_OF_STOCK_TEMPLATES, name=name)


def _format_order(o: OrderInfo) -> str:
    status = o.status_text or o.status
    msg = _pick(_ORDER_STATUS_TEMPLATES, order_code=o.order_code, status=status)
    if o.eta:
        msg += _pick(_ORDER_ETA_TEMPLATES, eta=o.eta)
    return msg
