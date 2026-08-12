# KẾ HOẠCH — KB Intake (Phỏng vấn tạo tri thức cho bot)

> Tính năng: **wizard phỏng vấn trong app** giúp khách non‑IT (chủ spa, thẩm mỹ,
> nha khoa, gym, bán lẻ…) trả lời một bộ câu hỏi có dẫn dắt → hệ thống dùng **AI
> sinh Knowledge Base (KB) sạch** rồi nạp vào KB riêng của bot.
> Thay cho ý tưởng Google Form (xem mục §10 — vì sao bỏ Form).

**Phương án đã chốt:** Native trong `admin-web` · Khách tự điền (self‑serve) ·
**Có** lớp AI sinh Q&A (Gemini qua Dify) · **Đa ngành** SME (schema theo ngành).

**Trạng thái:** ĐÃ TRIỂN KHAI P1–P3 + generate chạy nền (P4). Lộ trình ở §8.
File DSL app "KB Generator" để import sẵn ở **`app/studios/kb_generator.yml`**.

---

## 1. Mục tiêu & nguyên tắc

1. **Khách non‑IT tự làm được:** hỏi đúng câu, có gợi ý/điền sẵn theo ngành, không
   bắt khách hiểu "KB", "RAG", "document".
2. **5 phút có bot chạy được** → bổ sung dần (progressive profiling). Không bắt
   điền hết 50 câu mới dùng được.
3. **KB sống, sửa được:** câu trả lời lưu trong DB của ta (không phải Google Sheet),
   sửa lại → **sinh lại KB** bất cứ lúc nào.
4. **Tận dụng hạ tầng có sẵn:** KB‑per‑tenant (Dify), `create_document_by_text`,
   bảng `knowledge_documents`, hit‑test, test‑chat — KHÔNG làm lại.
5. **Thêm ngành = thêm 1 file JSON**, không sửa code/migration.

**4 mảnh phải build mới:**
`kb_intake` (bảng) · schema câu hỏi theo ngành (JSON) · wizard React · AI KB Generator.

---

## 2. Luồng tổng thể

```
Khách chọn ngành ──▶ Wizard phỏng vấn (nhiều bước, lưu nháp)
        │                       │  autosave answers (JSONB)
        ▼                       ▼
  GET .../intake/schema    PUT .../intake (draft)
        │                       │
        └──────────┬────────────┘
                   ▼
        Bấm "Tạo tri thức cho bot"
                   ▼
        POST .../intake/generate
                   ▼
   AI KB Generator (Dify app riêng "KB Generator")
   answers thô ─▶ nhiều document Q&A sạch (JSON)
                   ▼
   với mỗi doc: dataset_client.create_document_by_text()  ← CÓ SẴN
                   ▼
   ghi knowledge_documents (source_type="generated")      ← CÓ SẴN
                   ▼
   Khách "Thử hỏi bot" (hit-test / test-chat)             ← CÓ SẴN
```

Trạng thái `kb_intake.status`: `draft` → `completed` (đã điền đủ phần bắt buộc) →
`generated` (đã sinh KB). Cho phép quay lại `draft` để sửa rồi `generate` lại.

---

## 3. Mô hình dữ liệu

### 3.1 Bảng mới `kb_intake` (1 bot = 1 bản intake)

Thêm vào `app/core/models.py` (cùng `Base`, style 2.0, JSONB từ
`sqlalchemy.dialects.postgresql`):

```python
class KbIntake(Base):
    """Bộ câu trả lời khảo sát của 1 bot — nguồn để AI sinh KB. KB sống, sửa được."""

    __tablename__ = "kb_intake"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    bot_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("bots.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    industry_key: Mapped[str] = mapped_column(String(50), nullable=False)  # khớp tên file schema
    schema_version: Mapped[int] = mapped_column(default=1, nullable=False)  # phòng khi đổi schema
    # answers = { "<question_id>": <value> }; value có thể là str/number/list (repeater)
    answers: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    # draft | completed | generating | generated | error
    status: Mapped[str] = mapped_column(String(20), default="draft", nullable=False)
    generate_error: Mapped[str | None] = mapped_column(Text)
    generated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    bot: Mapped["Bot"] = relationship()
```

