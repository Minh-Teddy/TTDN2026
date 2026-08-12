# Plan triển khai Option A — App Dify riêng mỗi shop + Model theo gói

> Quyết định (2026-06-09): **App-per-tenant** (clone Chatflow qua Console API) — mỗi bot 1 app riêng trỏ
> vào KB riêng của shop. **Model gán THEO GÓI** (khách chọn gói → ra model, từ danh sách bạn duyệt; chi phí
> model là của bạn). **BYOK (khách tự mang key model) GÁC LẠI** (Dify để key model ở cấp workspace → không
> per-app; chỉ khả thi nếu mỗi khách 1 workspace + đổi mô hình tính tiền).

---

## 0. Hiện trạng (đã có / phát hiện)
- **Đã code sẵn Đợt 2** (chưa kích hoạt): `app/core/dify_console.py` (DifyConsoleClient), `app/studios/templates.py`
  (`build_rag_dsl`), `provisioner.provision_app_for_bot/delete_app_for_bot/provision_app_bg`, webhook dùng key riêng.
- **Hiện mọi bot dùng chung app "Final test"** (`DIFY_API_KEY=app-weUy…`) → bỏ qua cấu hình + KB shop → trả lời chung chung.
- **KB riêng từng bot đã tạo** (`kb-<id>` trong Knowledge) nhưng chưa app nào dùng.
- ⚠️ **API tách domain**: web `dify-new.ai-enso.com`, API `dify-api.ai-enso.com`. Console API = `https://dify-api.ai-enso.com/console/api`.
- ⚠️ **mail-login đang TẮT** (`data-support-mail-login=false`) → Console login bằng email/mật khẩu sẽ **không chạy** nếu không bật lại.

---

## 1. Nghiệp vụ mục tiêu (rõ ràng)
```
Khách tạo bot
   │
   ├─(đã có) tạo KB riêng kb-<id> (Dataset API)
   │
   ├─(MỚI bật) clone 1 Chatflow riêng từ template RAG → repoint vào kb-<id>
   │            + set MODEL = model của GÓI khách → publish → cấp Service key riêng
   │
   ▼
Bot chat = RAG từ KB của chính shop, bằng model theo gói. Mỗi shop độc lập.
```
- Bot mới: `mode=dedicated`, provision app nền → `ready`.
- Chưa provision xong / lỗi → tạm fallback app chung (vẫn trả lời, dù chung chung) → **không chết dịch vụ**.

---

## 2. Phần A — Kích hoạt Console API (blocker chính)

### A1. Bật email/password login trên Dify *(việc phía Dify, bạn làm)*
- Trong `.env` của **Dify (service `api`)** thêm: `ENABLE_EMAIL_PASSWORD_LOGIN=true` → restart `api` + `web`.
- Tạo/dùng **1 tài khoản OWNER** của **"Admin's Workspace"** có **mật khẩu**, **tắt 2FA**. Đây là "service account" cho tích hợp.
- Verify: UI Dify hiện ô đăng nhập email/mật khẩu; `data-support-mail-login` chuyển `true`.
- SSO của team vẫn chạy song song (bật password chỉ THÊM lựa chọn).

### A2. Cấu hình `.env` hệ thống bạn
```
DIFY_CONSOLE_BASE=https://dify-api.ai-enso.com/console/api
DIFY_CONSOLE_EMAIL=<service owner email>
DIFY_CONSOLE_PASSWORD=<mật khẩu>
# giữ Service API nội bộ (đang chạy): 
DIFY_API_BASE=http://host.docker.internal:5010/v1
DIFY_DATASET_API_KEY=dataset-...        # đã có
DIFY_EMBEDDING_PROVIDER=langgenius/gemini/google
DIFY_EMBEDDING_MODEL=gemini-embedding-001        # ĐÃ XÁC NHẬN bật trong workspace
DIFY_LLM_PROVIDER=langgenius/gemini/google       # default khi gói không set model
DIFY_LLM_MODEL=gemini-2.5-flash                  # mặc định SME (⚠️ verify ĐÚNG id trong Dify)
```
> Embedding đã chốt **`gemini-embedding-001`** (workspace bật `gemini-embedding-001` + `gemini-embedding-2-preview`).
→ `./redeploy.sh --no-build` (chỉ đổi .env).

### A3. Verify Console API contract *(best-effort → khớp bản Dify của bạn)*
Chạy script curl xác nhận từng bước (đây là phần dễ lệch nhất). Lấy `ACCESS` từ login rồi thử import/publish/api-keys:
```bash
BASE=https://dify-api.ai-enso.com/console/api
# 1) login
curl -s -X POST $BASE/login -H "Content-Type: application/json" \
  -d '{"email":"<svc>","password":"<pw>","language":"en-US","remember_me":true}'
#   -> kỳ vọng {"result":"success","data":{"access_token":"...","refresh_token":"..."}}
# 2) (với ACCESS) import DSL thử, get workflow draft, publish, tạo api-key, xoá app
#   (mình sẽ cung cấp full script + đối chiếu path /apps/imports, /workflows/draft, /workflows/publish, /apps/{id}/api-keys)
```
→ Nếu path/payload lệch, chỉnh trong `app/core/dify_console.py` (đã gom 1 chỗ).

