# KẾ HOẠCH — Trang quản lý Kho tri thức (KB) cho khách

> Cho khách (chủ shop, non‑IT) **tự quản lý toàn bộ KB của bot ngay trong app**, không
> phải đụng UI Dify: xem danh sách tài liệu, thêm/sửa/xoá, **xem & sửa nội dung**,
> **bật/tắt tạm** tài liệu, thử hỏi bot. Bổ sung cho [[project-kb-intake]] (wizard
> phỏng vấn sinh KB) và [[project-studio-kb-upgrade]] (KB‑per‑tenant qua Dataset API).

**Phạm vi đã chốt (2026‑06‑15):**
- ✅ Có: **xem & sửa nội dung tài liệu** trong app (đồng bộ Dify), **bật/tắt tạm** tài liệu.
- ➕ Nền (đã có sẵn, gom vào trang mới): thêm (tệp/dán text/Q&A) · xoá · thử hỏi (hit‑test) · tự refresh trạng thái index.
- ❌ KHÔNG làm đợt này: đổi tên tài liệu, quản lý từng đoạn (segment).
- 📍 Vị trí: **trang riêng `/bots/:id/knowledge`**, vào từ trang chi tiết bot.

**Trạng thái:** ĐÃ CODE XONG P1–P3 (2026‑06‑15). Backend verify import + OpenAPI (10 route knowledge);
FE typecheck chạy lúc Docker build. Dùng component đứng riêng `KnowledgeManager.tsx` (KHÔNG refactor
`BotWizard` để tránh rủi ro luồng tạo bot — sẽ gom chung sau).

---

## 1. Hiện trạng

**Đã có (backend `app/admin/routes/knowledge.py` + `app/core/dify_dataset.py`):**
- `GET /bots/{id}/knowledge` (list + auto refresh trạng thái index)
- `POST .../knowledge/text | /qa | /file` (thêm tài liệu)
- `DELETE .../knowledge/{doc}` (xoá)
- `POST .../knowledge/hit-test` (thử hỏi)
- Bảng `knowledge_documents` (title, source_type, char_count, status, dify_document_id, batch…)

**Đã có (frontend):** UI thêm/xoá/thử hỏi KB **chỉ nằm trong wizard tạo bot** (`BotWizard/index.tsx`, bước "Kho tri thức": Tabs Tải tệp / Dán text / Q&A + hit‑test). Trang chi tiết bot (`BotDetail.tsx`) chỉ **hiển thị đọc**.

**Thiếu (đợt này bổ sung):**
1. **Trang quản lý KB độc lập** dùng sau khi tạo bot (không chỉ lúc tạo).
2. **Xem nội dung** tài liệu (hiện chỉ lưu title/char_count, không có nội dung).
3. **Sửa nội dung** tài liệu (đồng bộ ngược lên Dify).
4. **Bật/tắt** tài liệu (ẩn/hiện khỏi việc trả lời mà không xoá).

---

## 2. Thay đổi Dify client — `app/core/dify_dataset.py`

Thêm 4 method (Dataset API public, ổn định — ⚠️ **verify hình dạng response trên Dify 1.14.2** khi deploy như các method cũ):

| Method | Endpoint Dify | Dùng cho |
|---|---|---|
| `update_document_by_text(dataset_id, doc_id, name, text)` | `POST /datasets/{ds}/documents/{doc}/update-by-text` | Sửa nội dung tài liệu text/qa/generated |
| `update_document_by_file(dataset_id, doc_id, filename, content, ctype)` | `POST /datasets/{ds}/documents/{doc}/update-by-file` | Thay tệp cho tài liệu nguồn file |
| `get_document_segments(dataset_id, doc_id)` | `GET /datasets/{ds}/documents/{doc}/segments` | Xem nội dung tài liệu nguồn **file** (ghép các đoạn) |
| `set_documents_status(dataset_id, action, doc_ids)` | `PATCH /datasets/{ds}/documents/status/{action}` (`enable`/`disable`), body `{"document_ids":[...]}` | Bật/tắt tài liệu |

Pattern y hệt method cũ (`_request`, `process_rule={"mode":"automatic"}`, raise `DifyDatasetError`).

