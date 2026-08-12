# KẾ HOẠCH — Admin quản lý bộ câu hỏi khảo sát (Intake) + AI gợi ý

> Cho **admin hệ thống** tự thêm/sửa **bộ câu hỏi phỏng vấn theo ngành** ngay trong UI
> (lưu DB, không cần sửa file/redeploy), kèm nút **AI gợi ý bộ câu hỏi theo ngành** để
> admin duyệt. Nâng cấp [[project-kb-intake]] (hiện câu hỏi là file JSON tĩnh).

**Phạm vi đã chốt (2026‑06‑15):**
- ✅ Quản lý câu hỏi qua **UI admin, lưu DB** (không deploy lại khi sửa).
- ✅ **Tách KHỐI CHUNG (dùng mọi ngành) + KHỐI NGÀNH (đặc thù)**; chung **đặt đầu + cuối**, ngành **ở giữa**.
- ✅ **Khối chung admin sửa được** (1 bản, áp mọi ngành).
- ✅ **AI gợi ý** câu hỏi **đặc thù theo ngành** → admin sửa/duyệt rồi lưu (KHÔNG auto‑apply).
- 👤 **Chỉ admin hệ thống** (`is_admin`) chỉnh. Chủ shop vẫn **chỉ trả lời**.
- 🔁 **Giữ nguyên format `sections→questions`** để wizard khách (`IntakeWizard.tsx`) không phải đổi.

**Trạng thái:** ĐÃ CODE XONG P1–P3 (2026‑06‑15). Backend verify import + OpenAPI (4 route admin/intake-schemas,
5 route intake khách đã chuyển đọc DB) + seed tách chung/ngành (0 trùng id mọi ngành). FE typecheck lúc Docker build.

---

## 1. Hiện trạng → đích

| | Hiện tại | Sau nâng cấp |
|---|---|---|
| Nguồn câu hỏi | 5 file `app/studios/intake_schemas/*.json` | **Bảng DB `intake_schema`** (seed từ 5 file) |
| Cấu trúc | mỗi ngành lặp lại phần cơ bản | **1 khối CHUNG + nhiều khối NGÀNH** (không lặp) |
| Sửa câu hỏi | dev sửa file + `./redeploy.sh` | **admin sửa qua UI**, hiệu lực ngay |
| Tạo ngành mới | thêm file JSON | admin bấm tạo / **AI gợi ý** rồi sửa |
| Khách | trả lời (không đổi) | trả lời (không đổi) |

### 1.1 Mô hình 3 lớp (khách chọn ngành → form ghép lại)

```
Form khách thấy = [CHUNG · đầu]  →  [NGÀNH đã chọn]  →  [CHUNG · cuối]
```
- **KHỐI CHUNG** (1 bản, mọi ngành dùng chung, admin sửa được):
  - *đầu* — "Thông tin cơ sở": tên shop, **năm thành lập**, **số nhân sự**, địa chỉ, giờ mở cửa, hotline, giới thiệu ngắn.
  - *cuối* — "Câu hỏi thường gặp (FAQ)" + "Giọng nói trợ lý".
- **KHỐI NGÀNH** (mỗi ngành 1 bản, admin tự thêm): Dịch vụ/Sản phẩm & bảng giá, Chính sách đặc thù, câu chuyên môn.

5 file ngành hiện có map tự nhiên: phần *Thông tin cơ sở/FAQ/Giọng nói* → gom về **CHUNG**; phần *Dịch vụ‑giá/Chính sách* → giữ ở **NGÀNH**.

Loader đổi từ đọc file → **ghép CHUNG + NGÀNH từ DB**; bảng trống thì **tự seed từ 5 file** (tách sẵn chung/ngành). Wizard khách vẫn gọi `GET /bots/{id}/intake/industries|schema` như cũ (BE trả về **schema đã ghép sẵn** → FE không đổi).

---

## 2. Mô hình dữ liệu — bảng `intake_schema` + migration `0011`

Dùng **một bảng** cho cả khối chung lẫn khối ngành; khối chung là **1 hàng đặc biệt** `industry_key = "_common"` (reserved). Mỗi section của khối chung mang cờ `placement: "lead" | "trail"` (đầu/cuối); section khối ngành luôn ở giữa.

```python
class IntakeSchema(Base):
    __tablename__ = "intake_schema"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    industry_key: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)  # "_common" = khối chung
    label: Mapped[str] = mapped_column(String(255), nullable=False)
    version: Mapped[int] = mapped_column(default=1, nullable=False)
    # sections→questions (GIỮ NGUYÊN format hiện tại). Với "_common": mỗi section thêm
    #   "placement": "lead" | "trail" (mặc định "lead").
    sections: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)  # ẩn/hiện khỏi dropdown khách
    sort_order: Mapped[int] = mapped_column(default=0, nullable=False)
    created_at / updated_at
```

