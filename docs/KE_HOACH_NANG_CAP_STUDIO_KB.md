# Kế hoạch nâng cấp luồng tạo Chatbot — tích hợp Dify **Studio** + **Knowledge Base**

> Mục tiêu: biến luồng tạo bot của client (đang quá đơn giản — chỉ nhồi 4 chuỗi text vào
> **1 app Dify chung**) thành luồng **mỗi shop = 1 app Dify riêng (clone từ DSL mẫu) + 1 Knowledge Base riêng**,
> nạp tri thức bằng **File / dán text / Q&A** và trả lời bằng **RAG thật**.
>
> Quyết định kiến trúc (phiên 2026-06-08): **App-per-tenant** (clone DSL) + **KB-per-tenant**.
> Ràng buộc UX: **client không rành IT vẫn dùng được**; mọi cấu hình "khó" phải do admin/IT lo sẵn (xem §2).

---

## 0. Hiện trạng & khoảng cách

| Hạng mục | Hiện tại | Sau nâng cấp |
|---|---|---|
| App Dify | 1 app **chung**, phân biệt bằng `inputs` | **1 app/shop**, clone từ DSL mẫu |
| Tri thức | 4 chuỗi text nhồi vào prompt (`qa_content`…) | **KB riêng/shop** (file + text + Q&A) → **RAG** |
| Tạo app | Không tạo (dùng key chung trong `.env`) | **Console API** clone app + cấp Service API key/shop |
| Bảng `bots` | Không lưu `dify_app_id`/key | Lưu `dify_app_id`, `dify_app_api_key_enc`, `dify_dataset_id`, trạng thái provision |
| Chat | `dify_client` dùng **key chung** | `dify_client` dùng **key riêng của bot** |
| Wizard | 5 bước, không có KB | Thêm bước **Tri thức**, có trạng thái index, provision chạy nền |

**Chặn kỹ thuật quan trọng:** Dify **Service API (key theo app) KHÔNG tạo được app**. Muốn clone app/workflow
phải gọi **Console API** — chính là API mà web UI Dify dùng (đăng nhập bằng tài khoản **owner workspace**).
Console API **không có tài liệu chính thức ổn định** → đây là rủi ro lớn nhất của hướng này (xem §8).

Ngoài ra trong DSL export (`app/studios/Final test.yml`), `dataset_ids` bị **mã hoá** (vd
`5eWwXvVooxmYqXtwlnR9SP...`), không phải UUID thật. Khi clone cho shop mới ta **phải repoint** node
`knowledge-retrieval` sang dataset mới của shop (xem §4, bước P2).

---

## 2. ⚠️ Những thứ KHÓ với người không rành IT — admin/IT phải lo SẴN (đọc trước)

> Triết lý: **client chỉ thao tác 3 thứ — Nhập thông tin shop, Tải tài liệu, Nối Fanpage.**
> Tất cả bên dưới là việc của bạn (admin/IT), làm **1 lần** rồi giấu khỏi client.

| # | Cấu hình | Vì sao khó với non-IT | Cách xử lý (giấu khỏi client) |
|---|---|---|---|
| 1 | **Tài khoản owner workspace Dify** (email+mật khẩu để gọi Console API) | Là "chìa khoá vạn năng" của Dify; lộ là mất toàn bộ. Token hết hạn phải refresh. Có 2FA thì script gãy. | Lưu trong `.env` server (không vào DB, không UI). Dùng 1 tài khoản service riêng, **tắt 2FA** cho tài khoản đó. Chỉ IT chạm. |
| 2 | **API key model LLM + Embedding** trong Dify (vd Gemini `gemini-embedding-001`) | Client không có/không biết lấy API key của Google/OpenAI; cũng không hiểu "embedding". Thiếu key → **KB không index được**. | IT cấu hình **Model Provider** trong Dify Settings **1 lần**. Client không bao giờ thấy. |
| 3 | **Knowledge Base API key** (key riêng cho Dataset API, khác Service API key) | Dễ nhầm 2 loại key; client không phân biệt nổi. | IT tạo 1 lần, để trong `.env` (`DIFY_DATASET_API_KEY`). |
| 4 | **Facebook App** (App ID/Secret/verify token + duyệt quyền `pages_messaging`) | Tạo FB App, qua App Review của Meta — cực khó với chủ shop. | IT dựng **1 FB App dùng chung**; client chỉ bấm "Nối Fanpage" (OAuth). Đã có sẵn luồng này. |
| 5 | **DSL template** (workflow Studio mẫu để clone) | Sửa workflow Dify cần hiểu node, biến, RAG. | IT thiết kế & "đăng ký" template (xem §3). Client chỉ **chọn loại bot** từ danh sách. |
| 6 | **Reranking model** (tùy chọn, tăng chất lượng RAG) | Khái niệm nâng cao, cần thêm provider. | Mặc định tắt; IT bật sau nếu cần. Không lộ ra client. |
| 7 | **Phiên bản Dify** | Console API đổi giữa các bản → script clone có thể gãy khi nâng cấp Dify. | **Pin version** Dify (1.14.2), có "contract test" cảnh báo khi key API đổi (xem §8). |