---

## 3. Thay đổi dữ liệu — `app/core/models.py` + migration `0010`

`KnowledgeDocument` thêm 2 cột:

```python
# Nội dung gốc (chỉ với text/qa/generated) -> xem & sửa trong app, không cần gọi Dify.
content: Mapped[str | None] = mapped_column(Text)
# Tắt = ẩn khỏi việc trả lời (disable trên Dify) nhưng vẫn giữ tài liệu.
enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
```

- **`content`**: lưu đúng văn bản đã nạp (text/qa/generated) để xem/sửa **chuẩn xác, offline**. Tài liệu nguồn **file** → `content=NULL`, xem qua Dify segments (chỉ đọc), sửa = thay tệp.
- **`enabled`**: trạng thái bật/tắt.
- Cập nhật chỗ ghi doc để lưu `content`: `knowledge.py::_record_doc` (text/qa) + `intake.py::_record_generated_doc` (generated) nhận thêm `content`.

**Migration `migrations/versions/0010_kb_doc_content_enabled.py`** (`down_revision="0009"`, idempotent — kiểm tra cột tồn tại trước khi `add_column`, theo lệ `0006b/0008/0009`):
```python
op.add_column("knowledge_documents", sa.Column("content", sa.Text(), nullable=True))
op.add_column("knowledge_documents", sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")))
```

---

## 4. API mới/sửa — `app/admin/routes/knowledge.py`

| Method & path | Việc |
|---|---|
| `GET /bots/{id}/knowledge/{doc}/content` | Xem nội dung: text/qa/generated → trả `content` lưu sẵn; file → ghép `get_document_segments` (đọc). Trả `{source_type, editable, content}` |
| `PUT /bots/{id}/knowledge/{doc}/text` | Sửa nội dung text/qa/generated: cập nhật `content` + Dify `update_document_by_text` + `char_count` + `status="indexing"`. **File → 400** (dùng thay tệp) |
| `POST /bots/{id}/knowledge/{doc}/file` | Thay tệp (nguồn file): `update_document_by_file` + reset trạng thái |
| `PATCH /bots/{id}/knowledge/{doc}/status` | Bật/tắt: body `{enabled: bool}` → Dify `set_documents_status` + cập nhật cột `enabled` |

