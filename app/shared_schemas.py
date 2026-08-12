"""
app/shared_schemas.py

Pydantic schemas dùng chung (chủ yếu cho admin API). Pydantic v2.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Tone = Literal["than_thien", "chuyen_nghiep", "nhe_nhang", "tre_trung"]
BotStatus = Literal["draft", "active", "paused"]


# ===== Auth =====

PHONE_PATTERN = r"^(0|\+84)\d{9,10}$"


class CustomerRegister(BaseModel):
    email: str = Field(..., max_length=255)
    password: str = Field(..., min_length=6, max_length=128)
    name: str | None = Field(default=None, max_length=255)
    # Bắt buộc để nhận cảnh báo hạn mức tin nhắn qua Zalo — xem
    # app.services.zalo_alert_dispatch.
    phone: str = Field(..., pattern=PHONE_PATTERN, max_length=20)


class CustomerLogin(BaseModel):
    email: str
    password: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


class CustomerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    name: str | None = None
    phone: str | None = None
    is_admin: bool = False


class CustomerProfileUpdate(BaseModel):
    """Khách tự cập nhật số điện thoại nhận cảnh báo (khách đăng ký trước khi
    trường này bắt buộc chưa có số)."""

    phone: str = Field(..., pattern=PHONE_PATTERN, max_length=20)


# ===== Bot config =====

class QAPair(BaseModel):
    q: str
    a: str


class ShopInfo(BaseModel):
    hours: str = ""
    address: str = ""
    phone: str = ""
    website: str = ""
    persona: str = ""  # tên/xưng hô của trợ lý (VD: "em Lotus, xưng em gọi khách mình")


class BotCreate(BaseModel):
    name: str = Field(..., max_length=255)
    industry: str | None = Field(default=None, max_length=255)
    tone: Tone = "than_thien"
    shop_info: ShopInfo = Field(default_factory=ShopInfo)
    qa_pairs: list[QAPair] = Field(default_factory=list)


class BotUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=255)
    industry: str | None = Field(default=None, max_length=255)
    tone: Tone | None = None
    shop_info: ShopInfo | None = None
    qa_pairs: list[QAPair] | None = None


class BotStatusUpdate(BaseModel):
    status: BotStatus


class BotProviderUpdate(BaseModel):
    """Khách tự đổi nhà cung cấp AI cho bot (dedicated) — key khớp
    app.core.config.settings.ai_provider_catalog[].key (vd "gemini", "groq")."""

    llm_provider: str = Field(..., max_length=50)


class BotOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    customer_id: uuid.UUID
    name: str
    industry: str | None = None
    tone: str
    shop_info: dict | None = Field(default_factory=dict)
    qa_pairs: list | None = Field(default_factory=list)
    dify_inputs: dict | None = Field(default_factory=dict)
    bot_mode: str | None = "shared"
    provision_status: str | None = "pending"
    # Nhà cung cấp AI khách đã chọn cho bot này (catalog key). NULL = dùng mặc định của gói.
    llm_provider: str | None = None
    status: str
    reply_schedule: dict | None = Field(default_factory=dict)
    updated_at: datetime | None = None


# ===== Lịch giờ-hoạt-động + trả lời dự phòng (người trực) =====

class TelegramConnectIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    token: str = Field(..., min_length=10, max_length=256)


class TelegramLinkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    bot_id: uuid.UUID
    telegram_bot_id: int
    bot_username: str | None = None
    bot_name: str | None = None
    status: str
    last_error: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ReplyScheduleIn(BaseModel):
    """Lịch per-bot. windows = {thứ: [[start,end]...]}; start>=end -> vắt qua nửa đêm.

    Validate ngữ nghĩa (HH:MM, khoá thứ, khoảng giờ, biên giá trị) ở core.schedule.validate_schedule.
    """

    enabled: bool = False
    timezone: str = "Asia/Ho_Chi_Minh"
    fallback_minutes: int = Field(default=5, ge=1, le=120)
    takeover_window_minutes: int = Field(default=30, ge=1, le=180)
    # vd {"mon": [["17:00","06:00"]], "wed": [["08:00","12:00"],["17:00","22:00"]]}
    windows: dict[str, list[list[str]]] = Field(default_factory=dict)


class ReplyScheduleOut(ReplyScheduleIn):
    pass


# ===== Knowledge Base (KB của bot) =====

class KnowledgeTextIn(BaseModel):
    title: str = Field(..., max_length=255)
    text: str = Field(..., min_length=1)


class KnowledgeQAIn(BaseModel):
    title: str | None = Field(default=None, max_length=255)
    pairs: list[QAPair] = Field(default_factory=list)


class KnowledgeDocOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source_type: str  # file | text | qa | generated
    title: str
    filename: str | None = None
    char_count: int = 0
    status: str  # queued | indexing | completed | error
    error: str | None = None
    enabled: bool = True
    editable: bool = True  # sửa text trực tiếp được không (đọc từ property model)
    created_at: datetime | None = None


class KnowledgeContentOut(BaseModel):
    source_type: str
    editable: bool
    content: str
    source: str  # "stored" (văn bản gốc lưu sẵn) | "segments" (ghép từ Dify)


class KnowledgeUpdateTextIn(BaseModel):
    title: str | None = Field(default=None, max_length=255)
    text: str = Field(..., min_length=1)


class KnowledgeStatusIn(BaseModel):
    enabled: bool


class HitTestIn(BaseModel):
    query: str = Field(..., min_length=1)


class HitTestRecord(BaseModel):
    content: str
    score: float | None = None


class HitTestOut(BaseModel):
    records: list[HitTestRecord] = Field(default_factory=list)


class ProvisionStatusOut(BaseModel):
    status: str  # pending | provisioning | kb_ready | ready | error
    error: str | None = None
    kb_ready: bool = False
    app_ready: bool = False


# ===== KB Intake (wizard phỏng vấn -> AI sinh KB) =====

class IndustryOut(BaseModel):
    key: str
    label: str


class IntakeIn(BaseModel):
    """Lưu nháp: ngành + câu trả lời. answers = {question_id: value}."""

    industry_key: str = Field(..., max_length=50)
    answers: dict = Field(default_factory=dict)


class IntakeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    industry_key: str
    answers: dict = Field(default_factory=dict)
    status: str  # draft | completed | generating | generated | error
    generate_error: str | None = None
    generated_at: datetime | None = None
    # nhãn câu hỏi bắt buộc còn thiếu (để FE nhắc khách)
    missing_required: list[str] = Field(default_factory=list)


class IntakeGenerateOut(BaseModel):
    status: str
    documents: list[KnowledgeDocOut] = Field(default_factory=list)
    error: str | None = None


# ===== Admin quản lý bộ câu hỏi Intake (khối chung + khối ngành) =====

class IntakeSchemaOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    industry_key: str
    label: str
    sections: list = Field(default_factory=list)
    is_active: bool = True
    sort_order: int = 0


class IntakeSchemaIn(BaseModel):
    industry_key: str = Field(..., max_length=50)
    label: str = Field(..., max_length=255)
    sections: list = Field(default_factory=list)
    is_active: bool = True
    sort_order: int = 0


class IntakeSchemaUpdate(BaseModel):
    label: str | None = Field(default=None, max_length=255)
    sections: list | None = None
    is_active: bool | None = None
    sort_order: int | None = None


class CommonSchemaOut(BaseModel):
    label: str
    sections: list = Field(default_factory=list)  # mỗi section có "placement"


class CommonSchemaIn(BaseModel):
    label: str | None = Field(default=None, max_length=255)
    sections: list = Field(default_factory=list)


class SchemaGenerateIn(BaseModel):
    industry_name: str = Field(..., max_length=255)
    hint: str | None = None


class SchemaGenerateOut(BaseModel):
    sections: list = Field(default_factory=list)
    note: str | None = None


# ===== Fanpage =====

class FanpageCreate(BaseModel):
    fb_page_id: str = Field(..., max_length=64)
    fb_page_name: str | None = Field(default=None, max_length=255)
    page_access_token: str = Field(..., min_length=10)


class FanpageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    bot_id: uuid.UUID
    fb_page_id: str
    fb_page_name: str | None = None
    created_at: datetime | None = None


# ===== Facebook OAuth =====

class FbOAuthUrlOut(BaseModel):
    authorize_url: str


class FbPageCandidate(BaseModel):
    id: str
    name: str
    already_linked: bool = False


class FbPagesOut(BaseModel):
    session: uuid.UUID
    bot_id: uuid.UUID
    pages: list[FbPageCandidate] = Field(default_factory=list)


class FbLinkIn(BaseModel):
    session: uuid.UUID
    fb_page_id: str


# ===== Zalo OA OAuth =====

class ZaloOAuthUrlOut(BaseModel):
    authorize_url: str


class ZaloOAOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    bot_id: uuid.UUID
    oa_id: str
    oa_name: str | None = None
    created_at: datetime | None = None


class LazadaOAuthUrlOut(BaseModel):
    authorize_url: str


class LazadaShopOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    bot_id: uuid.UUID
    seller_id: str
    seller_name: str | None = None
    site_id: str | None = None
    status: str
    last_error: str | None = None
    token_expires_at: datetime | None = None
    refresh_token_expires_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


# ===== Zalo User (tài khoản cá nhân — nối bằng QR qua Gateway) =====

class ZaloUserLoginStartOut(BaseModel):
    login_id: str


class ZaloUserLoginStatusOut(BaseModel):
    # starting | qr_ready | scanned | success | failed | expired
    status: str
    qr_image: str | None = None  # base64 PNG mã QR (khi qr_ready)
    account_id: str | None = None
    display_name: str | None = None
    error: str | None = None


class ZaloUserAccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    bot_id: uuid.UUID
    account_id: str
    display_name: str | None = None
    phone: str | None = None
    status: str
    created_at: datetime | None = None


# ===== Test chat (khung chat thử trên dashboard) =====

class TestChatIn(BaseModel):
    message: str = Field(..., min_length=1)
    conversation_id: str | None = None


class TestChatOut(BaseModel):
    answer: str
    conversation_id: str | None = None
    message_id: str | None = None
    usage_received: bool = False
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    image_url: str | None = None  # khách hỏi xem hình + CRM có ảnh -> URL ảnh sẽ gửi kèm
    image_urls: list[str] = Field(default_factory=list)  # tối đa 3 ảnh (KiotViet); provider khác chỉ có image_url


# ===== Monitoring =====

class BotUsageRow(BaseModel):
    bot_id: uuid.UUID
    bot_name: str | None = None
    total_tokens: int = 0
    chat_count: int = 0
    dify_cost: float | None = None  # giá VỐN (tham khảo)


class OverviewOut(BaseModel):
    period: str  # ví dụ "2026-06"
    total_tokens: int = 0
    total_chats: int = 0  # tổng lượt chat = số tin nhắn
    total_conversations: int = 0  # số hội thoại (theo người dùng × bot)
    total_users: int = 0  # số người dùng cuối (distinct fb_sender_id)
    total_dify_cost: float | None = None
    bots: list[BotUsageRow] = Field(default_factory=list)


class BotUsageDetail(BaseModel):
    bot_id: uuid.UUID
    bot_name: str | None = None
    period: str
    total_tokens: int = 0
    chat_count: int = 0
    dify_cost: float | None = None


# ===== Admin Dashboard (Tổng quan) =====

class DashboardKpiOut(BaseModel):
    """Số liệu tổng (toàn thời gian) cho tab Tổng quan."""

    total_customers: int = 0          # khách (không tính admin)
    total_bots: int = 0
    total_conversations: int = 0      # tổng lượt chat (usage_logs) — toàn thời gian
    total_tokens: int = 0             # tổng token — toàn thời gian


class AdminDashboardOut(BaseModel):
    overview: DashboardKpiOut


class AllowedModelOut(BaseModel):
    label: str
    provider: str
    model: str


class ProviderOptionOut(BaseModel):
    """1 dòng catalog nhà cung cấp AI cố định (settings.ai_provider_catalog)."""

    key: str
    label: str
    provider: str
    model: str


class CustomerAdminOut(BaseModel):
    id: uuid.UUID
    email: str
    name: str | None = None
    phone: str | None = None
    company: str | None = None
    notes: str | None = None
    is_admin: bool = False
    is_active: bool = True
    suspended_reason: str | None = None
    last_login_at: datetime | None = None
    created_at: datetime | None = None
    bot_count: int = 0
    used_tokens: int = 0
    status_label: str = "active"  # active / suspended / overdue / over_cap


class CustomerBotBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    status: str
    provision_status: str | None = None


class CustomerDetailOut(CustomerAdminOut):
    bots: list[CustomerBotBrief] = Field(default_factory=list)


class CustomerUpdateAdmin(BaseModel):
    name: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=50)
    company: str | None = Field(default=None, max_length=255)
    notes: str | None = None


class SuspendIn(BaseModel):
    reason: str | None = None


class RoleUpdateIn(BaseModel):
    is_admin: bool


class ResetPasswordIn(BaseModel):
    new_password: str | None = Field(default=None, min_length=6, max_length=128)


class ResetPasswordOut(BaseModel):
    new_password: str


# ===== Thông báo (chuông admin-web) =====

class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    type: str
    title: str
    body: str
    level: str
    threshold: int | None = None
    period: str | None = None
    is_read: bool
    created_at: datetime


class UnreadCountOut(BaseModel):
    count: int


class MarkReadOut(BaseModel):
    updated: int

