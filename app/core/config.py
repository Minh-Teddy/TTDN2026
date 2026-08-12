from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ===== App =====
    log_level: str = "INFO"
    request_timeout: int = 90
    app_host: str = "0.0.0.0"
    app_port: int = 8001          # webhook process
    admin_port: int = 8002        # admin process
    # Mặc định dùng Alembic (an toàn cho prod/test, tránh create_all đánh nhau với migration).
    # Dev muốn tiện thì đặt AUTO_CREATE_TABLES=true để tự create_all khi khởi động.
    auto_create_tables: bool = False

    # ===== Database =====
    database_url: str = "postgresql+asyncpg://bot:bot@localhost:5432/botdb"

    # ===== Native RAG (Dify vẫn được giữ làm fallback) =====
    llm_provider: str = "groq"  # groq | gemini
    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"
    groq_api_base: str = "https://api.groq.com/openai/v1"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    embedding_model: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    rag_top_k: int = 5
    rag_chunk_size: int = 900
    rag_chunk_overlap: int = 150
    ai_provider_catalog: list[dict] = [
        {"key": "gemini", "label": "Google Gemini", "model": "gemini-2.5-flash"},
        {"key": "groq", "label": "GroqCloud", "model": "llama-3.3-70b-versatile"},
    ]

    # ===== Dify (app chung — legacy Telegram/Zalo + fallback chat) =====

    # ===== Dify Knowledge Base (Dataset API — KB-per-tenant, Đợt 1) =====
    # KB API key: lấy trong Dify -> mở 1 Knowledge -> API. KHÁC với app Service key ở trên.
    # Embedding để index KB — PHẢI trùng model đã bật trong Dify -> Settings -> Model Provider.
    # Model LLM mặc định cho app clone khi GÓI không set model riêng — PHẢI có trong Dify workspace.
    # Danh sách model được duyệt cho admin chọn ở form Gói (dropdown). Override bằng JSON trong .env nếu cần.
    # ⚠️ "model" phải KHỚP id thật trong Dify (verify bằng export DSL 1 app → model.name).

    # ===== Nhà cung cấp AI cho khách tự chọn (Đợt 3 — đổi provider Gemini/Groq) =====
    # Catalog CỐ ĐỊNH (config tĩnh, KHÔNG lưu DB): khách chỉ chọn PROVIDER, KHÔNG chọn model —
    # mỗi provider dùng đúng 1 model duy nhất, lấy từ đây. "key" là định danh ngắn dùng nội bộ
    # (lưu trong bots.llm_provider); "provider"/"model" PHẢI
    # khớp id thật trong Dify (Settings -> Model Provider). Sau này thay Groq bằng OpenAI: chỉ
    # cần sửa/thêm entry ở đây + cập nhật allowed_providers của các gói, KHÔNG đổi code.
    # Catalog native có thể mở rộng khi bổ sung provider mới.

    # ===== Tích hợp CRM — nâng câu trả lời bằng LLM (grounded generation) =====
    # OFF (mặc định): trả lời CRM bằng template tĩnh + bỏ qua Dify (hành vi cũ, an toàn deploy).
    # ON: gom facts từ CRM -> tiêm biến `crm_context` vào luồng chat Dify để LLM soạn câu
    #     tư vấn/bán hàng (số ghim, lời tự do) + guardrail đối chiếu số, lệch thì fallback
    #     template. CHỈ bật khi app Dify (chung/clone) ĐÃ khai biến input `crm_context`.
    crm_llm_enrich: bool = False

    # Định tuyến CRM v2 — nhận diện ý định bằng LLM thay keyword (KE_HOACH_CRM_ROUTER_AGENT_V2.md).
    # OFF: dùng keyword v1. ON: gọi app Dify "CRM Router" (Chatflow trả JSON) qua
    # dify_crm_router_api_key. Key TRỐNG -> tự fallback keyword dù cờ bật.
    crm_router_llm: bool = False

    # ===== Dify KB Generator (sinh KB từ form phỏng vấn — KB Intake) =====
    # Service API key của 1 app Dify "KB Generator" (Chatflow Gemini Flash) dùng để
    # biên tập câu trả lời khảo sát thô -> bộ Q&A sạch. TRỐNG -> fallback ghép template
    # (không AI) để vẫn deploy/chạy được. Xem KE_HOACH_KB_INTAKE.md §6.

    # ===== Dify Console API (clone app-per-tenant — Đợt 2, chưa dùng ở Đợt 1) =====
    # ⚠️ Tài khoản OWNER workspace Dify — nhạy cảm, tắt 2FA, chỉ IT chạm.

    # ===== Bảo mật =====
    # Khoá Fernet (urlsafe base64, 32 byte) để mã hoá page_access_token trước khi lưu.
    # Gen: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    token_encryption_key: str = ""
    # JWT cho phiên đăng nhập khách (admin panel). Gen: openssl rand -hex 32
    jwt_secret: str = ""
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 24 * 7  # 7 ngày

    # ===== CORS (admin panel) =====
    # Danh sách origin được phép gọi admin API, phân tách bằng dấu phẩy. "*" = mọi origin.
    admin_cors_origins: str = "*"


    # ===== Telegram (legacy — 1 bot chung) =====
    telegram_bot_token: str = ""
    telegram_webhook_secret: str = ""
    telegram_api_base: str = "https://api.telegram.org"
    webhook_public_url: str = ""  # origin HTTPS công khai của webhook service

    # ===== Zalo OA (legacy — 1 OA chung) =====
    zalo_oa_app_id: str = ""
    zalo_oa_app_secret: str = ""
    zalo_oa_secret_key: str = ""
    zalo_oa_access_token: str = ""
    zalo_oa_refresh_token: str = ""

    # ===== Zalo User (tài khoản cá nhân — NON-OFFICIAL, qua Gateway Node.js/zca-js) =====
    # Gateway giữ WebSocket + đăng nhập QR. Python (webhook/admin) gọi HTTP nội bộ tới đây;
    # Gateway gọi ngược tin đến về webhook. Rỗng = tính năng Zalo User CHƯA bật.
    zalo_user_gateway_url: str = ""  # vd. http://gateway:8090
    zalo_user_gateway_secret: str = ""  # shared secret xác thực 2 chiều Gateway <-> Python

    # ===== Zalo Alert (cảnh báo hạn mức tin nhắn — hệ thống "ztool" của anh Mạnh) =====
    # False = chỉ log lại (stub), KHÔNG gọi API thật. Bật khi đã điền token/userId thật.
    zalo_alert_enabled: bool = False
    zalo_alert_api_url: str = "https://ztool.phoenixtech.vn/apis/createRequestSendMessageAPI"
    zalo_alert_token: str = ""  # Token xác thực API (tham số "token")
    zalo_alert_sender_user_id: str = ""  # ID tài khoản Zalo gửi tin (tham số "userId")

    # ===== Facebook Page Messenger =====
    fb_app_id: str = ""           # cần cho OAuth nối Fanpage
    fb_app_secret: str = ""
    fb_verify_token: str = ""
    # Token page mặc định (fallback cho 1 page chạy kiểu legacy khi chưa có mapping trong DB)
    fb_page_access_token: str = ""
    fb_graph_api_version: str = "v21.0"
    # Quyền OAuth xin từ khách (chủ shop) để lấy page token + subscribe webhook.
    fb_oauth_scopes: str = "pages_show_list,pages_messaging,pages_manage_metadata"

    # ===== Lazada Open Platform (seller OAuth + ERP IM Chat) =====
    lazada_app_key: str = ""
    lazada_app_secret: str = ""
    # Use the seller region endpoint in production, e.g.:
    # https://api.lazada.vn/rest, https://api.lazada.sg/rest, ...
    lazada_api_base: str = "https://api.lazada.vn/rest"
    lazada_auth_base: str = "https://auth.lazada.com/rest"
    lazada_oauth_authorize_url: str = "https://auth.lazada.com/oauth/authorize"
    lazada_sign_method: str = "sha256"
    lazada_im_send_message_path: str = "/im/message/send"
    lazada_im_send_message_method: str = "POST"
    lazada_product_item_path: str = "/product/item/get"
    lazada_order_get_path: str = "/order/get"
    lazada_token_refresh_interval_sec: int = 1800
    lazada_token_refresh_before_expiry_sec: int = 1800

    # URL công khai của admin panel (đúng origin SPA) — dùng cho OAuth redirect.
    # Redirect URI đăng ký trong FB App = {admin_public_url}/facebook/oauth/callback
    admin_public_url: str = "http://localhost:8002"

    # ===== Giờ hoạt động bot + trả lời dự phòng (người trực) — KE_HOACH_GIO_HOAT_DONG_BOT.md =====
    default_timezone: str = "Asia/Ho_Chi_Minh"   # fallback khi bot chưa đặt timezone
    deferred_poll_interval_sec: int = 15         # poller quét hàng đợi mỗi X giây
    deferred_max_age_minutes: int = 60           # job cũ hơn -> bỏ (khách đã đi, tránh trả muộn vô duyên)
    deferred_max_attempts: int = 3               # số lần retry trước khi đánh dấu job failed
    deferred_stuck_minutes: int = 10             # processing kẹt quá lâu (worker chết) -> reaper đưa về pending
    transcript_max_turns: int = 8                # cap buffer recent_turns (Hybrid nạp lại context)
    # app_id Page Inbox của Meta: tin người trực gõ tay qua Page Inbox / Business Suite mang app_id này.
    fb_page_inbox_app_id: str = "263902037430900"


settings = Settings()