**Quy tắc đặc biệt (đồng bộ với KB Intake):** khi khách **sửa nội dung 1 tài liệu AI sinh** (`source_type="generated"`) → đổi `source_type` thành **`"text"`**. Lý do: lần "Tạo lại tri thức" ở wizard phỏng vấn sẽ **xoá các doc `generated`** (§9 KB Intake) — đổi sang `text` để **không xoá mất chỉnh sửa tay của khách**. (Đây là cách tôn trọng §9 risk #2: chỉ thay doc AI *chưa bị động tới*.)

**Schemas (`app/shared_schemas.py`):** `KnowledgeDocOut` thêm `enabled: bool`, `editable: bool` (true nếu source_type ≠ file); `KnowledgeContentOut(source_type, editable, content)`; `KnowledgeUpdateTextIn(title?, text)`; `KnowledgeStatusIn(enabled)`.

---

## 5. Frontend — trang `/bots/:id/knowledge`

**Trang mới** `admin-web/src/pages/KnowledgeManager.tsx` (đăng ký route trong `App.tsx`; nút **"Quản lý kho tri thức"** ở `BotDetail.tsx` → điều hướng tới trang).

Gồm:
- **Bảng tài liệu**: tên · nguồn (Tệp/Dán/Q&A/✨AI sinh) · trạng thái index (Đang học/Đã học/Lỗi) · **công tắc Bật/tắt** · số ký tự · ngày tạo. **Tự refresh** khi còn doc đang index (poll). Lọc theo nguồn/trạng thái.
- **Thao tác mỗi dòng**: **Xem** (drawer hiện nội dung), **Sửa** (text/qa/generated → textarea sửa + lưu; file → "Thay tệp"), **Xoá**.
- **Thêm tài liệu**: Tabs *Tải tệp / Dán text / Q&A* (tách logic sẵn trong wizard thành component dùng chung `KnowledgeAdder`).
- **Thử hỏi bot** (hit‑test) — ô hỏi + kết quả đoạn liên quan.
- **Tổng quan nhỏ**: tổng tài liệu, đã học/đang học/lỗi; cảnh báo doc lỗi + nút thử nạp lại.

**Tách dùng chung:** rút phần thêm/list/hit‑test trong `BotWizard/index.tsx` ra component tái dùng (`components/knowledge/*`) để wizard + trang quản lý dùng chung, tránh trùng code.

**Types (`api/types.ts`):** `KnowledgeDoc` thêm `enabled`, `editable`; thêm `KnowledgeContent`.

---

## 6. Luồng chính

```
Trang /bots/:id/knowledge
 ├─ GET /knowledge                 -> bảng tài liệu (poll khi đang index)
 ├─ Thêm: POST /knowledge/text|qa|file
 ├─ Xem:  GET /knowledge/{doc}/content   (file -> segments Dify)
 ├─ Sửa:  PUT /knowledge/{doc}/text  -> update-by-text  (generated -> đổi source_type=text)
 │        POST /knowledge/{doc}/file -> update-by-file
 ├─ Bật/tắt: PATCH /knowledge/{doc}/status -> enable/disable Dify
 ├─ Xoá:  DELETE /knowledge/{doc}
 └─ Thử hỏi: POST /knowledge/hit-test
```

---

## 7. Lộ trình

### P1 — Trang quản lý + nền có sẵn
- [ ] Tách component KB dùng chung; tạo trang `/bots/:id/knowledge` (list + thêm + xoá + hit‑test + poll trạng thái) + link từ BotDetail.

### P2 — Xem & sửa nội dung
- [ ] Migration `0010` (cột `content`, `enabled`); lưu `content` khi thêm text/qa + khi sinh generated.
- [ ] Dify client: `update_document_by_text`, `update_document_by_file`, `get_document_segments`.
- [ ] API: `GET .../content`, `PUT .../text`, `POST .../file`; quy tắc generated→text khi sửa.
- [ ] FE: drawer Xem/Sửa nội dung; "Thay tệp" cho doc file.

### P3 — Bật/tắt
- [ ] Dify client `set_documents_status`; API `PATCH .../status`; FE công tắc mỗi dòng.

---

## 8. Rủi ro & lưu ý

- **Verify endpoint Dify 1.14.2** (update‑by‑text/-file, segments, status): hình dạng response/đường dẫn có thể lệch — chỉnh trong `dify_dataset.py` khi deploy (giống các method cũ đã verify).
- **Sửa generated → đổi `source_type=text`** để lần sinh lại KB của wizard phỏng vấn không xoá mất chỉnh sửa (tôn trọng §9 KB Intake).
- **File doc**: chỉ xem (qua segments) + thay tệp; không sửa text trực tiếp (Dify chia đoạn, không có "văn bản gốc").
- **Sau khi sửa/thay**: trạng thái về `indexing` cho tới khi Dify index xong (poll như khi thêm).
- **Bật/tắt** chỉ ảnh hưởng việc RAG truy xuất; tài liệu vẫn còn trong KB.

---

## Phụ lục — File thay đổi

**Backend (sửa):** `app/core/dify_dataset.py` (+4 method) · `app/core/models.py` (+content, +enabled) · `app/admin/routes/knowledge.py` (+4 endpoint, +lưu content, +quy tắc generated→text) · `app/admin/routes/intake.py` (`_record_generated_doc` lưu content) · `app/shared_schemas.py` (+enabled/editable/KnowledgeContentOut/KnowledgeUpdateTextIn/KnowledgeStatusIn).
**Backend (mới):** `migrations/versions/0010_kb_doc_content_enabled.py`.
**Frontend (mới):** `admin-web/src/pages/KnowledgeManager.tsx` · `admin-web/src/components/knowledge/*` (component dùng chung).
**Frontend (sửa):** `admin-web/src/App.tsx` (+route) · `pages/BotDetail.tsx` (+nút) · `pages/BotWizard/index.tsx` (dùng component chung) · `api/types.ts`.
