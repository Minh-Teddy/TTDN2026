"""
app/core/models.py

SQLAlchemy models (style 2.0).

Hai nhóm bảng dùng chung MỘT `Base` (app.core.database) -> cùng metadata cho
Alembic / create_all:

1) Multi-tenant (sản phẩm chatbot bán cho chủ shop):
   Customer, Bot, FanpageLink, UsageLog.
   Kiến trúc đã chốt: DÙNG MỘT APP DIFY CHUNG -> bảng `bots` KHÔNG lưu
   dify_app_id / dify_api_key riêng. Key chung nằm trong .env. Mỗi bot chỉ lưu
   phần `dify_inputs` (đã build sẵn) để truyền vào Dify lúc chat.

2) Hạ tầng webhook (legacy, dùng chung cho mọi nền tảng):
   ConversationMapping, OAToken, ProcessedMessage.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from pgvector.sqlalchemy import Vector

from app.core.database import Base

# ---------------------------------------------------------------------------
# Multi-tenant
# ---------------------------------------------------------------------------


class Customer(Base):
    """Khách hàng — chủ shop tự đăng ký tài khoản."""

    __tablename__ = "customers"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    email: Mapped[str] = mapped_column(
        String(255), unique=True, nullable=False, index=True
    )
    # Tự đăng ký -> lưu mật khẩu đã HASH (bcrypt). KHÔNG lưu plaintext.
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    name: Mapped[str | None] = mapped_column(String(255))
    # is_admin = chủ hệ thống (bạn) -> được xem dashboard tổng quan toàn hệ thống.
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # ----- Hồ sơ + Billing (module quản lý khách) -----
    phone: Mapped[str | None] = mapped_column(String(50))
    company: Mapped[str | None] = mapped_column(String(255))
    notes: Mapped[str | None] = mapped_column(Text)  # ghi chú nội bộ (admin)
    plan_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("pricing_plans.id", ondelete="SET NULL")
    )
    plan_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # đã thanh toán tới ngày; quá ngày này (+ grace) -> coi như quá hạn -> chặn bot
    plan_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    suspended_reason: Mapped[str | None] = mapped_column(Text)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Gói đã lên lịch hạ cấp (áp dụng từ kỳ sau)
    scheduled_plan_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("pricing_plans.id", ondelete="SET NULL")
    )
    scheduled_plan_starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    bots: Mapped[list["Bot"]] = relationship(
        back_populates="customer", cascade="all, delete-orphan"
    )
    plan: Mapped["PricingPlan | None"] = relationship(
        foreign_keys="[Customer.plan_id]", lazy="joined"
    )
    scheduled_plan: Mapped["PricingPlan | None"] = relationship(
        foreign_keys="[Customer.scheduled_plan_id]", lazy="select"
    )
    invoices: Mapped[list["MonthlyInvoice"]] = relationship(
        back_populates="customer", cascade="all, delete-orphan"
    )


class Bot(Base):
    """Cấu hình một chatbot. Cho phép khách sửa sau setup."""

    __tablename__ = "bots"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    industry: Mapped[str | None] = mapped_column(String(255))  # bán gì
    tone: Mapped[str] = mapped_column(String(50), default="than_thien", nullable=False)
    shop_info: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    qa_pairs: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)

    # `inputs` đã build sẵn để truyền vào app Dify chung (cache, tránh build lại mỗi tin).
    # Cập nhật lại mỗi khi khách sửa cấu hình (qua prompt_builder.build_inputs).
    dify_inputs: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)

    # Lịch giờ-hoạt-động + fallback người-trực (xem KE_HOACH_GIO_HOAT_DONG_BOT.md).
    # {} hoặc {"enabled": false} = TẮT -> trả lời ngay 24/7 (hành vi cũ).
    reply_schedule: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)

    # Bật/tắt trả lời live từ CRM (tồn kho / tra đơn) riêng cho bot này — xem tools.try_crm_answer.
    # CrmConnection được nối theo customer, nên 1 customer nhiều bot mặc định đều bị trả lời
    # live; cờ này cho khách tắt CRM ở bot không liên quan (vd bot tư vấn chung).
    crm_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # bot_mode: "shared" = dùng app Dify chung qua inputs (legacy/bot cũ);
    #           "dedicated" = bot có app + KB Dify riêng (luồng mới Studio+KB).
    # Cột đặt tên `bot_mode` (KHÔNG dùng `mode`) để tránh đụng hàm aggregate mode() của PostgreSQL.
    bot_mode: Mapped[str] = mapped_column(
        "bot_mode", String(20), default="shared", nullable=False
    )
    # Nhà cung cấp AI khách TỰ chọn cho bot dedicated (catalog key trong
    # settings.ai_provider_catalog, vd "gemini"/"groq"). NULL = chưa chọn -> dùng
    # mặc định của gói (PricingPlan.llm_provider/llm_model) lúc provision.
    # llm_model là giá trị Dify THẬT đã resolve từ catalog tại thời điểm chọn (audit),
    # không phải do khách nhập tay.
    llm_provider: Mapped[str | None] = mapped_column(String(50))
    llm_model: Mapped[str | None] = mapped_column(String(100))
    # Tài nguyên Dify riêng của bot (dedicated). app-* dùng từ Đợt 2 (clone app).
    dify_app_id: Mapped[str | None] = mapped_column(String(64))
    dify_app_api_key_enc: Mapped[str | None] = mapped_column(Text)  # Service key của app riêng (mã hoá Fernet)
    dify_dataset_id: Mapped[str | None] = mapped_column(String(64))  # KB riêng của bot
    template_id: Mapped[str | None] = mapped_column(String(64))  # DSL template đã clone
    # pending -> provisioning -> kb_ready -> ready | error
    provision_status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    provision_error: Mapped[str | None] = mapped_column(Text)

    status: Mapped[str] = mapped_column(
        String(20), default="draft", nullable=False
    )  # draft / active / paused
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    customer: Mapped["Customer"] = relationship(back_populates="bots")
    fanpages: Mapped[list["FanpageLink"]] = relationship(
        back_populates="bot", cascade="all, delete-orphan"
    )
    zalo_oas: Mapped[list["ZaloOALink"]] = relationship(
        back_populates="bot", cascade="all, delete-orphan"
    )
    lazada_shops: Mapped[list["LazadaShopLink"]] = relationship(
        back_populates="bot", cascade="all, delete-orphan"
    )
    zalo_user_accounts: Mapped[list["ZaloUserAccount"]] = relationship(
        back_populates="bot", cascade="all, delete-orphan"
    )
    documents: Mapped[list["KnowledgeDocument"]] = relationship(
        back_populates="bot", cascade="all, delete-orphan"
    )
    telegram_link: Mapped["TelegramBotLink | None"] = relationship(
        back_populates="bot", cascade="all, delete-orphan", uselist=False
    )


class FanpageLink(Base):
    """Nối một bot với một Fanpage. Webhook route theo fb_page_id."""

    __tablename__ = "fanpage_links"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    bot_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("bots.id", ondelete="CASCADE"), nullable=False, index=True
    )
    fb_page_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    fb_page_name: Mapped[str | None] = mapped_column(String(255))
    # Token gửi tin nhắn -> phải MÃ HOÁ trước khi lưu (Fernet). KHÔNG plaintext.
    page_access_token_enc: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    bot: Mapped["Bot"] = relationship(back_populates="fanpages")


class TelegramBotLink(Base):
    """Nối một chatbot SaaS với một Telegram bot.

    Token bot được mã hoá Fernet trước khi lưu. Mỗi chatbot chỉ có
    một kết nối Telegram và một Telegram bot không thể gắn vào hai chatbot.
    """

    __tablename__ = "telegram_bot_links"
    __table_args__ = (
        UniqueConstraint("bot_id", name="uq_telegram_bot_links_bot_id"),
        UniqueConstraint(
            "telegram_bot_id", name="uq_telegram_bot_links_telegram_bot_id"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    bot_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("bots.id", ondelete="CASCADE"), nullable=False, index=True
    )
    telegram_bot_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    bot_username: Mapped[str | None] = mapped_column(String(255))
    bot_name: Mapped[str | None] = mapped_column(String(255))
    bot_token_enc: Mapped[str] = mapped_column(Text, nullable=False)
    webhook_secret_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # pending | connected | disconnected | error
    status: Mapped[str] = mapped_column(
        String(20), default="pending", nullable=False
    )
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    bot: Mapped["Bot"] = relationship(back_populates="telegram_link")


class ZaloOALink(Base):
    """Nối một bot với một Zalo Official Account. Webhook route theo `oa_id`.

    Khác Fanpage: token Zalo có hạn ngắn (access ~25h, refresh ~3 tháng) nên LƯU
    LUÔN ở đây (mã hoá) + tự refresh per-OA, thay vì bảng `oa_tokens` cũ (chỉ giữ
    1 OA chung). Mỗi OA = 1 bộ token riêng.
    """

    __tablename__ = "zalo_oa_links"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    bot_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("bots.id", ondelete="CASCADE"), nullable=False, index=True
    )
    oa_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    oa_name: Mapped[str | None] = mapped_column(String(255))
    # Token gửi tin -> phải MÃ HOÁ trước khi lưu (Fernet). KHÔNG plaintext.
    access_token_enc: Mapped[str | None] = mapped_column(Text)
    refresh_token_enc: Mapped[str | None] = mapped_column(Text)
    token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    bot: Mapped["Bot"] = relationship(back_populates="zalo_oas")


class LazadaShopLink(Base):
    """Connect one bot to one Lazada seller/shop.

    Lazada access tokens are short-lived, so the encrypted token pair is stored
    per seller and refreshed by the Lazada token service.
    """

    __tablename__ = "lazada_shop_links"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    bot_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("bots.id", ondelete="CASCADE"), nullable=False, index=True
    )
    seller_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    seller_name: Mapped[str | None] = mapped_column(String(255))
    site_id: Mapped[str | None] = mapped_column(String(32))
    access_token_enc: Mapped[str | None] = mapped_column(Text)
    refresh_token_enc: Mapped[str | None] = mapped_column(Text)
    token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    refresh_token_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    status: Mapped[str] = mapped_column(String(20), default="connected", nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    bot: Mapped["Bot"] = relationship(back_populates="lazada_shops")


class ZaloUserAccount(Base):
    """Nối một bot với một tài khoản Zalo CÁ NHÂN (non-official).

    Khác `ZaloOALink` (OA chính thức): KHÔNG có OAuth/token refresh. Đăng nhập bằng
    QUÉT QR trên app Zalo -> nhận credential phiên (cookie/imei/secretKey/userAgent)
    -> LƯU MÃ HOÁ (Fernet) ở `credential_enc`. Tin đến/đi qua Gateway Node.js (zca-js)
    giữ WebSocket thường trực; webhook định tuyến theo `account_id` (uid của chính TK
    đã đăng nhập). Phiên KHÔNG tự refresh: hết hạn / bị đăng xuất -> status='expired'
    -> phải quét lại QR.
    """

    __tablename__ = "zalo_user_accounts"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    bot_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("bots.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # uid của chính tài khoản đã đăng nhập (own id) — khoá định tuyến webhook.
    account_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    display_name: Mapped[str | None] = mapped_column(String(255))
    phone: Mapped[str | None] = mapped_column(String(32))
    # Credential phiên zca-js (JSON: cookie/imei/userAgent/...) -> MÃ HOÁ trước khi lưu.
    credential_enc: Mapped[str | None] = mapped_column(Text)
    # pending (đang chờ quét QR) -> active -> expired (mất phiên, cần quét lại)
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    last_active_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    bot: Mapped["Bot"] = relationship(back_populates="zalo_user_accounts")


class KnowledgeDocument(Base):
    """Một tài liệu đã nạp vào KB (dataset) riêng của bot.

    Mỗi nguồn tri thức (file / dán text / Q&A) = 1 document trên Dify. Lưu lại
    `dify_document_id` để xoá, `batch` để hỏi trạng thái index.
    """

    __tablename__ = "knowledge_documents"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    bot_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("bots.id", ondelete="CASCADE"), nullable=False, index=True
    )
    dify_dataset_id: Mapped[str | None] = mapped_column(String(64))
    dify_document_id: Mapped[str | None] = mapped_column(String(64))
    batch: Mapped[str | None] = mapped_column(String(64))  # để poll indexing-status
    source_type: Mapped[str] = mapped_column(String(20), nullable=False)  # file | text | qa | generated
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    filename: Mapped[str | None] = mapped_column(String(255))
    char_count: Mapped[int] = mapped_column(default=0, nullable=False)
    # Văn bản gốc đã nạp (text/qa/generated) -> xem & sửa trong app, không cần gọi Dify.
    # File -> NULL (xem qua segments). Doc cũ trước migration 0010 cũng NULL -> fallback segments.
    content: Mapped[str | None] = mapped_column(Text)
    # Tắt = ẩn khỏi việc trả lời (disable trên Dify) nhưng vẫn giữ tài liệu.
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # queued | indexing | completed | error
    status: Mapped[str] = mapped_column(String(20), default="queued", nullable=False)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    bot: Mapped["Bot"] = relationship(back_populates="documents")

    @property
    def editable(self) -> bool:
        """Sửa nội dung text trực tiếp được không (file thì phải thay tệp)."""
        return self.source_type != "file"


class KnowledgeChunk(Base):
    """Đoạn văn đã embedding cho pipeline RAG native; độc lập với dữ liệu Dify."""

    __tablename__ = "knowledge_chunks"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    bot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("bots.id", ondelete="CASCADE"), nullable=False, index=True)
    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("knowledge_documents.id", ondelete="CASCADE"), nullable=False, index=True)
    chunk_index: Mapped[int] = mapped_column(nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    embedding: Mapped[list[float]] = mapped_column(Vector(384), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (UniqueConstraint("document_id", "chunk_index", name="uq_knowledge_chunk_document_index"),)


class KbIntake(Base):
    """Bộ câu trả lời khảo sát của 1 bot — nguồn để AI sinh KB.

    1 bot = 1 bản intake (bot_id unique -> upsert khi lưu nháp). `answers` để JSONB
    vì câu hỏi thay đổi theo ngành. Đây là KB "sống": sửa answers rồi sinh lại KB.
    """

    __tablename__ = "kb_intake"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    bot_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("bots.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    industry_key: Mapped[str] = mapped_column(String(50), nullable=False)  # khớp tên file schema
    schema_version: Mapped[int] = mapped_column(default=1, nullable=False)
    # answers = { "<question_id>": <value> }; value là str/number/list (repeater)
    answers: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    # draft | completed | generating | generated | error
    status: Mapped[str] = mapped_column(String(20), default="draft", nullable=False)
    generate_error: Mapped[str | None] = mapped_column(Text)
    generated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    bot: Mapped["Bot"] = relationship()


class IntakeSchema(Base):
    """Bộ câu hỏi phỏng vấn (Intake) admin quản lý — 1 hàng/ngành.

    Hàng đặc biệt `industry_key="_common"` = KHỐI CHUNG dùng mọi ngành; mỗi section
    của nó có `placement` ("lead"/"trail") để đặt đầu/cuối form. Các hàng còn lại =
    KHỐI NGÀNH (chỉ phần đặc thù). BE ghép common+ngành khi trả cho wizard khách.
    """

    __tablename__ = "intake_schema"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    industry_key: Mapped[str] = mapped_column(
        String(50), unique=True, nullable=False, index=True
    )
    label: Mapped[str] = mapped_column(String(255), nullable=False)
    version: Mapped[int] = mapped_column(default=1, nullable=False)
    # sections→questions (giữ format file json hiện tại); với "_common" mỗi section
    # thêm khóa "placement": "lead" | "trail".
    sections: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sort_order: Mapped[int] = mapped_column(default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class UsageLog(Base):
    """Ghi mỗi lượt chat để monitor + tính tiền theo token."""

    __tablename__ = "usage_logs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    bot_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("bots.id", ondelete="CASCADE"), nullable=False
    )
    # message_id từ Dify -> chống ghi trùng khi webhook retry
    message_id: Mapped[str | None] = mapped_column(String(64))
    fb_sender_id: Mapped[str | None] = mapped_column(String(150))

    prompt_tokens: Mapped[int] = mapped_column(default=0, nullable=False)
    completion_tokens: Mapped[int] = mapped_column(default=0, nullable=False)
    total_tokens: Mapped[int] = mapped_column(default=0, nullable=False)  # GỐC để tính tiền
    # giá Dify tự tính = giá VỐN, chỉ tham khảo, KHÔNG dùng thu tiền khách
    dify_total_price: Mapped[float | None] = mapped_column(Numeric(12, 7))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        # query "shop X dùng bao nhiêu token trong khoảng thời gian" chạy nhanh
        Index("ix_usage_bot_time", "bot_id", "created_at"),
        # mỗi message_id chỉ ghi 1 lần (bỏ qua None)
        UniqueConstraint("message_id", name="uq_usage_message_id"),
    )


# ---------------------------------------------------------------------------
# Billing — gói dịch vụ, đếm usage theo khách, hoá đơn
# ---------------------------------------------------------------------------


class PricingPlan(Base):
    """Gói dịch vụ bán cho khách: giá tháng + hạn mức token (included), vượt tính
    thêm (overage) tới trần cứng (hard_cap) thì chặn."""

    __tablename__ = "pricing_plans"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    price_monthly: Mapped[float] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    included_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    overage_price_per_million: Mapped[float] = mapped_column(
        Numeric(12, 2), default=0, nullable=False
    )
    # trần cứng: chạm là chặn bot. NULL = không chặn theo usage.
    hard_cap_tokens: Mapped[int | None] = mapped_column(BigInteger)
    max_bots: Mapped[int | None] = mapped_column()        # NULL = không giới hạn
    max_fanpages: Mapped[int | None] = mapped_column()
    # trần số tin nhắn/tháng: chạm là chặn bot (độc lập với hard_cap_tokens). NULL = không chặn.
    max_messages_per_month: Mapped[int | None] = mapped_column()
    # Model LLM gán theo gói (NULL = dùng default trong .env). embedding KHÔNG per-gói.
    llm_provider: Mapped[str | None] = mapped_column(String(100))
    llm_model: Mapped[str | None] = mapped_column(String(100))
    # Danh sách catalog key (settings.ai_provider_catalog) khách thuộc gói này được TỰ
    # chọn cho bot dedicated (vd ["gemini","groq"]). [] = không tự đổi được provider.
    allowed_providers: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sort_order: Mapped[int] = mapped_column(default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class PricingPlanPriceHistory(Base):
    """Lịch sử GIÁ NIÊM YẾT của 1 gói theo thời gian (cấp gói, không phải cấp hóa đơn).

    Ghi 1 dòng mỗi lần tạo gói ('create') hoặc đổi giá ('update'), giữ lại con số
    cũ để sau này tra 'gói X hồi đó niêm yết bao nhiêu' — `pricing_plans` chỉ giữ
    giá hiện tại nên không tự truy vết được. Chưa hiển thị UI; chỉ lưu để dùng sau.
    Khác với snapshot trong MonthlyInvoice (đó là 'đã tính tiền khách ai/tháng nào')."""

    __tablename__ = "pricing_plan_price_history"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    plan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("pricing_plans.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # snapshot các trường giá tại thời điểm thay đổi (giá MỚI, hiệu lực từ changed_at)
    price_monthly: Mapped[float] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    included_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    overage_price_per_million: Mapped[float] = mapped_column(
        Numeric(12, 2), default=0, nullable=False
    )
    # admin thực hiện (NULL nếu backfill/seed không xác định người)
    changed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("customers.id", ondelete="SET NULL")
    )
    change_type: Mapped[str] = mapped_column(String(16), default="update", nullable=False)
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class MonthlyUsage(Base):
    """Bộ đếm token theo KHÁCH/tháng — để check quota nhanh (O(1)) ở webhook.

    Cập nhật tăng dần mỗi lần record_usage. usage_logs vẫn giữ chi tiết theo bot.
    """

    __tablename__ = "monthly_usage"

    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), primary_key=True
    )
    period: Mapped[str] = mapped_column(String(7), primary_key=True)  # YYYY-MM
    total_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    chat_count: Mapped[int] = mapped_column(default=0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class CustomerNotification(Base):
    """Thông báo hiển thị trên chuông admin-web (AppLayout).

    type="usage_warning": cảnh báo vượt ngưỡng % tin nhắn/tháng (xem
    threshold+period cùng
    customer_id/type tạo unique constraint -> mỗi ngưỡng chỉ tạo 1 lần/kỳ
    dù webhook gọi record_usage() nhiều lần (insert dùng ON CONFLICT DO NOTHING).
    """

    __tablename__ = "customer_notifications"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    type: Mapped[str] = mapped_column(String(30), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    level: Mapped[str] = mapped_column(String(10), default="info", nullable=False)
    threshold: Mapped[int | None] = mapped_column()
    period: Mapped[str | None] = mapped_column(String(7))
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint(
            "customer_id", "type", "threshold", "period",
            name="uq_customer_notifications_dedup",
        ),
    )


class MonthlyInvoice(Base):
    """Hoá đơn 1 khách 1 tháng. Snapshot thông tin gói để đổi giá sau không sai sổ cũ."""

    __tablename__ = "monthly_invoices"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    period: Mapped[str] = mapped_column(String(7), nullable=False)  # YYYY-MM
    # snapshot gói
    plan_name: Mapped[str | None] = mapped_column(String(255))
    plan_price: Mapped[float] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    included_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    overage_price_per_million: Mapped[float] = mapped_column(
        Numeric(12, 2), default=0, nullable=False
    )
    # số liệu
    used_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    overage_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    overage_amount: Mapped[float] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    total_amount: Mapped[float] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="VND", nullable=False)
    # draft / issued / paid / void
    status: Mapped[str] = mapped_column(String(16), default="issued", nullable=False)
    issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    due_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paid_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    customer: Mapped["Customer"] = relationship(back_populates="invoices")

    __table_args__ = (
        UniqueConstraint("customer_id", "period", name="uq_invoice_customer_period"),
    )


# ---------------------------------------------------------------------------
# Thanh toán PayOS
# ---------------------------------------------------------------------------


class PaymentOrder(Base):
    """Đơn thanh toán PayOS — mỗi lần khách bấm nâng cấp tạo 1 bản ghi."""

    __tablename__ = "payment_orders"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # Mã đơn hàng gửi PayOS — số nguyên dương, max 13 chữ số, unique
    order_code: Mapped[int] = mapped_column(BigInteger, unique=True, nullable=False, index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    plan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("pricing_plans.id", ondelete="RESTRICT"), nullable=False
    )
    amount: Mapped[int] = mapped_column(nullable=False)          # VND
    months: Mapped[int] = mapped_column(default=1, nullable=False)
    # Gói trước khi đổi (để truy vết lịch sử)
    previous_plan_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("pricing_plans.id", ondelete="SET NULL")
    )
    # "new" | "upgrade" | "renewal"
    change_type: Mapped[str] = mapped_column(String(20), default="new", nullable=False)
    # Số tiền credit từ gói cũ đã tính bù trừ (VND)
    proration_credit: Mapped[int] = mapped_column(default=0, nullable=False)
    # pending | paid | cancelled | expired
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    payos_payment_link_id: Mapped[str | None] = mapped_column(String(64))
    checkout_url: Mapped[str | None] = mapped_column(Text)
    qr_code: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    customer: Mapped["Customer"] = relationship()
    plan: Mapped["PricingPlan"] = relationship(foreign_keys=[plan_id])


# ---------------------------------------------------------------------------
# Hạ tầng webhook (legacy)
# ---------------------------------------------------------------------------


class OAuthSession(Base):
    """Phiên OAuth Facebook TẠM THỜI (giữa callback và lúc khách chọn page).

    Sau khi đổi code -> lấy danh sách page (kèm page token) -> lưu ĐÃ MÃ HOÁ ở
    `pages_enc`. Khách chọn page -> link -> xoá phiên. Tự hết hạn sau ít phút.
    """

    __tablename__ = "oauth_sessions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    bot_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("bots.id", ondelete="CASCADE"), nullable=False
    )
    # JSON [{"id","name","access_token"}] đã mã hoá Fernet (chứa page token -> không plaintext)
    pages_enc: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ConversationMapping(Base):
    """Map (platform, user) -> conversation_id của Dify để giữ ngữ cảnh."""

    __tablename__ = "conversation_mapping"

    platform: Mapped[str] = mapped_column(String(20), primary_key=True)
    platform_user_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    # Nullable để giữ tương thích dữ liệu legacy. Luồng SaaS mới ghi bot/kênh/chat
    # để phân biệt cùng một người dùng nhắn cho nhiều chatbot.
    bot_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("bots.id", ondelete="CASCADE"), nullable=True, index=True
    )
    channel_id: Mapped[str | None] = mapped_column(String(100))
    platform_chat_id: Mapped[str | None] = mapped_column(String(100))
    dify_conversation_id: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )


class OAToken(Base):
    """Persist OAuth tokens (Zalo OA) across restarts."""

    __tablename__ = "oa_tokens"

    platform: Mapped[str] = mapped_column(String(20), primary_key=True)
    access_token: Mapped[str] = mapped_column(String(2000))
    refresh_token: Mapped[str] = mapped_column(String(2000))
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )


class ProcessedMessage(Base):
    """Idempotency table — prevent duplicate webhook processing."""

    __tablename__ = "processed_messages"

    platform: Mapped[str] = mapped_column(String(20), primary_key=True)
    message_id: Mapped[str] = mapped_column(String(200), primary_key=True)
    # Metadata phạm vi cho webhook multi-tenant; các luồng legacy có thể để NULL.
    bot_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("bots.id", ondelete="CASCADE"), nullable=True, index=True
    )
    channel_id: Mapped[str | None] = mapped_column(String(100))
    platform_chat_id: Mapped[str | None] = mapped_column(String(100))
    processed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


# ---------------------------------------------------------------------------
# Giờ hoạt động bot + trả lời dự phòng khi người trực (QTV) im
# Xem KE_HOACH_GIO_HOAT_DONG_BOT.md.
# ---------------------------------------------------------------------------


class HumanTakeover(Base):
    """Trạng thái runtime mỗi hội thoại: mốc người-trực trả lời gần nhất +
    buffer transcript (vài lượt gần nhất bot CHƯA thấy) để nạp lại context khi
    bot tiếp quản (Hybrid)."""

    __tablename__ = "human_takeover"

    platform: Mapped[str] = mapped_column(String(20), primary_key=True)
    conversation_key: Mapped[str] = mapped_column(String(150), primary_key=True)  # "page_id:psid"
    # NULL tới khi QTV trả lời lần đầu.
    human_last_reply_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # [{"role": "customer"|"agent", "text": str, "at": iso}] — cap transcript_max_turns.
    recent_turns: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class PendingReply(Base):
    """Hàng đợi trả lời hẹn-giờ (chế độ dự phòng).

    Khách nhắn ngoài giờ hoạt động -> tạo job `due_at = now + N phút`; poller xử lý
    khi tới hạn (gửi nếu QTV vẫn im). Partial unique theo status = debounce 1 job/hội thoại.
    """

    __tablename__ = "pending_replies"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    platform: Mapped[str] = mapped_column(String(20), nullable=False)
    conversation_key: Mapped[str] = mapped_column(String(150), nullable=False)  # "page_id:psid"
    page_id: Mapped[str] = mapped_column(String(64), nullable=False)
    sender_psid: Mapped[str] = mapped_column(String(150), nullable=False)
    trigger_text: Mapped[str] = mapped_column(Text, nullable=False)  # tin khách (gộp nếu nhắn nhiều)
    customer_msg_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # pending | processing | sent | cancelled | skipped | failed
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    attempts: Mapped[int] = mapped_column(default=0, nullable=False)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        # 1 job ĐANG CHỜ / hội thoại (debounce). Chỉ ràng buộc status='pending' để khi
        # 1 job đang 'processing' (poller gửi) vẫn cho phép tạo job mới cho tin kế tiếp.
        Index(
            "uq_pending_live",
            "platform",
            "conversation_key",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
        Index("ix_pending_due", "status", "due_at"),
    )


# ---------------------------------------------------------------------------
# Tích hợp hệ thống ngoài (Connector Catalog — CRM/ERP/POS)
# Xem KE_HOACH_TICH_HOP_CRM.md. Dev viết adapter (app/integrations) cho từng provider;
# admin chỉ bật/tắt trong catalog; tenant chọn 1 provider rồi connect+test (1 active).
# ---------------------------------------------------------------------------


class IntegrationProvider(Base):
    """Một provider trong catalog (CRM/ERP/POS…).

    Dev seed cho khớp adapter trong code (`key` == `Connector.key`); admin chỉ bật/tắt
    (`enabled`) + nhập secret nền tảng (`platform_config`, vd OAuth app id/secret).
    """

    __tablename__ = "integration_providers"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    key: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    logo_url: Mapped[str | None] = mapped_column(String(500))
    auth_type: Mapped[str] = mapped_column(String(20), default="api_key", nullable=False)  # api_key | oauth2
    # capabilities = ["products","inventory","orders","realtime_stock"]
    capabilities: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    # config_schema: mô tả field tenant phải nhập khi connect (để render form)
    config_schema: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    # platform_config: secret nền tảng do admin nhập (field nhạy cảm nên mã hoá trước khi lưu)
    platform_config: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sort_order: Mapped[int] = mapped_column(default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class CrmConnection(Base):
    """Kết nối của 1 tenant (customer) tới 1 provider.

    Nhiều dòng/tenant, **tối đa 1 active** — ép bằng partial unique index theo
    `is_active` (xem `__table_args__`). Chừa sẵn multi-source (CRM + WMS + POS).
    """

    __tablename__ = "crm_connections"
    __table_args__ = (
        Index(
            "uq_crm_connections_active",
            "customer_id",
            unique=True,
            postgresql_where=text("is_active"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("integration_providers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    base_url: Mapped[str | None] = mapped_column(String(255))
    # credential tenant nhập (api_key, hoặc JSON {access_token, refresh_token}) -> MÃ HOÁ Fernet.
    auth_secret_enc: Mapped[str] = mapped_column(Text, nullable=False)
    config: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)        # retailer, shop_id…
    field_mapping: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    # not_connected | connecting | connected | error | disconnected
    status: Mapped[str] = mapped_column(String(20), default="not_connected", nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # NULL = không có lượt sync nào đang chạy. Có giá trị = đang sync (claim bằng UPDATE
    # atomic, xem resync_products_to_kb) — chống 2 lượt sync chạy chồng cho cùng connection.
    sync_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    provider: Mapped["IntegrationProvider"] = relationship(lazy="joined")