- **Migration `0011_intake_schema.py`** (`down_revision="0010"`, idempotent): tạo bảng. **Không** seed trong migration — seed bằng code để không phụ thuộc đường dẫn lúc migrate.
- **Seed lười (idempotent)** — hàm `ensure_seeded(session)` khi bảng trống:
  - Hàng `"_common"`: section *Thông tin cơ sở* (`placement=lead`, **+ năm thành lập, số nhân sự**) + *FAQ* và *Giọng nói* (`placement=trail`).
  - 5 hàng ngành: **chỉ phần đặc thù** (Dịch vụ/Sản phẩm & giá, Chính sách) — bỏ phần đã đưa lên chung.

---

## 3. Tầng đọc schema — ghép CHUNG + NGÀNH (file → DB)

Thêm `app/admin/services/intake_store.py` (async, dùng DB):
- `get_effective_schema(session, industry_key)` → **ghép**: `common.lead_sections + industry.sections + common.trail_sections`, trả về **đúng format `sections→questions`** cũ (đã bỏ cờ `placement` nội bộ) → FE wizard không đổi. Ngành không tồn tại/inactive → fallback `default` + cờ báo nhẹ.
- `list_industries(session, active_only=True)` → từ DB (bỏ `_common` khỏi dropdown khách).
- `get_common(session)` / `get_industry(session, key)` (cho admin sửa riêng từng khối).
- Đọc DB mỗi lần (rẻ) — **không** `lru_cache` ở luồng khách để admin sửa là thấy ngay.

`app/admin/routes/intake.py`:
- `GET /bots/{id}/intake/industries` → `intake_store.list_industries(active_only=True)`.
- `GET /bots/{id}/intake/schema` → `intake_store.get_effective_schema(...)` (đã ghép chung+ngành).
- PUT/generate giữ nguyên; validate `_missing_required` chạy trên schema đã ghép.

---

## 4. API admin (router mới, **chỉ `is_admin`**)

`app/admin/routes/admin_intake_schemas.py`, prefix `/admin/intake-schemas`, dùng `Depends(require_admin)`. Đăng ký ở `main.py`.

| Method & path | Việc |
|---|---|
| `GET /admin/intake-schemas/common` | Lấy **khối chung** (sections có `placement`) |
| `PUT /admin/intake-schemas/common` | Sửa khối chung (lead/trail) |
| `GET /admin/intake-schemas` | List tất cả ngành (cả inactive; bỏ `_common`) |
| `GET /admin/intake-schemas/{key}` | 1 ngành |
| `POST /admin/intake-schemas` | Tạo ngành (industry_key, label, **sections đặc thù**) |
| `PUT /admin/intake-schemas/{key}` | Sửa (label, sections, is_active, sort_order) |
| `DELETE /admin/intake-schemas/{key}` | Xoá ngành |
| `POST /admin/intake-schemas/generate` | **AI gợi ý sections ĐẶC THÙ** ngành: body `{industry_name, hint?}` → trả `sections` (KHÔNG lưu) |

**Validate khi lưu** (`_validate_sections`): mỗi section có `id/title/questions`; mỗi question có `id`, `type` ∈ {text,textarea,number,tel,select,multiselect,repeater}; `select/multiselect` cần `options`; `repeater` cần `fields`. **+ Kiểm tra `id` câu hỏi DUY NHẤT trong toàn schema đã ghép** (khối ngành **không trùng id** khối chung) → trùng thì 400, nêu rõ id. Khối chung: mỗi section `placement` ∈ {lead, trail}.

**Schemas (`shared_schemas.py`):** `IntakeSchemaOut`, `IntakeSchemaIn`, `IntakeSchemaUpdate`, `CommonSchemaOut/In`, `SchemaGenerateIn(industry_name, hint?)`, `SchemaGenerateOut(sections)`.

---

## 5. AI gợi ý câu hỏi — `app/core/intake_schema_generator.py`