> `unique=True` trên `bot_id` ⇒ mỗi bot tối đa 1 intake (upsert khi lưu nháp).
> `answers` để JSONB (không tách cột) vì câu hỏi thay đổi theo ngành.

### 3.2 Đánh dấu document do AI sinh

Dùng lại bảng `knowledge_documents`. Quy ước **`source_type = "generated"`** cho
mọi doc AI tạo (cột `source_type` là `String(20)`, không cần migration). Nhờ vậy
khi *sinh lại* chỉ cần xoá các doc `source_type="generated"` của bot rồi tạo mới —
**không đụng** tài liệu khách tự thêm tay (`text`/`qa`/`file`).

### 3.3 Migration `0009_kb_intake.py`

- `revision = "0009"`, `down_revision = "0008"` (head hiện tại).
- `upgrade()`: `op.create_table("kb_intake", ...)` + index `bot_id`.
- **Idempotent** theo lệ repo (kiểm tra tồn tại trước khi tạo — xem `0006b`/`0008`).
- `downgrade()`: `op.drop_table("kb_intake")`.

---

## 4. Schema câu hỏi theo ngành (config JSON)

Đặt tại **`app/studios/intake_schemas/<industry_key>.json`** (cạnh `templates.py`).
Loader: `app/studios/intake_schemas/__init__.py` → `load_schema(key)` đọc + cache,
`list_industries()` trả danh sách `{key, label}` cho dropdown.

### 4.1 Cấu trúc

```jsonc
{
  "industry_key": "spa",
  "label": "Spa / Thẩm mỹ viện",
  "version": 1,
  "sections": [
    {
      "id": "shop",
      "title": "Thông tin cơ sở",
      "required": true,            // section bắt buộc để status=completed
      "questions": [
        { "id": "shop_name", "label": "Tên spa/cơ sở", "type": "text",
          "required": true, "placeholder": "VD: Lotus Spa" },
        { "id": "address", "label": "Địa chỉ", "type": "text", "required": true },
        { "id": "hours", "label": "Giờ mở cửa", "type": "text",
          "required": true, "default": "9:00–20:00 hàng ngày" },
        { "id": "hotline", "label": "Hotline đặt lịch", "type": "tel", "required": true }
      ]
    },
    {
      "id": "services",
      "title": "Dịch vụ & bảng giá",
      "required": true,
      "questions": [
        { "id": "services", "label": "Danh sách dịch vụ", "type": "repeater",
          "required": true,
          "fields": [
            { "id": "name", "label": "Tên dịch vụ", "type": "text" },
            { "id": "price", "label": "Giá", "type": "text" },
            { "id": "duration", "label": "Thời lượng", "type": "text" },
            { "id": "note", "label": "Ghi chú", "type": "textarea" }
          ]
        }
      ]
    },
    {
      "id": "policy",
      "title": "Chính sách",
      "required": false,
      "questions": [
        { "id": "booking", "label": "Cách đặt lịch", "type": "textarea",
          "default": "Khách gọi hotline hoặc nhắn tin Fanpage để đặt lịch trước." },
        { "id": "cancel", "label": "Chính sách hủy/đổi lịch", "type": "textarea" },
        { "id": "payment", "label": "Hình thức thanh toán", "type": "multiselect",
          "options": ["Tiền mặt", "Chuyển khoản", "Thẻ", "Ví điện tử"] }
      ]
    },
    {
      "id": "faq",
      "title": "Câu hỏi khách hay hỏi",
      "required": false,
      "questions": [
        { "id": "faq", "label": "Câu hỏi & câu trả lời", "type": "repeater",
          "fields": [
            { "id": "q", "label": "Khách hỏi", "type": "text" },
            { "id": "a", "label": "Trả lời", "type": "textarea" }
          ]
        }
      ]
    },
    {
      "id": "voice",
      "title": "Giọng nói trợ lý",
      "required": false,
      "questions": [
        { "id": "tone", "label": "Phong cách trả lời", "type": "select",
          "options": ["Thân thiện", "Chuyên nghiệp", "Nhẹ nhàng", "Trẻ trung"],
          "default": "Thân thiện" },
        { "id": "persona", "label": "Tên/xưng hô của trợ lý", "type": "text",
          "placeholder": "VD: em Lotus, shop xưng 'em' gọi khách 'mình'" }
      ]
    }
  ]
}
```