> Trên UI client: **ẩn hoàn toàn** mọi khái niệm "app_id", "dataset_id", "API key", "embedding", "DSL".
> Chỉ hiển thị ngôn ngữ đời thường: *"Đang tạo trợ lý…", "Đang học tài liệu (2/5)…", "Sẵn sàng ✓"*.

---

## 3. Kiến trúc đích

```
                 ┌─────────────────────── Server của bạn (FastAPI) ───────────────────────┐
Client (chủ shop) │  admin (:8002)            provisioning worker            webhook (:8001) │
   │ UI dễ dùng    │      │                          │                            │          │
   ▼              │      ▼                          ▼                            ▼          │
[Wizard] ───────► │  bots API ──► provision_bot() ──► DifyConsoleClient   DifyChatClient(key/bot)
   │ upload tài liệu│      │            (async)        DifyDatasetClient          │          │
   ▼              │      ▼                          │                            │          │
[Tri thức] ─────► │  knowledge API ───────────────► (KB của shop)                │          │
                 └────────────────────────────────────┼────────────────────────────┼────────┘
                                                       ▼                            ▼
                                              ┌──────────────── Dify self-host (1.14.2) ─────────┐
                                              │  Console API   →  App riêng/shop (clone DSL)      │
                                              │  Dataset API   →  KB riêng/shop (file/text/Q&A)   │
                                              │  Service API   →  chat (mỗi app 1 key)            │
                                              └──────────────────────────────────────────────────┘
```

**Template & "đăng ký template":** mỗi loại bot (vd *CSKH bán hàng*, *Tư vấn dịch vụ*) = 1 file DSL mẫu
trong `app/studios/templates/*.yml`. Đăng ký qua bảng `bot_templates` (hoặc file config): `name`, `dsl_path`,
mô tả, danh sách biến cần điền. Client **chọn template**, không sửa workflow.

---

## 4. Luồng provisioning (clone app + KB) — trái tim của đợt này

Khi client xong bước "Thông tin cơ bản" → tạo `Bot(status=provisioning)` rồi chạy **nền** (async) các bước:

- **P0 — Auth Console:** `DifyConsoleClient` login bằng owner creds → `access_token` (+ refresh khi hết hạn).
- **P1 — Tạo KB:** Dataset API `POST /v1/datasets` (indexing `high_quality`, gắn embedding model) → `dataset_id` (UUID thật). Lưu vào `bot.dify_dataset_id`.
- **P2 — Clone app từ DSL:**
  1. `POST /console/api/apps/imports` `{mode:"yaml-content", yaml_content: <DSL template>}` → `app_id` (+ confirm nếu thiếu plugin).
  2. Lấy workflow draft → **repoint** mọi node `knowledge-retrieval`: `dataset_ids = [bot.dify_dataset_id]`; điền các biến mẫu (persona, shop_name…) nếu template có.
  3. `POST .../workflows/draft` (cập nhật) → `POST .../workflows/draft/publish`.
- **P3 — Cấp Service API key:** `POST /console/api/apps/{app_id}/api-keys` → `token` → **mã hoá Fernet** → `bot.dify_app_api_key_enc`.
- **P4 — Verify:** gọi thử `chat-messages` bằng key mới (1 câu "ping") → nếu OK đặt `bot.status=ready`, lỗi → `error` + lưu `provision_error`, **rollback** (xoá app+dataset mồ côi).

> Trạng thái `provision_status`: `pending → provisioning → ready | error`. Webhook **từ chối** đẩy bot lên `active`
> nếu chưa `ready`. UI poll `GET /bots/{id}/provision-status` và hiển thị thân thiện.

**Nạp tri thức (sau khi có dataset):** mỗi nguồn → 1 "document" trong KB của bot:
- File: `POST /v1/datasets/{id}/document/create-by-file` (multipart, hỗ trợ PDF/Word/Excel/TXT/MD).
- Text dán: `POST /v1/datasets/{id}/document/create-by-text`.
- Q&A: ghép cặp Q/A thành text (hoặc dùng chế độ Q&A của Dify) → `create-by-text`.
- Poll `GET /v1/datasets/{id}/documents/{doc}/indexing-status` → cập nhật `KnowledgeDocument.status`.