---

## 3. Phần B — Model theo gói (MỚI)

### B1. Data model (migration `0006_plan_model`)
- `pricing_plans` +cột: `llm_provider` (str null), `llm_model` (str null). `null` = dùng default `.env`.
- **Embedding GIỮ cố định toàn hệ thống** (không per-gói) — đổi embedding = phải re-index toàn bộ KB.

### B2. Provisioner đọc model theo gói *(sửa nhỏ code đã có)*
- `provision_app_for_bot`: `model = bot.customer.plan.llm_model or settings.dify_llm_model` (provider tương tự) → truyền vào `build_rag_dsl` (đã nhận sẵn `llm_provider/llm_model`).

### B3. Danh sách model được duyệt — *(đã chốt 3 model)*
Config `DIFY_ALLOWED_MODELS` (JSON), provider chung `langgenius/gemini/google`:
| Label hiển thị | model id (⚠️ verify đúng id trong Dify) | Ghi chú |
|---|---|---|
| Gemini Flash Lite | `gemini-2.5-flash-lite` | gói thấp / tiết kiệm |
| **Gemini Flash** | `gemini-2.5-flash` | **MẶC ĐỊNH** cho đa số gói SME |
| Gemini Pro | `gemini-2.5-pro` | gói cao |
- Admin chọn model cho gói từ dropdown này (không gõ tay) → tránh sai tên model.
- ⚠️ **id model phải khớp đúng** tên trong Dify (workspace đang dùng `gemini-3-flash-preview` cho "Final test" — tức id thực có thể khác `gemini-2.5-flash`). **Verify** bằng cách export DSL 1 app dùng model đó → đọc `model.name`, hoặc xem Model Provider. Nếu lệch, sửa lại id trong config.

### B4. UI "Gói dịch vụ" (admin)
- Form gói thêm ô **Model** (dropdown từ `DIFY_ALLOWED_MODELS`). Lưu vào `llm_provider/llm_model` của gói.
- **Gói seed (trial/starter/pro/business): KHÔNG gán model riêng** (user chốt "không cần") → `llm_model=null` → tất cả dùng **default `gemini-2.5-flash`**. Dropdown để admin **nâng gói cao lên Pro sau** nếu muốn (không bắt buộc lúc seed).

### B5. Đổi model gói áp dụng khi nào
- **Bot mới**: dùng model gói (hoặc default nếu gói null) lúc clone.
- **Bot đã clone**: KHÔNG tự đổi. Muốn áp dụng → **re-provision** hoặc nút "Cập nhật model" (update workflow draft + publish lại). *(Có thể làm sau; đợt đầu chỉ áp cho bot mới.)*

---

## 4. Phần C — Re-provision bot hiện có
- Bot "Bán quần áo", "Bán xe" có KB nhưng **chưa có app**.
- Thêm **nút "Tạo trợ lý riêng" / "Re-provision"** trên trang chi tiết bot → gọi `POST /bots/{id}/provision-retry` (đã có sẵn; tự tạo app nếu thiếu).
- (Tuỳ chọn) endpoint batch admin: provision mọi bot `dedicated` đang thiếu app.

---

## 5. Phần D — Chuyển đổi & dọn dẹp
- **"Final test"**: giữ làm app fallback an toàn (bot chưa provision xong vẫn trả lời). Sau khi mọi bot có app riêng thì nó chỉ còn là dự phòng.
- **Workspace clutter**: app `bot-<id>` nằm chung "Admin's Workspace" với app team. Giảm rối: đặt tên `bot-<id8> <tên shop>`, gắn tag "tenant". (Tương lai có thể tách workspace riêng — nhưng kéo theo đổi KB key + console account.)
- **Enforce `plan.max_bots/max_fanpages`** khi tạo bot/nối Fanpage (cột đã có ở module billing nhưng **chưa enforce** — nên thêm để gói có ý nghĩa).

---

## 6. Test end-to-end (sau khi code)
1. Bật mail-login → login console UI bằng email/mật khẩu OK.
2. Set `.env` console + `./redeploy.sh --no-build`.
3. Chạy script verify Console API (mục A3) → các bước OK / chỉnh `dify_console.py` nếu lệch.
4. **Tạo bot mới** → log "Đã tạo app riêng %s" → Studio thấy `bot-<id>` (Chatflow) → Chat thử trả lời **bằng tài liệu KB của shop** (RAG thật).
5. **Re-provision bot cũ** → chat RAG OK.
6. Gán model khác cho 1 gói → tạo bot mới ở gói đó → xác nhận app dùng đúng model.

---

## 7. ⚠️ Warnings & Recommendations