**Kiểu câu hỏi hỗ trợ:** `text`, `textarea`, `number`, `tel`, `select` (1 chọn),
`multiselect`, `repeater` (danh sách object — dùng cho bảng giá/dịch vụ/FAQ).

**Phân biệt bắt buộc/tùy chọn:** chỉ section `required:true` + question `required:true`
mới chặn `completed`. Các phần còn lại để khách bổ sung dần (progressive profiling).

### 4.2 Bộ ngành ban đầu (P3)

`spa.json`, `nha_khoa.json`, `gym.json`, `ban_le.json`, `default.json` (ngành khác →
bộ câu hỏi chung). ~12–15 câu **bắt buộc**/ngành; phần sâu để tùy chọn.

---

## 5. API (router mới `intake.py`)

File `app/admin/routes/intake.py`, prefix `/bots/{bot_id}/intake`, đăng ký trong
`app/admin/main.py` (`app.include_router(intake_router)`). Dùng lại
`get_current_customer`, `get_db`, và helper `_get_owned_bot` (copy/dùng chung với
`knowledge.py`). Schema Pydantic thêm vào `app/shared_schemas.py`.

| Method & path | Việc |
|---|---|
| `GET /bots/{id}/intake/industries` | Danh sách ngành `{key,label}` cho dropdown |
| `GET /bots/{id}/intake/schema?industry=spa` | Trả schema JSON của ngành (để render form) |
| `GET /bots/{id}/intake` | Lấy intake hiện tại (answers + status) — để resume |
| `PUT /bots/{id}/intake` | Upsert nháp: `{industry_key, answers}` → `status=draft/completed` (tự tính theo phần bắt buộc) |
| `POST /bots/{id}/intake/generate` | Sinh KB từ answers (xem §6). Trả danh sách doc tạo + status |
| `GET /bots/{id}/intake/generate-status` | Poll khi generate chạy nền (nếu cần) |

**Validate khi PUT:** đối chiếu `answers` với schema (id hợp lệ, required đủ chưa).
`completed` = mọi section `required` đã đủ; ngược lại `draft`.

**Schemas mới (`shared_schemas.py`):** `IntakeIn` (industry_key, answers: dict),
`IntakeOut` (industry_key, answers, status, generated_at, missing_required: list),
`IndustryOut` (key, label), `GenerateOut` (status, documents: list[KnowledgeDocOut]).

---

## 6. AI KB Generator (mấu chốt)

### 6.1 Cách gọi LLM — dùng Dify app riêng (khuyến nghị)

Dify để **key model ở cấp workspace** (không per‑app) → để **không cần thêm Gemini
API key ngoài**, tạo **1 app Dify "KB Generator"** (Chatflow đơn giản: Start → LLM →
Answer, model Gemini Flash) và gọi qua **Service API có sẵn** bằng `DifyClient.chat`:

```python
# app/core/kb_generator.py  (mới)
from app.core.dify_client import dify_client
from app.core.config import settings

async def generate_documents(industry_label: str, answers_md: str) -> list[dict]:
    prompt = build_kbgen_prompt(industry_label, answers_md)        # §6.3
    res = await dify_client.chat(
        user_message=prompt, user_id=f"kbgen",
        api_key=settings.dify_kbgen_api_key,                        # key app KB Generator
    )
    return parse_documents(res.answer)                             # §6.4 → [{title, content}]
```

- `.env` thêm `DIFY_KBGEN_API_KEY` (Service key của app "KB Generator").
  **Nếu trống → fallback P1** (ghép template, §6.2) ⇒ deploy được trước khi dựng app Dify.
- **App "KB Generator" có sẵn file DSL** `app/studios/kb_generator.yml` (Start→LLM→Answer,
  Gemini Flash, không KB; LLM nhận nguyên prompt qua `{{#sys.query#}}` + 1 lớp system
  cấm-bịa dự phòng). Import vào Dify → lấy Service key → `.env`. Sinh bằng
  `templates.build_kbgen_dsl(...)`.
- Token sinh KB tính vào usage như chat thường (chấp nhận — chỉ chạy khi bấm Generate).
- *Phương án thay thế:* gọi thẳng Gemini API nếu có key riêng (đổi `kb_generator.py`).

### 6.2 Fallback không‑AI (P1) — ghép template