---

## 5. Thay đổi Backend

### 5.1 Data model (Alembic `0003_studio_kb`)
- `bots` thêm: `dify_app_id` (str, nullable), `dify_app_api_key_enc` (Text), `dify_dataset_id` (str),
  `template_id` (str/FK), `provision_status` (str, default `pending`), `provision_error` (Text, nullable).
- **`bot_templates`** (hoặc file config): `id`, `name`, `description`, `dsl_path`, `variables` (JSONB).
- **`knowledge_documents`**: `id`, `bot_id` (FK), `dify_document_id`, `dataset_id`, `source_type`
  (`file`/`text`/`qa`), `title`, `filename`, `char_count`, `status` (`queued`/`indexing`/`completed`/`error`),
  `error` (nullable), `created_at`.

### 5.2 Client mới (`app/core/`)
- **`dify_console.py` — `DifyConsoleClient`**: `login()/refresh()`, `import_dsl()`, `get_draft()/update_draft()/publish()`,
  `create_api_key()`, `delete_app()`. ⚠️ Bọc kỹ: retry, timeout, log rõ, **guard version** (xem §8).
- **`dify_dataset.py` — `DifyDatasetClient`** (dùng `DIFY_DATASET_API_KEY`): `create_dataset()`,
  `create_document_by_text()/by_file()`, `indexing_status()`, `list_documents()`, `delete_document()`, `delete_dataset()`.
- **`dify_client.py`**: `chat()` nhận thêm `api_key` (per-bot). Bỏ phụ thuộc cứng vào key chung (giữ key chung cho legacy Telegram/Zalo).

### 5.3 Service provisioning (`app/admin/services/provisioner.py`)
- `provision_bot(bot)` orchestrate P0–P4 (idempotent, có rollback).
- `deprovision_bot(bot)` khi xoá bot: xoá app + dataset trên Dify (tránh rác & tốn phí).
- Chạy async: bắt đầu bằng `BackgroundTasks`; nếu cần bền hơn → worker nhỏ (RQ/arq) + bảng job. (Khuyến nghị: giai đoạn đầu dùng BackgroundTasks + cột status, đủ cho 10–50 shop.)

### 5.4 API mới (`app/admin/routes/`)
- `bots.py`: `create_bot` → tạo bot `pending` + kick provisioning; thêm `GET /bots/{id}/provision-status`.
- **`knowledge.py`** (mới): `GET /bots/{id}/knowledge` (list docs + status), `POST .../knowledge/text`,
  `POST .../knowledge/file` (upload), `POST .../knowledge/qa`, `DELETE .../knowledge/{doc_id}`, `POST .../knowledge/{doc_id}/retry`.
- `test_chat`: dùng `bot.dify_app_api_key_enc` (giải mã) thay key chung.

### 5.5 Config (`.env`) bổ sung
```
DIFY_CONSOLE_BASE=https://dify.cua-ban.com/console/api
DIFY_CONSOLE_EMAIL=service-owner@cua-ban.com      # ⚠️ tài khoản owner, tắt 2FA
DIFY_CONSOLE_PASSWORD=********                      # ⚠️ chỉ IT chạm
DIFY_DATASET_API_KEY=dataset-...                    # ⚠️ KB API key (khác Service key)
DIFY_EMBEDDING_PROVIDER=langgenius/gemini/google
DIFY_EMBEDDING_MODEL=gemini-embedding-001
DIFY_DEFAULT_TEMPLATE=app/studios/templates/cskh_ban_hang.yml
```

---

## 6. Thay đổi Frontend (Wizard "dễ dùng" cho non-IT)

Wizard mới (giữ phong cách SPA vanilla hiện có), ngôn ngữ đời thường, **ẩn mọi thuật ngữ kỹ thuật**:

1. **Thông tin cơ bản** — tên, "bạn bán gì", giọng văn, **chọn loại trợ lý** (= template). Bấm "Tạo" →
   hiện màn **"Đang khởi tạo trợ lý…"** (progress, poll provision-status). Lỗi → thông báo thân thiện + nút "Thử lại"/"Báo hỗ trợ".