**Rủi ro / cảnh báo**
- 🔴 **Console API không có tài liệu ổn định** — đây là rủi ro lớn nhất. Pin Dify version, gom mọi call vào `dify_console.py`, **verify lại sau mỗi lần nâng cấp Dify**. Có sẵn rollback (xoá app mồ côi) + fallback app chung nên lỗi không làm chết dịch vụ.
- 🔴 **Bật mail-login = thêm bề mặt tấn công** (brute-force /console). Giảm thiểu: mật khẩu mạnh, **chỉ 1 tài khoản service**, theo dõi đăng nhập lỗi, cân nhắc **IP allowlist** cho `/console/api/login`.
- 🔴 **Console credentials = chìa khoá vạn năng workspace** → chỉ ở `.env` (không DB/UI/log), **rotate định kỳ**, tắt 2FA chỉ cho tài khoản service đó.
- 🟠 **Tên model phải KHỚP** provider/model đã bật trong workspace (vd `langgenius/gemini/google` + tên model) — sai là publish/chat lỗi. Dùng danh sách duyệt (`DIFY_ALLOWED_MODELS`) thay vì gõ tay.
- 🟠 **Xác nhận embedding model id** (`text-embedding-004` vs `gemini-embedding-001`) — KB đã index bằng cái nào thì giữ nguyên; đổi = re-index toàn bộ.
- 🟠 **Đổi model gói KHÔNG hồi tố** app đã clone (phải re-provision). Embedding **không** đổi theo gói.
- 🟡 **Chi phí**: N app × KB; mỗi shop dùng model bằng key của BẠN → kiểm soát qua `hard_cap_tokens` của gói (đã có ở billing).
- 🟡 **Workspace lẫn app team** → đặt tên/tag rõ.

**Khuyến nghị**
- ✅ Gán model theo gói (đã chốt) + danh sách duyệt → vừa upsell vừa an toàn tên model.
- ✅ Thêm **nút re-provision** trên bot detail (tận dụng `provision-retry`).
- ✅ **Enforce `max_bots/max_fanpages`** theo gói khi tạo bot/nối page.
- ✅ **Health-check Console login định kỳ** (cron nhỏ) → cảnh báo sớm khi token/login hỏng (vd ai đó tắt mail-login, đổi mật khẩu).
- ✅ **Audit log** cho provision (tạo/xoá app, đổi model) — truy vết khi sự cố.
- ✅ Giữ "Final test" làm fallback; chỉ gỡ khi đã chắc mọi bot có app riêng.
- 🔭 (Tương lai) Nếu thực sự cần BYOK → hướng **workspace-per-tenant** + đổi billing sang **phí nền tảng** (flat fee) thay vì bán token. Là sản phẩm khác, lên plan riêng.

---

## 8. Các điểm đã chốt + việc verify khi deploy

**Đã chốt (2026-06-09):**
1. **Mail-login**: mình **code trước**, sẽ **hướng dẫn bật `ENABLE_EMAIL_PASSWORD_LOGIN=true` + tạo tài khoản service owner sau** (đây là bước deploy, không chặn code).
2. **Embedding** = `gemini-embedding-001` (đã xác nhận bật trong workspace, cùng `gemini-embedding-2-preview`).
3. **DIFY_ALLOWED_MODELS** = 3 model Gemini: Flash Lite / **Flash (default)** / Pro (xem B3).
4. **Gói seed KHÔNG gán model riêng** → tất cả dùng default `gemini-2.5-flash`; admin nâng gói cao lên Pro sau qua dropnown.

**Còn phải VERIFY lúc deploy (không chặn code):**
- ⚠️ **ID model thật** trong Dify cho 3 model trên (vì "Final test" đang dùng `gemini-3-flash-preview` → có thể id khác `gemini-2.5-flash`). Export DSL 1 app dùng model đó → đọc `model.name`; chỉnh lại `DIFY_ALLOWED_MODELS` nếu lệch.
- ⚠️ **System default Embedding Model** trong Dify (Settings → Model Provider → System Model Settings) phải set `gemini-embedding-001` — đây cũng là nguyên nhân KB hôm trước bị "Lỗi/disabled segment". Sau khi set, **xoá + nạp lại** tài liệu KB bị lỗi cũ.
- ⚠️ **Console API contract** (login/import/draft/publish/api-keys) trên bản Dify của bạn (script A3).

---

### Phụ lục — file dự kiến đụng tới
- `app/core/config.py` (DIFY_ALLOWED_MODELS), `.env.example`
- `app/core/models.py` (+`pricing_plans.llm_provider/llm_model`), `migrations/versions/0006_plan_model.py` *(mới)*
- `app/admin/services/provisioner.py` (đọc model theo gói khi clone)
- `app/admin/routes/plans.py` + `shared_schemas.py` (field model trong gói) + `app/admin/routes/...` (endpoint danh sách model duyệt)
- `app/admin/static/{app.js,index.html}` (dropdown model ở form gói; nút re-provision ở bot detail)
- `app/core/dify_console.py` (chỉnh path nếu verify lệch) — **không đổi logic, chỉ khớp contract**
- *(Đã có sẵn, không phải viết lại: dify_console, templates.build_rag_dsl, provision_app_for_bot, webhook per-bot key.)*
