# Tài liệu Thiết kế Hệ thống — Nền tảng Chatbot đa kênh (Multi-tenant)
### System Design Document (SDD) · v1.0 · 2026-06

> **Mục đích tài liệu:** vừa để **dev mới onboard** hiểu toàn bộ hệ thống, vừa làm **tài liệu bàn giao
> cho khách hàng/đối tác**. Các sơ đồ dùng [Mermaid](https://mermaid.js.org) — xem trực tiếp trên
> GitHub/GitLab/VS Code (extension *Markdown Preview Mermaid*) hoặc dán vào https://mermaid.live.
>
> **Gợi ý tên tài liệu (chuẩn ngành):** đây là một **System Design Document (SDD)** theo tinh thần
> IEEE 1016. Các tên thay thế thường gặp: *Software Architecture Document (SAD)*, *Technical Design
> Document (TDD)*, *Solution Architecture Overview*. Khi bàn giao cho khách không chuyên kỹ thuật, có
> thể tách riêng **Phần I (§1–§4)** thành một “System Overview / Tổng quan giải pháp”.

---

## Mục lục
**PHẦN I — Tổng quan (cho mọi người / khách hàng)**
1. [Hệ thống làm gì](#1-hệ-thống-làm-gì)
2. [Tính năng chính](#2-tính-năng-chính)
3. [Kiến trúc tổng thể (Context)](#3-kiến-trúc-tổng-thể-context)
4. [Các luồng nghiệp vụ chính](#4-các-luồng-nghiệp-vụ-chính)

**PHẦN II — Thiết kế kỹ thuật (cho dev)**
5. [Stack công nghệ](#5-stack-công-nghệ)
6. [Kiến trúc phần mềm & module](#6-kiến-trúc-phần-mềm--module)
7. [Mô hình đa khách (multi-tenant) & tích hợp Dify](#7-mô-hình-đa-khách-multi-tenant--tích-hợp-dify)
8. [Mô hình dữ liệu (ERD)](#8-mô-hình-dữ-liệu-erd)
9. [Sơ đồ tuần tự các luồng](#9-sơ-đồ-tuần-tự-các-luồng)
10. [Máy trạng thái (provisioning & billing)](#10-máy-trạng-thái)
11. [Giao diện API](#11-giao-diện-api)
12. [Bảo mật](#12-bảo-mật)
13. [Triển khai & vận hành](#13-triển-khai--vận-hành)
14. [Độ tin cậy & xử lý lỗi](#14-độ-tin-cậy--xử-lý-lỗi)
15. [Mở rộng & lộ trình](#15-mở-rộng--lộ-trình)
16. [Thuật ngữ](#16-thuật-ngữ)

---

# PHẦN I — TỔNG QUAN

## 1. Hệ thống làm gì

Nền tảng SaaS giúp **chủ shop** tự tạo **chatbot AI** trả lời tin nhắn khách hàng trên **Facebook
Messenger** (và kênh legacy Telegram/Zalo OA). Mỗi shop tự:
- Tạo bot, chọn giọng văn, khai báo thông tin cửa hàng.
- **Dạy bot** bằng tài liệu riêng (PDF/Word/Excel/dán text/cặp Hỏi-Đáp) → bot trả lời dựa trên
  kiến thức đó (RAG — Retrieval Augmented Generation).
- Nối **Fanpage Facebook** → bot tự động trả lời khách 24/7.
- Theo dõi lượng token đã dùng, gói cước, hoá đơn.

**Chủ hệ thống (admin)** quản lý khách hàng, gói cước, hạn mức token, hoá đơn, và xem tổng quan
toàn hệ thống.

Bộ não AI dùng **Dify** (nền tảng LLM self-host) làm tầng suy luận; hệ thống này là **tầng giữa**
(middleware) kết nối các kênh chat ↔ Dify ↔ dữ liệu khách.

## 2. Tính năng chính

| Nhóm | Tính năng |
|---|---|
| **Khách cuối** | Nhắn Fanpage → bot trả lời theo kiến thức shop; giữ ngữ cảnh hội thoại; lệnh `reset`. |
| **Chủ shop** | Đăng ký/đăng nhập; wizard tạo bot 5 bước; nạp KB + kiểm tra tra cứu (hit-test); chat thử; nối Fanpage qua OAuth; bật/tạm dừng/xoá bot; xem token & gói cước. |
| **Admin** | Quản lý khách (khoá/mở/đổi quyền/reset mật khẩu); CRUD gói cước; gán gói + hạn thanh toán; sinh & quản lý hoá đơn; dashboard token toàn hệ thống. |
| **Tự động** | Chặn bot khi khoá/quá hạn/chạm trần token; idempotency chống xử lý trùng; ghi usage để tính tiền; cấp phát tài nguyên Dify (KB + app riêng) cho mỗi bot. |

## 3. Kiến trúc tổng thể (Context)

```mermaid
flowchart LR
    EU["Khách cuối<br/>(Messenger / TG / Zalo)"]
    SO["Chủ shop / Admin<br/>(trình duyệt)"]
    FBP["Facebook Platform<br/>(Graph API + Webhook)"]

    subgraph EDGE["VM Nginx — reverse proxy + TLS"]
        NG["Nginx"]
    end

    subgraph APP["VM Ứng dụng — Docker Compose"]
        WH["Process 1: Webhook (:8001)<br/>FastAPI · 24/7"]
        AD["Process 2: Admin (:8002)<br/>FastAPI API + SPA React"]
    end

    subgraph SHARED["Hạ tầng dùng chung"]
        PG[("PostgreSQL")]
        DF["Dify (self-host)<br/>LLM + RAG"]
    end

    EU --> FBP
    FBP -->|"webhook events"| NG
    SO -->|"https admin.domain"| NG
    NG -->|":8001"| WH
    NG -->|":8002"| AD
    WH --> PG
    AD --> PG
    WH -->|"chat (Service API)"| DF
    AD -->|"Dataset/Console/Service API"| DF
    AD -->|"OAuth + subscribe"| FBP
    WH -->|"send message"| FBP
```

**Hai tiến trình tách biệt, cùng codebase** (`app/core` dùng chung):
- **Webhook (:8001)** — nhận/đáp tin nhắn, chạy 24/7, traffic cao. Tách riêng để **lỗi ở admin
  không làm chết webhook**.
- **Admin (:8002)** — API quản trị + phục vụ SPA React. Traffic thấp.

> Nginx chạy ở VM riêng; firewall chỉ mở `8001/8002` cho IP của Nginx.

## 4. Các luồng nghiệp vụ chính

1. **Trả lời tin nhắn** (kênh → bot → Dify → trả lời + ghi usage). → §9.1
2. **Tạo bot + cấp phát tài nguyên Dify** (KB đồng bộ + app riêng chạy nền). → §9.2
3. **Nối Fanpage qua Facebook OAuth**. → §9.3
4. **Tính tiền & chặn dịch vụ** (gói cước, hạn mức, hoá đơn). → §10.2

---

# PHẦN II — THIẾT KẾ KỸ THUẬT

## 5. Stack công nghệ

| Lớp | Công nghệ |
|---|---|
| Backend | Python 3.12, **FastAPI**, **SQLAlchemy 2.0** (async), Pydantic v2, Alembic (migrations), `httpx`, `tenacity` (retry), `cryptography` (Fernet), `PyJWT`, `bcrypt` |
| CSDL | **PostgreSQL** (JSONB cho cấu hình bot, `ON CONFLICT` upsert cho bộ đếm usage) |
| AI/LLM | **Dify** self-host — Service API (chat), Dataset API (KB), Console API (clone app) |
| Frontend (admin) | **React 18 + TypeScript + Ant Design v5 + Vite**, React Router (BrowserRouter) — thư mục `admin-web/`, build ra `app/admin/static` |
| Hạ tầng | **Docker** (multi-stage: build FE Node 20 → runtime Python), Docker Compose, Nginx (TLS + reverse proxy) |
| Kênh | Facebook Messenger (chính, multi-tenant); Telegram & Zalo OA (legacy, 1 bot chung) |

## 6. Kiến trúc phần mềm & module

```mermaid
flowchart TB
    subgraph P1["Process 1 — Webhook :8001"]
        FBW["facebook.py (multi-tenant)"]
        TGW["telegram.py (legacy)"]
        ZLW["zalo.py (legacy)"]
        ZTK["services/zalo_token (refresh loop)"]
    end

    subgraph P2["Process 2 — Admin :8002"]
        SPA["React SPA (admin-web → static)"]
        RT["routes: auth · bots · knowledge · facebook(oauth)<br/>monitoring · customers · plans · invoices · billing"]
        SV["services: provisioner · prompt_builder"]
    end

    subgraph CORE["app/core — DÙNG CHUNG (nguyên tắc: không copy-paste giữa 2 process)"]
        MD["models.py (SQLAlchemy)"]
        RP["repository.py (truy cập DB)"]
        BL["billing.py (can_serve / compute_invoice)"]
        DCS["dify_client · dify_dataset · dify_console"]
        SEC["security (JWT) · crypto (Fernet)"]
        CFG["config.py (.env)"]
        DBX["database.py (engine/session)"]
    end

    PG[("PostgreSQL")]
    DF["Dify"]

    SPA --> RT --> SV
    P1 --> CORE
    P2 --> CORE
    RP --> PG
    DCS --> DF
```

**Bản đồ thư mục (rút gọn):**
```
app/
├── core/            # Tầng dùng chung: models, repository, billing, dify_*, security, crypto, config
├── webhook/         # PROCESS 1 (:8001): facebook.py, telegram.py, zalo.py, main.py
├── admin/           # PROCESS 2 (:8002)
│   ├── routes/      # auth, bots, knowledge, facebook(oauth), monitoring, customers, plans, invoices, billing
│   ├── services/    # provisioner (cấp phát Dify), prompt_builder (build inputs)
│   ├── static/      # SPA build output (sinh ra khi build)
│   └── main.py      # FastAPI + mount SPA (có SPA fallback cho BrowserRouter)
├── clients/         # SDK gửi tin ra: facebook, telegram, zalo_oa
├── studios/         # template DSL Dify (RAG) để clone app
└── shared_schemas.py# Pydantic schemas (API contract)
admin-web/           # Source React (TS + AntD) — build vào app/admin/static
migrations/          # Alembic (0001..0005)
```

## 7. Mô hình đa khách (multi-tenant) & tích hợp Dify

Hệ thống hỗ trợ **2 chế độ bot** (`bots.bot_mode`):

| Chế độ | Cách hoạt động | Khi nào |
|---|---|---|
| **shared** (legacy) | Dùng **một app Dify chung** (key trong `.env`). Phân biệt khách bằng biến `inputs` (`bot_persona`, `shop_name`, `shop_info`, `qa_content`) build sẵn và lưu ở `bots.dify_inputs`. | Bot cũ, hoặc khi app riêng **chưa** provision xong. |
| **dedicated** (mới) | Mỗi bot có **KB (dataset) riêng** + **app Dify riêng** (clone từ DSL template RAG), dùng **Service API key riêng** (mã hoá Fernet trong DB). App tự chứa prompt + KB nên **không cần `inputs`**. | Bot tạo mới qua wizard Studio+KB. |

**Quy tắc chọn lúc chat** (cả webhook lẫn chat thử):
```
nếu bot có dify_app_api_key_enc  -> dùng api_key riêng, inputs = None  (RAG từ KB riêng)
ngược lại                        -> dùng key chung (.env), inputs = bot.dify_inputs
```

**3 API của Dify được dùng:**
- **Service API** (`dify_client`): gửi chat (streaming), gom câu trả lời + token ở event `message_end`.
- **Dataset API** (`dataset_client`): tạo/ xoá KB, nạp tài liệu (file/text/qa), poll trạng thái index, hit-test.
- **Console API** (`console_client`): import DSL → clone app riêng → publish → cấp Service key. *(Nếu Console
  API chưa cấu hình → bỏ qua, bot chạy chế độ shared.)*

## 8. Mô hình dữ liệu (ERD)

```mermaid
erDiagram
    CUSTOMER ||--o{ BOT : "sở hữu"
    PRICING_PLAN ||--o{ CUSTOMER : "gán cho"
    CUSTOMER ||--o{ MONTHLY_INVOICE : "có"
    CUSTOMER ||--o{ MONTHLY_USAGE : "đếm/tháng"
    CUSTOMER ||--o{ OAUTH_SESSION : "phiên OAuth tạm"
    BOT ||--o{ FANPAGE_LINK : "nối page"
    BOT ||--o{ KNOWLEDGE_DOCUMENT : "tài liệu KB"
    BOT ||--o{ USAGE_LOG : "log token"

    CUSTOMER {
        uuid id PK
        string email UK
        string password_hash
        bool is_admin
        bool is_active
        uuid plan_id FK
        datetime plan_expires_at
        datetime suspended_at
    }
    BOT {
        uuid id PK
        uuid customer_id FK
        string name
        string tone
        jsonb shop_info
        jsonb qa_pairs
        jsonb dify_inputs
        string bot_mode "shared|dedicated"
        string dify_app_id
        text dify_app_api_key_enc "Fernet"
        string dify_dataset_id
        string provision_status "pending..ready|error"
        string status "draft|active|paused"
    }
    FANPAGE_LINK {
        uuid id PK
        uuid bot_id FK
        string fb_page_id UK
        text page_access_token_enc "Fernet"
    }
    KNOWLEDGE_DOCUMENT {
        uuid id PK
        uuid bot_id FK
        string dify_document_id
        string source_type "file|text|qa"
        string status "queued..completed|error"
    }
    USAGE_LOG {
        bigint id PK
        uuid bot_id FK
        string message_id UK "chống ghi trùng"
        int total_tokens
        numeric dify_total_price "giá vốn"
    }
    PRICING_PLAN {
        uuid id PK
        string code UK
        numeric price_monthly
        bigint included_tokens
        numeric overage_price_per_million
        bigint hard_cap_tokens "NULL=không chặn"
        int max_bots
    }
    MONTHLY_USAGE {
        uuid customer_id PK,FK
        string period PK "YYYY-MM"
        bigint total_tokens
        int chat_count
    }
    MONTHLY_INVOICE {
        uuid id PK
        uuid customer_id FK
        string period "YYYY-MM"
        numeric total_amount
        string status "draft|issued|paid|void"
    }
    OAUTH_SESSION {
        uuid id PK
        uuid customer_id FK
        uuid bot_id FK
        text pages_enc "Fernet, TTL 10'"
        datetime expires_at
    }
```

**Bảng hạ tầng webhook (legacy, không vẽ ở trên):**
- `conversation_mapping` — map `(platform, user_id) → dify_conversation_id` giữ ngữ cảnh.
- `oa_tokens` — token Zalo OA (persist qua restart).
- `processed_messages` — bảng idempotency `(platform, message_id)` chống xử lý trùng.

**Ghi chú thiết kế dữ liệu:**
- `monthly_usage` là **bộ đếm O(1)** theo khách/tháng (upsert `ON CONFLICT`) để **chặn quota nhanh** ở
  webhook — không phải `SUM(usage_logs)` mỗi tin. `usage_logs` giữ chi tiết theo bot (báo cáo + hoá đơn).
- Token nhạy cảm (`page_access_token`, app Service key, danh sách page OAuth) **luôn mã hoá Fernet**
  trước khi lưu. Mật khẩu khách **bcrypt**.
- `monthly_invoices` **snapshot** thông tin gói tại thời điểm phát hành → đổi giá gói về sau không sai sổ cũ.

## 9. Sơ đồ tuần tự các luồng

### 9.1 Trả lời tin nhắn (Facebook → Dify → trả lời + billing)

```mermaid
sequenceDiagram
    actor U as Khách (Messenger)
    participant FB as Facebook
    participant WH as Webhook (:8001)
    participant DB as PostgreSQL
    participant DF as Dify

    U->>FB: Nhắn tin
    FB->>WH: POST /webhook/facebook (entry/messaging)
    WH->>WH: Verify HMAC-SHA256 (X-Hub-Signature-256)
    WH->>DB: Idempotency? (processed_messages)
    WH-->>FB: 200 OK (ack ngay, tránh FB retry)
    Note over WH: Xử lý NỀN (BackgroundTask)
    WH->>DB: get_fanpage_by_page_id → bot + customer + plan + token
    alt bot.status = paused
        WH-->>WH: bỏ qua
    else
        WH->>DB: get_month_tokens(customer)
        WH->>WH: can_serve()? (suspended / overdue / over_cap)
        alt Bị chặn
            WH->>FB: send BLOCKED_REPLY_MESSAGE
        else OK
            WH->>FB: send_typing(on)
            WH->>DB: get conversation_id
            WH->>DF: chat(streaming, api_key riêng | inputs chung)
            DF-->>WH: answer + usage(token) @ message_end
            WH->>FB: send_message(answer)
            WH->>DB: save conversation_id (nếu mới)
            WH->>DB: record_usage + upsert monthly_usage
        end
    end
    FB->>U: Hiển thị trả lời
```

> **Quan trọng:** token chỉ được ghi khi `usage_received = true` (bắt được `message_end`). Nếu stream
> đứt giữa chừng, hệ thống vẫn trả lời khách nhưng **không** ghi usage (tránh tính tiền sai = 0 token).

### 9.2 Tạo bot & cấp phát tài nguyên Dify

```mermaid
sequenceDiagram
    actor S as Chủ shop (SPA)
    participant AD as Admin (:8002)
    participant DB as PostgreSQL
    participant DS as Dify Dataset API
    participant CS as Dify Console API

    S->>AD: POST /bots (tên, ngành, giọng, shop_info)
    AD->>DB: INSERT bot (bot_mode=dedicated, provision_status=pending, dify_inputs build sẵn)
    AD->>DS: create_dataset (KB riêng)  [ĐỒNG BỘ]
    DS-->>AD: dataset_id
    AD->>DB: provision_status = kb_ready
    AD-->>S: 201 (bot, kb_ready) → vào bước nạp tài liệu ngay
    Note over AD: BackgroundTask: clone app riêng (chậm/brittle)
    AD->>CS: import DSL (RAG) → repoint KB → publish → tạo Service key
    CS-->>AD: app_id + service key
    AD->>DB: lưu key (Fernet), provision_status = ready
    loop SPA poll mỗi 1.5s
        S->>AD: GET /bots/{id}/provision-status
        AD-->>S: {status, kb_ready, app_ready}
    end
```

### 9.3 Nối Fanpage qua Facebook OAuth

```mermaid
sequenceDiagram
    actor S as Chủ shop (SPA)
    participant AD as Admin (:8002)
    participant FB as Facebook (OAuth/Graph)
    participant DB as PostgreSQL

    S->>AD: GET /facebook/oauth/url?bot_id
    AD-->>S: authorize_url (state = JWT ký, TTL 10')
    S->>FB: Redirect: đăng nhập + cấp quyền page
    FB->>AD: GET /facebook/oauth/callback?code&state
    AD->>FB: đổi code → user token → long-lived token
    AD->>FB: GET /me/accounts (page + page_access_token)
    AD->>DB: INSERT oauth_sessions (pages mã hoá Fernet, TTL 10')
    AD-->>S: Redirect SPA: /?fb_session=...&bot_id=...
    S->>AD: GET /facebook/oauth/pages?session
    AD-->>S: danh sách page (KHÔNG kèm token)
    S->>AD: POST /facebook/oauth/link {session, fb_page_id}
    AD->>FB: POST /{page}/subscribed_apps (subscribe webhook)
    AD->>DB: INSERT fanpage_links (token Fernet) · bot.status=active · xoá session
    AD-->>S: 201 (đã nối)
```

> Page token **chỉ ở server** (mã hoá), không bao giờ lộ ra trình duyệt. `state` là JWT ký để chống CSRF
> và mang `customer_id`/`bot_id` qua vòng OAuth.

## 10. Máy trạng thái

### 10.1 Provisioning của bot (`bots.provision_status`)

```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> provisioning: bắt đầu tạo KB
    provisioning --> kb_ready: tạo KB xong (Dataset API)
    kb_ready --> ready: clone app riêng xong (Console API)
    provisioning --> error: lỗi tạo KB
    kb_ready --> error: lỗi clone app
    error --> provisioning: retry (idempotent)
    ready --> [*]
    note right of kb_ready
        Bot đã dùng được:
        chạy chế độ "shared" tới khi "ready"
    end note
```

### 10.2 Quyết định phục vụ & vòng đời billing

`can_serve(customer, used_tokens)` — gọi trước mỗi tin ở webhook:

```mermaid
flowchart TD
    A["Tin nhắn tới bot"] --> B{"customer.is_active?"}
    B -- "Không" --> X["suspended → CHẶN"]
    B -- "Có" --> C{"now > plan_expires_at + grace?"}
    C -- "Có" --> Y["overdue → CHẶN"]
    C -- "Không" --> D{"used_tokens >= hard_cap?"}
    D -- "Có" --> Z["over_cap → CHẶN"]
    D -- "Không" --> OK["PHỤC VỤ → gọi Dify"]
    X --> R["Gửi BLOCKED_REPLY_MESSAGE"]
    Y --> R
    Z --> R
```

**Vòng đời gói cước & hoá đơn:**
- Đăng ký → auto gán gói **trial** (`default_plan_code`, `trial_days`).
- 2 ngưỡng token: **included** (tính tiền vượt = overage) và **hard_cap** (chạm là chặn). `hard_cap = NULL` → không chặn theo usage.
- Quá `plan_expires_at` + `overdue_grace_days` → **overdue** → chặn.
- Admin **sinh hoá đơn tháng** (`compute_invoice` = `plan_price + overage`), **đánh dấu đã thu** → gia hạn `plan_expires_at` +30 ngày.
- Trạng thái hoá đơn: `draft → issued → paid | void`. Thanh toán **thủ công** (chuyển khoản ngoài hệ thống).

### 10.3 Wizard tạo bot (UI, 5 bước)

```mermaid
flowchart LR
    S1["1. Cơ bản<br/>tên · ngành · giọng"] --> S2["2. Knowledge Base<br/>file · text · Hỏi-Đáp · hit-test"]
    S2 --> S3["3. Thông tin shop"]
    S3 --> S4["4. Chat thử"]
    S4 --> S5["5. Nối Fanpage<br/>OAuth hoặc thủ công"]
    S5 --> DONE["Bot active"]
```

## 11. Giao diện API

REST + JSON. Khách xác thực bằng **JWT Bearer** (lưu `localStorage`). Cùng-origin với SPA (không CORS riêng).

| Nhóm | Endpoint tiêu biểu | Quyền |
|---|---|---|
| Auth | `POST /auth/register` · `POST /auth/login` · `GET /auth/me` | công khai / khách |
| Bot | `GET/POST /bots` · `GET/PUT/DELETE /bots/{id}` · `PATCH /bots/{id}/status` · `GET /bots/{id}/provision-status` · `POST /bots/{id}/provision-retry` · `POST /bots/{id}/test-chat` | chủ bot |
| Knowledge | `GET /bots/{id}/knowledge` · `POST .../knowledge/{text|file|qa}` · `DELETE .../knowledge/{docId}` · `POST .../knowledge/hit-test` | chủ bot |
| Fanpage / OAuth | `GET/POST/DELETE /bots/{id}/fanpages...` · `GET /facebook/oauth/{url,pages}` · `POST /facebook/oauth/link` · `GET /facebook/oauth/callback` | chủ bot |
| Monitoring | `GET /monitoring/me` · `GET /monitoring/bots/{id}` · `GET /monitoring/overview` | khách / **admin** (overview) |
| Billing (khách) | `GET /billing/me` | khách |
| Admin – khách | `GET /admin/customers[...]` · `POST .../suspend|activate|reset-password` · `PATCH .../role|plan` · `DELETE` | **admin** |
| Admin – gói | `GET/POST /admin/plans` · `PATCH/DELETE /admin/plans/{id}` | **admin** |
| Admin – hoá đơn | `GET /admin/invoices` · `POST /admin/invoices/generate` · `POST .../{id}/{mark-paid|void}` | **admin** |
| Webhook (Process 1) | `GET/POST /webhook/facebook` · `/webhook/telegram` · `/webhook/zalo` | nền tảng (chữ ký) |

> Định nghĩa schema đầy đủ: `app/shared_schemas.py` (Pydantic) — cũng là nguồn cho TS types ở `admin-web/src/api/types.ts`.

## 12. Bảo mật

| Khía cạnh | Cơ chế |
|---|---|
| Mật khẩu khách | **bcrypt** (hash, không lưu plaintext). |
| Phiên đăng nhập | **JWT HS256** (`jwt_secret`), hạn 7 ngày; 401 → SPA tự đăng xuất. |
| Token nhạy cảm | **Fernet** mã hoá: `page_access_token`, app Service key, danh sách page OAuth (`pages_enc`). |
| Webhook FB | Verify **HMAC-SHA256** `X-Hub-Signature-256` bằng `FB_APP_SECRET`. |
| OAuth CSRF | `state` = JWT ký (mang `customer_id`/`bot_id`, TTL 10'); page token chỉ ở server. |
| Idempotency | Bảng `processed_messages` + `UNIQUE(message_id)` ở `usage_logs` chống xử lý/tính trùng. |
| Phân quyền | `get_current_customer` (chủ tài nguyên) vs `require_admin` (chủ hệ thống). Mọi bot/KB kiểm tra `customer_id`. |
| Rò rỉ log | Tắt `httpx` INFO (URL chứa token); secrets không log. |
| Mạng | Firewall chỉ mở 8001/8002 cho IP Nginx; TLS do Nginx; Console API Dify chỉ IT chạm. |

## 13. Triển khai & vận hành

**Hai container từ MỘT image** (`docker-compose.yml`):
- `webhook` → `uvicorn app.webhook.main:app :8001` (2 workers)
- `admin` → `uvicorn app.admin.main:app :8002` (2 workers)

**Docker build (multi-stage):**
```mermaid
flowchart LR
    A["Stage 1: node:20<br/>build admin-web (Vite)"] -->|"dist → app/admin/static"| B["Stage 2: python:3.12<br/>cài deps + copy app + static"]
    B --> C["Image chạy webhook/admin"]
```
→ Server **không cần cài Node**; FE build ngay trong image.

**Cấu hình (`.env`) — nhóm chính:** `DATABASE_URL`; Dify (`DIFY_API_BASE/KEY`, `DIFY_DATASET_API_KEY`,
embedding/LLM model, Console API); bảo mật (`TOKEN_ENCRYPTION_KEY` Fernet, `JWT_SECRET`); Facebook
(`FB_APP_ID/SECRET/VERIFY_TOKEN`, `ADMIN_PUBLIC_URL`); billing (`DEFAULT_PLAN_CODE`, `TRIAL_DAYS`,
`OVERDUE_GRACE_DAYS`, `BLOCKED_REPLY_MESSAGE`).

**Migrations:** Alembic (`migrations/versions/0001..0005`). Production đặt `AUTO_CREATE_TABLES=false`
và chạy `alembic upgrade head`. `0005_billing` seed sẵn 4 gói mock (trial/starter/pro/business).

**Nginx:** `admin.domain → :8002`, `webhook.domain → :8001`. SPA dùng **BrowserRouter** nên admin
process có **SPA fallback** (path lạ → `index.html`) — router API ưu tiên trước, không bị che.

**Healthcheck:** `GET /health` ở cả hai process.

## 14. Độ tin cậy & xử lý lỗi

- **Ack nhanh + xử lý nền:** webhook trả `200` ngay, gọi Dify trong `BackgroundTask` → FB không retry vì chậm.
- **Idempotency 2 lớp:** `processed_messages` (trước xử lý) + `UNIQUE message_id` (lúc ghi usage).
- **Retry có kiểm soát:** gọi Dify retry 2 lần (timeout/connect) bằng `tenacity`.
- **Fallback câu trả lời:** lỗi Dify/timeout → gửi câu xin lỗi thân thiện thay vì im lặng.
- **Provisioning chịu lỗi:** không raise — ghi `provision_status=error` + `provision_error` để UI hiển thị
  và cho **retry**; rollback app “mồ côi” nếu clone dở dang; xoá KB/app best-effort khi xoá bot.
- **Tách tiến trình:** admin lỗi không ảnh hưởng webhook (và ngược lại).
- **Ghi usage an toàn:** chỉ ghi khi bắt được token; upsert đếm tháng trong cùng transaction.

## 15. Mở rộng & lộ trình

- **App-per-tenant (Console API)** đã hiện diện (clone DSL RAG); có thể bật/tắt bằng cấu hình Console.
- **Đa kênh:** Telegram/Zalo hiện legacy (1 bot chung) — có thể nâng lên multi-tenant theo mẫu Facebook.
- **Backlog FE (§9 của `KE_HOACH_FRONTEND_REACT.md`):** TanStack Query thay polling thủ công; Modal thay
  confirm/prompt; bảng search/sort/paging — dành cho dev intern.
- **Thanh toán:** hiện thủ công; có thể tích hợp cổng thanh toán + tự sinh/đối soát hoá đơn.
- **Quan sát:** thêm metrics/alerting (Prometheus/Grafana), structured logging.

## 16. Thuật ngữ

| Từ | Nghĩa |
|---|---|
| **Tenant / khách** | Một chủ shop (record `customers`). |
| **Bot** | Một cấu hình chatbot của khách (`bots`). |
| **KB (Knowledge Base)** | Kho tri thức riêng của bot trên Dify (dataset) để RAG. |
| **RAG** | Retrieval Augmented Generation — LLM trả lời dựa trên tài liệu đã nạp. |
| **shared / dedicated** | Bot dùng app Dify chung (qua `inputs`) / app + KB riêng (qua Service key). |
| **provision** | Cấp phát tài nguyên Dify (KB + app) cho bot. |
| **inputs** | Biến truyền vào app Dify chung để cá nhân hoá (persona/shop/Q&A). |
| **included / hard_cap** | Hạn mức token tính tiền / trần cứng chặn dịch vụ. |
| **overage** | Phần token vượt `included`, tính thêm tiền. |
| **idempotency** | Đảm bảo một message xử lý đúng 1 lần dù webhook gửi lặp. |

---

*Tài liệu sống — cập nhật khi kiến trúc thay đổi. Tham chiếu chéo: `README.md`, `DEPLOY_UBUNTU.md`,
`KE_HOACH_*.md`, `KE_HOACH_FRONTEND_REACT.md`. Mã nguồn là nguồn chân lý (source of truth).*