Trước khi có app KB Generator: gộp answers theo section thành các document Markdown
cố định (1 doc/section: "Giới thiệu", "Bảng giá", "Chính sách", "FAQ"). Dùng để
thông luồng end‑to‑end và làm baseline so sánh chất lượng với bản AI.

### 6.3 Prompt sinh KB (mẫu)

> Bạn là biên tập viên tài liệu chăm sóc khách hàng. Dưới đây là thông tin thô do
> chủ một cơ sở **{industry_label}** cung cấp. Hãy biên tập thành bộ tài liệu để
> chatbot trả lời khách, theo yêu cầu:
> 1. Tách thành các tài liệu: **Giới thiệu cơ sở**, **Dịch vụ & bảng giá**,
>    **Chính sách**, **Câu hỏi thường gặp (FAQ)**.
> 2. FAQ: viết dạng cặp `Hỏi:/Đáp:`. **Tự sinh thêm** các câu khách hay hỏi từ
>    thông tin đã có (giá, thời gian, đặt lịch, địa chỉ, ưu đãi…), ít nhất 8 cặp.
> 3. Văn phong: **{tone}**, ngắn gọn, đúng thông tin được cung cấp. **Tuyệt đối
>    không bịa** số liệu/giá không có trong dữ liệu; nếu thiếu, ghi "Vui lòng liên
>    hệ hotline".
> 4. Trả về **JSON** đúng định dạng, không kèm lời dẫn:
>    `[{"title":"...","content":"... (markdown)"}]`
>
> --- DỮ LIỆU THÔ ---
> {answers_md}

`answers_md` = render answers theo section thành Markdown dễ đọc (repeater → bảng/list).

### 6.4 Parse & nạp KB