2. **Dạy bot bằng tài liệu (KB)** — *mới*:
   - 3 tab: **Tải tệp** (kéo-thả PDF/Word/Excel) · **Dán nội dung** · **Câu hỏi – Đáp**.
   - Danh sách tài liệu kèm trạng thái: ⏳ *Đang học* → ✅ *Đã học* / ⚠️ *Lỗi (thử lại)*.
   - Gợi ý mẫu ("Tải bảng giá, chính sách đổi trả, FAQ…").
3. **Thông tin shop** — như cũ (giờ/đc/sđt/web) → đẩy vào persona.
4. **Chat thử** — chat với app riêng của bot (RAG thật từ KB vừa nạp).
5. **Nối Fanpage** — như cũ (OAuth, đã có).

UX guardrails:
- Không bao giờ hiển thị `app_id/dataset_id/key/lỗi raw`. Map lỗi Dify → câu tiếng Việt dễ hiểu.
- Bước 2 chỉ mở khi `status=ready` (app+KB đã tạo xong). Trong lúc provisioning, cho điền form nhưng **disable upload**.
- Empty state hướng dẫn từng bước.

---

## 7. Lộ trình (phân đợt để giảm rủi ro Console API)

| Đợt | Nội dung | Kết quả kiểm chứng |
|---|---|---|
| **0. Tiền đề (IT)** | Cấu hình embedding/LLM provider trong Dify; tạo `DIFY_DATASET_API_KEY`; tạo tài khoản owner; chuẩn hoá 1 DSL template sạch (bỏ dataset cứng, thêm biến). | Tạo dataset + index 1 file **bằng tay/curl** chạy được. |
| **1. KB plumbing** | `DifyDatasetClient` + bảng `knowledge_documents` + API knowledge + bước Wizard "Tri thức". (Chưa clone app — test trên 1 dataset.) | Upload file → index `completed`; retrieve trả đúng đoạn. |
| **2. Console provisioning** | `DifyConsoleClient`: import DSL → repoint dataset → publish → cấp Service key. `provisioner.provision_bot`. | Tạo bot mới sinh ra **app + KB riêng**; chat thử dùng key riêng OK. |
| **3. Wire chat/webhook** | `chat()` per-bot key; webhook chỉ `active` khi `ready`; async + màn progress. | Tin FB → app riêng của shop trả lời bằng RAG. |
| **4. UX & guardrails** | Hoàn thiện wizard, map lỗi thân thiện, ẩn thuật ngữ, retry. | Người non-IT tạo bot end-to-end không cần trợ giúp. |
| **5. Hardening** | `deprovision_bot` khi xoá; rollback app/KB mồ côi; quota/chi phí; contract-test Console API; migration bot cũ. | Xoá bot dọn sạch Dify; cảnh báo khi Dify đổi API. |

> Đợt 1 **đứng độc lập có giá trị** (RAG chạy trên KB) và dùng lại được cho Đợt 2 → làm trước để "khử rủi ro"
> phần Console API trước khi cam kết sâu.

---

## 8. Rủi ro & giảm thiểu

| Rủi ro | Mức | Giảm thiểu |
|---|---|---|
| **Console API không ổn định** giữa các bản Dify | 🔴 Cao | Pin Dify 1.14.2; gom mọi call console vào **1 module**; viết **contract test** (gọi thật trên server staging) chạy sau mỗi lần nâng Dify; có cờ tắt provisioning để fallback thủ công. |
| `dataset_ids` trong DSL bị mã hoá → repoint sai | 🟠 | Sau publish, **hit-test** retrieval bằng câu mẫu; chỉ đặt `ready` khi retrieve trả đúng dataset của bot. |
| Token owner/Service key lộ | 🔴 | Owner creds chỉ trong `.env` (không DB/UI); mọi per-bot key **mã hoá Fernet**; least-privilege; log không in token. |
| Index chậm/lỗi (file lớn, thiếu embedding key) | 🟠 | Trạng thái + retry; giới hạn dung lượng/định dạng; kiểm tra embedding provider ở Đợt 0. |
| Tài nguyên mồ côi khi provisioning gãy | 🟠 | Provision **idempotent** + rollback; job dọn rác định kỳ. |
| Bùng chi phí (N app × KB × embedding) | 🟡 | Quota số bot/tài liệu/shop; `deprovision` khi xoá; theo dõi qua `usage_logs`. |
| 2FA/refresh-token Console hết hạn | 🟡 | Tài khoản service không 2FA; tự refresh; alert khi login fail. |

---

## 9. Việc cần bạn xác nhận trước khi code (Đợt 0)

1. **Endpoint Console API thực tế** trên Dify 1.14.2 của bạn (tên đường dẫn import DSL / api-keys / workflow draft
   có thể khác bản tài liệu) — tôi sẽ verify bằng curl trên server của bạn rồi chốt.