- **Tái dùng app Dify "KB Generator"** (`DIFY_KBGEN_API_KEY`) qua `dify_client.chat` — không cần app mới (nó là chatflow passthrough). Trống key → trả mẫu rỗng + báo "bật AI ở .env".
- **Prompt** (chỉ sinh phần **ĐẶC THÙ** ngành, vì Thông tin cơ sở/FAQ/Giọng nói đã ở khối chung): "Sinh các câu hỏi **đặc thù** cho cơ sở ngành **{industry_name}** để chatbot CSKH. Trả JSON `sections[]` gồm: Sản phẩm/Dịch vụ & bảng giá (repeater), Chính sách đặc thù, câu chuyên môn. **KHÔNG** lặp lại thông tin cơ bản (tên/địa chỉ/giờ), FAQ, hay giọng nói. Mỗi câu có id/label/type/required/options/fields. CHỈ trả JSON."
- **Parse phòng thủ** (bóc ```json + try/except, như `kb_generator.parse_documents`) → `_validate_sections` (gồm kiểm tra **không trùng id** với khối chung) → trả về cho admin **xem & sửa**, **không tự lưu**.

---

## 6. Frontend (admin)

- **Trang mới** `admin-web/src/pages/admin/IntakeSchemas.tsx` (lazy + `AdminRoute`): có **2 tab**:
  - *Khối chung* — soạn phần đầu/cuối (section gắn nhãn "Đầu form"/"Cuối form" qua `placement`).
  - *Theo ngành* — bảng ngành (label · key · số câu · **công tắc Active** · sửa/xoá) + nút **"Tạo ngành"** và **"AI gợi ý"**.
- **Trình soạn schema** (drawer/trang): sửa `label`; danh sách section (thêm/xoá/đổi tên); câu hỏi (label, **chọn type**, required, options cho select/multiselect, fields cho repeater), đổi thứ tự. Lưu → `PUT`.
  - Khi soạn 1 ngành: hiện **khối chung dạng chỉ‑đọc** ở đầu/cuối làm ngữ cảnh + **chặn trùng id** với khối chung.
- **AI gợi ý**: nhập tên ngành → `POST .../generate` → đổ `sections` đặc thù vào trình soạn → admin sửa → Lưu.
- **Xem trước** (P3): nút "Xem trước form" ghép chung+ngành đúng như khách thấy.
- **Menu admin**: thêm link "Câu hỏi khảo sát"; **Route** `/admin/intake-schemas` ở `App.tsx` (bọc `AdminRoute`); **Types** ở `api/types.ts`.

---

## 7. Lộ trình

### P1 — DB hoá + tách chung/ngành + admin CRUD
- [ ] Model `IntakeSchema` + migration `0011` + `ensure_seeded` (tách `_common` lead/trail + 5 ngành đặc thù từ 5 file).
- [ ] `intake_store.get_effective_schema` (ghép chung+ngành) + đổi `intake.py` đọc store; **wizard khách vẫn chạy nguyên**.
- [ ] Router admin CRUD (gồm `common`) + validate (trùng id) + 2 tab trang admin (Khối chung / Theo ngành) + trình soạn câu hỏi.

### P2 — AI gợi ý
- [ ] `intake_schema_generator` + endpoint `generate` + nút "AI gợi ý" trong trình soạn.

### P3 — Polish
- [ ] Đổi thứ tự (kéo‑thả), xem trước wizard, nhân bản ngành, cảnh báo khi sửa ngành đang có khách dùng.

---

## 8. Rủi ro & lưu ý

- **Trùng `id` câu hỏi chung ↔ ngành** (nghiêm trọng — đè câu trả lời): validate **chặn trùng id** trên schema đã ghép khi lưu ngành + khi AI gen; báo rõ id trùng. Khối chung "sở hữu" các id cơ bản; ngành không được dùng lại.
- **Sửa khối chung ảnh hưởng MỌI ngành**: cảnh báo khi lưu ("áp dụng cho tất cả ngành"); khi soạn ngành hiện khối chung chỉ‑đọc để admin biết câu nào đã có.
- **Giữ đúng format `sections→questions`** ở schema ghép (bỏ cờ `placement` nội bộ trước khi trả khách) — wizard khách không đổi; validate chặt khi lưu.
- **Hiệu lực ngay**: đọc DB mỗi lần (rẻ); **không** `lru_cache` ở luồng khách.
- **AI gen chỉ gợi ý** (phần đặc thù), admin **duyệt trước khi lưu**; parse JSON phòng thủ.
- **Xoá/tắt ngành đang có khách điền dở**: `kb_intake.industry_key` trỏ ngành đã xoá → fallback `default` (vẫn còn khối chung) + báo nhẹ, không vỡ.
- **Quyền**: mọi route quản lý câu hỏi bắt buộc `require_admin`.

---

## Phụ lục — File thay đổi

**Backend (mới):** `migrations/versions/0011_intake_schema.py` · `app/admin/services/intake_store.py` · `app/admin/routes/admin_intake_schemas.py` · `app/core/intake_schema_generator.py`.
**Backend (sửa):** `app/core/models.py` (+`IntakeSchema`) · `app/admin/routes/intake.py` (đọc store) · `app/shared_schemas.py` (+schemas) · `app/admin/main.py` (+router) · giữ `app/studios/intake_schemas/*.json` làm seed.
**Frontend (mới):** `admin-web/src/pages/admin/IntakeSchemas.tsx`.
**Frontend (sửa):** `admin-web/src/App.tsx` (+route admin) · nav admin · `api/types.ts`.