- `parse_documents()`: tách JSON từ `res.answer` (bóc ```json fences nếu có; thử
  `json.loads`, fallback regex). Mỗi item → `{title, content}`.
- Endpoint `generate`:
  1. Load `kb_intake` (owned check). Nếu `answers` trống phần bắt buộc → 400.
  2. `status="generating"`.
  3. Gọi `generate_documents()`.
  4. **Xoá doc cũ** `source_type="generated"` của bot (Dify `delete_document` +
     xoá bản ghi DB) để sinh lại không trùng.
  5. Với mỗi doc: `dataset_client.create_document_by_text(dataset_id, title, content)`
     → `_record_doc(..., source_type="generated", title=...)`.
  6. `status="generated"`, `generated_at=now`. Lỗi → `status="error"` + `generate_error`.
- **Chạy nền** (BackgroundTasks, như `provision_app_bg`) nếu sinh > vài giây; FE poll
  `generate-status`. Bản đầu có thể chạy đồng bộ cho đơn giản (đặt timeout đủ lớn).

---

## 7. Frontend (`admin-web`, React + AntD)

- **Component mới** `src/components/IntakeWizard.tsx`: render form từ schema JSON
  (map type → control AntD: `Input`/`Input.TextArea`/`InputNumber`/`Select`/
  `Select mode=multiple`/`Form.List` cho `repeater`). Stepper theo `sections`,
  thanh tiến độ, nút **Lưu nháp** + **autosave** (debounce → `PUT .../intake`).
- **Vị trí:** thêm tab/bước trong `src/pages/BotDetail.tsx` — đặt **trước** tab
  "Dạy bot bằng tài liệu" hiện có (intake = cách *chính*; nạp tay = nâng cao).
- **Resume:** mở lại bot → `GET .../intake` đổ lại answers + nhảy đúng bước dở.
- **Sau khi điền đủ phần bắt buộc:** nút **"Tạo tri thức cho bot"** → `generate` →
  hiện danh sách document vừa tạo + ô **"Thử hỏi bot"** (dùng hit‑test/test‑chat sẵn).
- **API client:** thêm hàm vào `src/api/client.ts`, kiểu vào `src/api/types.ts`.
- **Progressive profiling:** nếu chỉ điền phần bắt buộc → vẫn `generate` được; hiện
  nhắc "Bổ sung Chính sách / FAQ để bot trả lời tốt hơn" (badge phần còn trống).

---

## 8. Lộ trình (giảm rủi ro: plumbing trước, AI sau)

### P1 — Plumbing (chưa AI)
- [ ] Model `KbIntake` + migration `0009_kb_intake.py` (idempotent).
- [ ] Loader schema JSON + **1 ngành `spa.json`**.
- [ ] Router `intake.py`: `industries` / `schema` / `GET` / `PUT` + schemas Pydantic.
- [ ] `generate` bản **ghép template** (§6.2) → nạp KB qua `create_document_by_text`.
- [ ] Wizard React tối thiểu (render schema, lưu nháp, generate, thử hỏi).
- ✔️ *Xong P1 = khách điền form spa → ra KB → hỏi thử được.*

### P2 — Lớp AI
- [ ] Dựng app Dify **"KB Generator"** (Gemini Flash) + Service key → `.env DIFY_KBGEN_API_KEY`.
- [ ] `app/core/kb_generator.py` (gọi Dify) + prompt §6.3 + `parse_documents`.
- [ ] `generate` chuyển sang AI (giữ fallback khi key trống).
- [ ] So sánh chất lượng KB AI vs template trên 2–3 bot mẫu.

### P3 — Đa ngành
- [ ] Thêm `nha_khoa/gym/ban_le/default.json`.
- [ ] Dropdown chọn ngành ở bước đầu wizard; câu hỏi có nhánh (nếu cần).

### P4 — Polish
- [ ] Generate chạy nền + poll `generate-status` + trạng thái index.
- [ ] Progressive profiling: "5 phút có bot" rồi nhắc bổ sung; badge phần trống.
- [ ] Sinh lại KB (re‑generate) gọn gàng; lịch sử lần sinh.
- [ ] (Tùy) chế độ **sale điền hộ** (done‑for‑you) — cùng wizall, khác người điền.

---

## 9. Rủi ro & lưu ý

- **AI bịa thông tin (giá, ưu đãi):** prompt cấm bịa + chỉ dùng dữ liệu đã cho;
  thiếu thì "liên hệ hotline". Nên cho khách **xem trước** doc sinh ra trước khi
  coi là chính thức.
- **Sinh lại trùng KB:** luôn xoá doc `source_type="generated"` trước khi tạo mới;
  **không** đụng doc khách tự thêm tay.
- **App KB Generator chưa dựng:** fallback template (§6.2) để không chặn deploy.
- **Parse JSON từ LLM lỏng lẻo:** bóc ```json fences + thử/except; nếu fail → coi
  toàn bộ output là 1 document "Tổng hợp" (không vỡ luồng).
- **Bot phải có KB trước khi nạp:** `_ensure_kb()` đã tự tạo KB nếu chưa có
  (xem `knowledge.py`); generate gọi qua đường này.
- **Token sinh KB:** chỉ chạy khi bấm Generate; chấp nhận tính vào usage.

---

## 10. Vì sao bỏ Google Form (đối chiếu)

| Tiêu chí | Google Form | Wizard phỏng vấn trong app |
|---|---|---|
| Giữ khách trong sản phẩm | ❌ rời app, gãy phễu | ✅ liền mạch |
| Nhận diện thương hiệu | ❌ Form generic | ✅ trong giao diện của ta |
| Map đúng khách/bot | ❌ thủ công, dễ sai | ✅ gắn theo `bot_id` |
| Lưu KB sống, sửa lại | ❌ Google Sheet không hợp | ✅ bảng `kb_intake` |
| Sinh KB tự động | ❌ phải kéo/ETL tay | ✅ 1 nút Generate |
| Xem trước & thử ngay | ❌ không | ✅ hit‑test/test‑chat |

> Giữ **nội dung bộ câu hỏi** (giá trị nhất), bỏ **cơ chế Google Form**.

---

## Phụ lục A — File & vị trí thay đổi

**Backend (mới):** `app/studios/intake_schemas/{__init__.py, spa.json, …}` ·
`app/admin/routes/intake.py` · `app/core/kb_generator.py` ·
`migrations/versions/0009_kb_intake.py`.
**Backend (sửa):** `app/core/models.py` (+`KbIntake`) · `app/shared_schemas.py`
(+schemas intake) · `app/admin/main.py` (+include_router) · `app/core/config.py`
(+`dify_kbgen_api_key`) · `.env.example`.
**Frontend (mới):** `admin-web/src/components/IntakeWizard.tsx`.
**Frontend (sửa):** `admin-web/src/pages/BotDetail.tsx` · `src/api/client.ts` ·
`src/api/types.ts`.