2. **DSL template chuẩn**: bạn muốn dùng `Final test.yml` làm mẫu hay tôi dựng 1–2 template gọn (CSKH bán hàng,
   Tư vấn dịch vụ) đã tham số hoá biến + bỏ dataset cứng?
3. **Q&A**: nạp vào KB (RAG) hay vẫn giữ trong prompt như cũ? (Khuyến nghị: nạp KB để nhất quán.)
4. **Bot cũ (shared app)**: migrate sang app riêng, hay giữ song song bằng cờ `bot.mode`?

---

### Phụ lục B — Flow ví dụ: tạo 1 chatbot cho 1 khách (Shop Mỹ Phẩm Hương Lan)

**Khách:** chị Lan (non-IT), bán mỹ phẩm, có Fanpage + file `Bảng giá.pdf`, `Chính sách đổi trả.docx`.

**PHẦN A — Admin/IT làm ĐÚNG 1 LẦN (dùng cho mọi khách):**
1. Cấu hình Model Provider (LLM + Embedding key) trong Dify. 2. Tạo tài khoản owner service + tắt 2FA.
3. Tạo Knowledge Base API key. 4. Điền tất cả vào `.env`. 5. Dựng 1 FB App dùng chung + App Review.
6. Thiết kế & đăng ký DSL template "CSKH bán hàng". → Sau đó **không phải làm tay cho từng khách**.

**PHẦN B — Chị Lan tự tạo bot** (🟢 client bấm · ⚙️ hệ thống tự làm · 🔴 admin chỉ khi cần):
- **B1 Đăng ký & mở wizard:** 🟢 đăng ký → "Tạo bot mới" → nhập tên/ngành/giọng + chọn loại "CSKH bán hàng" → Tạo.
- **B2 Khởi tạo (clone app + KB):** 🟢 thấy *"⏳ Đang khởi tạo… 30–60s"*. ⚙️ login console → tạo KB riêng → clone app từ template → repoint dataset → publish → cấp Service key (mã hoá) → ping verify → *"Sẵn sàng ✓"*. 🔴 không (trừ khi lỗi → Phần C).
- **B3 Dạy bot (KB):** 🟢 kéo-thả 2 file + dán text + thêm Q&A. ⚙️ đẩy vào KB → *"⏳ Đang học (2/4) → ✅ Đã học"*.
- **B4 Thông tin shop:** 🟢 giờ/đc/sđt/web.
- **B5 Chat thử (RAG):** 🟢 *"Son A giá bao nhiêu?"* → bot trả lời lấy từ Bảng giá.pdf. Chưa ưng → quay lại B3.
- **B6 Nối Fanpage:** 🟢 "Nối Fanpage qua Facebook" → OAuth → chọn page → bot **Đang chạy**. ⚙️ lưu token mã hoá + subscribe webhook. 🔴 không.
- **Vận hành:** 🟢 khách nhắn Fanpage → ⚙️ webhook → app riêng của Hương Lan trả lời bằng RAG → ghi `usage_logs`.

**PHẦN C — Admin (người) chỉ nhúng tay khi:** B2 lỗi (Console API gãy/hết quota → alert→thử lại) ·
file index lỗi (hỗ trợ đổi file) · cần template loại bot mới (thiết kế DSL) · nâng cấp Dify (chạy contract test) ·
vấn đề Facebook (App chung).

> **1 dòng:** Admin = dựng sân chơi 1 lần (A) + cứu hộ sự cố (C). Client = nhập info → tải tài liệu → nối Fanpage (B).
> Mọi việc nặng (clone app, tạo KB, cấp key, index) **hệ thống tự động làm**, không phải admin làm tay cho từng khách.

---

### Phụ lục A — Bản đồ file dự kiến đụng tới
- `app/core/models.py` (+cột bots, +`knowledge_documents`, +`bot_templates`)
- `app/core/dify_console.py` *(mới)*, `app/core/dify_dataset.py` *(mới)*, `app/core/dify_client.py` (per-bot key)
- `app/admin/services/provisioner.py` *(mới)*, `prompt_builder.py` (điền biến template)
- `app/admin/routes/bots.py`, `app/admin/routes/knowledge.py` *(mới)*
- `app/shared_schemas.py` (schemas KB + provision status)
- `app/admin/static/{app.js,index.html,styles.css}` (wizard mới)
- `migrations/versions/0003_studio_kb.py` *(mới)*; `app/studios/templates/*.yml` *(mới)*; `.env.example`, `config.py`
