# Kế hoạch chuyển Admin Frontend sang React (Ant Design + TypeScript + Vite)

> Mục tiêu: thay lớp giao diện admin từ **HTML/CSS/JS thuần** sang **React** để dễ nâng cấp UI/UX,
> **giữ nguyên 100% logic nghiệp vụ** (API contract, luồng wizard, billing, OAuth… không đổi).

> ✅ **TRẠNG THÁI: ĐÃ TRIỂN KHAI (P0–P5)** — code FE ở `admin-web/`, build ra `app/admin/static`
> qua Docker multi-stage; `app/admin/main.py` thêm SPA fallback. Còn lại: **P6 nghiệm thu trên
> server test** (mục §10) + áp asset thương hiệu khi bạn gửi (sửa `admin-web/src/theme.ts`).
> §9 vẫn là backlog cho intern (chưa làm).

---

## 1. Mục tiêu & ràng buộc

**Mục tiêu**
- Thay [`app/admin/static/`](app/admin/static) (index.html + styles.css + app.js ~1.2k dòng vanilla) bằng app React.
- UI chuyên nghiệp hơn nhờ component library, dễ mở rộng về sau.

**Ràng buộc bắt buộc (không được vi phạm)**
1. **Không đổi logic nghiệp vụ.** Toàn bộ nghiệp vụ nằm ở backend; FE chỉ gọi REST API. Migration **không sửa** bất kỳ file backend nào dưới `app/admin/routes/`, `app/core/`, `app/webhook/`, schema, migration DB.
2. **Không đổi API contract.** Giữ nguyên path, method, payload, response của mọi endpoint hiện FE đang gọi.
3. **Không đổi quy trình deploy.** Vẫn 1 container admin (:8002), Nginx proxy như cũ, server **không cần cài Node** (build trong Docker). *Ngoại lệ duy nhất:* phần mount static trong `app/admin/main.py` thêm **SPA fallback** để BrowserRouter (URL đẹp) deep-link hoạt động — chỉ là lớp phục vụ static, KHÔNG đụng logic/route/handler (xem §7.2).
4. **Giữ nguyên hành vi đã có:** điều hướng, polling KB/provision, xử lý 401 → đăng xuất, redirect FB OAuth, lưu JWT ở localStorage, tiếng Việt.

---

## 2. Stack đã chốt

| Hạng mục | Lựa chọn | Lý do |
|---|---|---|
| Framework | **React 18** | Phổ biến, hệ sinh thái lớn |
| Ngôn ngữ | **TypeScript** | Map response API thành type, ít bug khi mở rộng |
| Build tool | **Vite** | Build nhanh, output static tĩnh chuẩn |
| UI library | **Ant Design (antd v5)** | Table/Form/Steps/Upload/Modal/DatePicker sẵn → ít công, hợp panel nhiều bảng/biểu mẫu tiếng Việt |
| Data fetching | **fetch wrapper có type (`api()`)** | Giữ đúng hành vi hiện tại (JWT, 401→logout, polling `setTimeout`). *(TanStack Query là nâng cấp §9 — để intern làm sau)* |
| Routing | **React Router (BrowserRouter)** + SPA fallback | URL đẹp `/customers`, `/bots/:id`; cần 1 thay đổi nhỏ ở lớp phục vụ static (xem §6, §7.2) |
| Phục vụ | **FastAPI StaticFiles** (như hiện tại) | Build Vite ghi ra thư mục FastAPI đang serve |

---

## 3. Nguyên tắc "không đổi nghiệp vụ" — Bản đồ API giữ nguyên

FE mới gọi **đúng các endpoint sau** (trích từ `app.js` hiện tại). Đây là "hợp đồng" giữa FE↔BE, **không thêm/bớt/sửa**:

**Auth**
- `POST /auth/register` · `POST /auth/login` → `{access_token}` · `GET /auth/me` → `{id,email,name,is_admin}`

**Bot (chủ shop)**
- `GET /bots` · `GET /bots/{id}` · `POST /bots` · `PUT /bots/{id}` · `PATCH /bots/{id}/status` · `DELETE /bots/{id}`
- `GET /bots/{id}/provision-status` · `POST /bots/{id}/provision-retry`

**Knowledge Base**
- `GET /bots/{id}/knowledge` · `POST /bots/{id}/knowledge/text` · `POST /bots/{id}/knowledge/file` *(multipart)* · `POST /bots/{id}/knowledge/qa` · `DELETE /bots/{id}/knowledge/{docId}` · `POST /bots/{id}/knowledge/hit-test`

**Fanpage / Facebook OAuth**
- `GET /bots/{id}/fanpages` · `POST /bots/{id}/fanpages` · `DELETE /bots/{id}/fanpages/{fpId}`
- `GET /facebook/oauth/url?bot_id=` · `GET /facebook/oauth/pages?session=` · `POST /facebook/oauth/link`

**Chat thử**
- `POST /bots/{id}/test-chat`

**Monitoring**
- `GET /monitoring/me` · `GET /monitoring/bots/{id}` · `GET /monitoring/overview`

**Billing (khách tự xem)**
- `GET /billing/me`

**Admin – Khách hàng**
- `GET /admin/customers` · `GET /admin/customers/{id}` · `POST /admin/customers/{id}/suspend` · `POST /admin/customers/{id}/activate` · `PATCH /admin/customers/{id}/role` · `POST /admin/customers/{id}/reset-password` · `DELETE /admin/customers/{id}` · `PATCH /admin/customers/{id}/plan`

**Admin – Gói**
- `GET /admin/plans` · `POST /admin/plans` · `PATCH /admin/plans/{id}` · `DELETE /admin/plans/{id}`

**Admin – Hoá đơn**
- `GET /admin/invoices` · `POST /admin/invoices/generate?period=` · `POST /admin/invoices/{id}/mark-paid` · `POST /admin/invoices/{id}/void`

> **TypeScript types** sẽ được khai báo bám sát `app/shared_schemas.py` (BotOut, KnowledgeDocOut, PlanOut, CustomerAdminOut, InvoiceOut, BillingMeOut…). Không suy diễn field mới; chỉ phản chiếu schema hiện có.

---

## 4. Bản đồ màn hình → file React (parity 1-1 với app.js)

| Màn hình hiện tại (app.js) | Trang React | Endpoint dùng |
|---|---|---|
| Auth (login/register tabs) | `pages/Auth.tsx` | `/auth/login`, `/auth/register`, `/auth/me` |
| Dashboard (list bot + thẻ billing) | `pages/Dashboard.tsx` + `components/BillingCard.tsx` | `/bots`, `/monitoring/me`, `/billing/me` |
| Wizard 5 bước (tạo/sửa bot) | `pages/BotWizard/` (Steps) | xem dưới |
| → B1 Thông tin cơ bản | `steps/StepBasic.tsx` | `POST/PUT /bots`, `/provision-status` |
| → B2 Knowledge Base | `steps/StepKB.tsx` | `/knowledge*`, `/hit-test`, `/provision-retry` |
| → B3 Thông tin shop | `steps/StepShop.tsx` | `PUT /bots/{id}` |
| → B4 Chat thử | `steps/StepChat.tsx` | `/test-chat`, `/provision-status` |
| → B5 Nối Fanpage | `steps/StepFanpage.tsx` | `/facebook/oauth/url`, `POST /fanpages` |
| Bot detail | `pages/BotDetail.tsx` | `/bots/{id}`, `/monitoring/bots/{id}`, `/fanpages`, `/knowledge` |
| FB connect picker (sau OAuth) | `pages/FbConnect.tsx` | `/facebook/oauth/pages`, `/facebook/oauth/link` |
| Admin – Tổng quan | `pages/admin/Overview.tsx` | `/monitoring/overview` |
| Admin – Khách hàng (list) | `pages/admin/Customers.tsx` | `/admin/customers` |
| Admin – Khách hàng (detail) | `pages/admin/CustomerDetail.tsx` | `/admin/customers/{id}`, `/admin/plans`, các action |
| Admin – Gói | `pages/admin/Plans.tsx` | `/admin/plans*` |
| Admin – Hoá đơn | `pages/admin/Invoices.tsx` | `/admin/invoices*` |

**Ánh xạ component vanilla → Ant Design**

| Hiện tại | Ant Design |
|---|---|
| `toast()` (div tự chế) | `message` / `notification` |
| `confirm()` / `prompt()` / `alert()` | `Modal.confirm` / `Modal` + `Form` |
| Bảng `<table>` | `<Table>` (sort/filter/paging client-side — tuỳ chọn, **không đổi API**) |
| Badge trạng thái | `<Tag>` |
| Thanh bước wizard | `<Steps>` |
| Vùng kéo-thả file | `<Upload.Dragger>` |
| Thanh usage % | `<Progress>` |
| KPI số liệu | `<Statistic>` |
| Form login/bot/plan | `<Form>` + `<Input>`/`<Select>`/`<DatePicker>` |
| Tabs (auth, KB) | `<Tabs>` |
| Khối "Cấu hình" bot detail | `<Descriptions>` |

---

## 5. Cấu trúc thư mục mới

```
admin-web/                      # ⟵ MỚI: source React (commit vào git)
├── index.html                  # entry Vite
├── package.json
├── tsconfig.json
├── vite.config.ts              # build.outDir trỏ về thư mục FastAPI serve
└── src/
    ├── main.tsx                # ReactDOM + ConfigProvider(viVN, theme) + Router
    ├── App.tsx                 # khung layout + định tuyến + guard auth
    ├── api/
    │   ├── client.ts           # fetch wrapper (JWT, 401→logout) — GIỮ NGUYÊN hành vi
    │   └── types.ts            # TS types phản chiếu shared_schemas.py
    ├── auth/
    │   ├── AuthContext.tsx     # token (localStorage) + me + login/logout
    │   └── useAuth.ts
    ├── components/             # Topbar, BillingCard, StatusTag, KpiRow…
    ├── pages/                  # các trang theo bảng §4
    │   ├── BotWizard/
    │   └── admin/
    └── lib/                    # esc/nfmt/fmtDate, hằng số TONES/STATUS/KB_STATUS

app/admin/static/               # ⟵ thư mục FastAPI ĐANG serve (build Vite ghi vào đây)
                                #    (xoá index.html/styles.css/app.js cũ; nội dung do build sinh)
```

**Quyết định vị trí build output:** Vite build → ghi thẳng vào `app/admin/static/` để **`main.py` không phải đổi** (`STATIC_DIR` giữ nguyên, mount `/` html=True giữ nguyên).
- Trong git: source React ở `admin-web/`; thư mục `app/admin/static/` để `.gitkeep` + `.gitignore` nội dung build (artifact sinh ra lúc Docker build).
- File cũ `index.html`, `styles.css`, `app.js` sẽ **xoá** (đã được React thay thế).

---

## 6. Routing, Auth & tích hợp hành vi cũ

**Routing: dùng `BrowserRouter`** — URL đẹp `/customers`, `/bots/:id`, `/plans`… *(đã chốt)*.
- Hệ quả: refresh/deep-link `/customers` sẽ rơi vào StaticFiles và trả 404. Cần **SPA fallback** ở FastAPI: mọi path không khớp API/asset đều trả `index.html` để React tự định tuyến tiếp. Đây là thay đổi **lớp phục vụ static**, KHÔNG phải logic nghiệp vụ (chi tiết §7.2).
- FB OAuth vẫn redirect về root `…/?fb_session=…&bot_id=…` hoặc `…/?fb_error=…` (xác nhận tại [facebook.py:160](app/admin/routes/facebook.py)) → **redirect URI ở backend KHÔNG đổi**. Boot app đọc `location.search` (`fb_session`/`fb_error`/`bot_id`) y như `boot()` hiện tại, rồi `navigate(...)` + `history.replaceState` dọn query và vào route picker.
- Vite build với `base: "/"` (asset path tuyệt đối) để deep-link `/customers` vẫn nạp đúng `/assets/*` (xem §7.1).

**Auth — giữ nguyên cơ chế:**
- JWT lưu `localStorage["token"]` (đúng key cũ để phiên đang đăng nhập không bị mất).
- `api()` gắn `Authorization: Bearer`; gặp `401` → xoá token + về màn đăng nhập (giữ nguyên logic `clearAuth()` hiện tại).
- Upload file vẫn dùng `multipart/form-data` riêng (như `apiUpload()`).
- Phân quyền: ẩn menu admin (Tổng quan/Khách hàng/Gói/Hoá đơn) khi `me.is_admin === false` — giống `showTopbar()`.

**Same-origin:** FE phục vụ cùng origin với API (cùng :8002) → tiếp tục gọi **đường dẫn tương đối** (`/bots`…), **không cần base URL/env, không đụng cấu hình CORS**.

---

## 7. Tích hợp build & deploy (server KHÔNG cần Node)

### 7.1 `admin-web/vite.config.ts`
```ts
export default defineConfig({
  plugins: [react()],
  base: "/",                               // asset path tuyệt đối — BẮT BUỘC với BrowserRouter (deep-link /customers vẫn nạp /assets/*)
  build: { outDir: "../app/admin/static", emptyOutDir: true },
});
```

### 7.2 SPA fallback ở FastAPI (thay đổi serving DUY NHẤT ở backend)
`BrowserRouter` cần mọi path không khớp API/asset trả về `index.html`. Sửa phần mount tĩnh trong [`app/admin/main.py`](app/admin/main.py) thành lớp con `StaticFiles` có fallback:
```python
class SPAStaticFiles(StaticFiles):
    async def get_response(self, path, scope):
        res = await super().get_response(path, scope)
        if res.status_code == 404:                  # không phải asset → trả SPA, React tự route
            return await super().get_response("index.html", scope)
        return res

app.mount("/", SPAStaticFiles(directory=str(STATIC_DIR), html=True), name="spa")
```
- **An toàn với API:** các router API `include` TRƯỚC mount nên luôn được ưu tiên; chỉ path KHÔNG khớp router/asset mới rơi vào fallback. Không che, không đổi response của bất kỳ endpoint nào.
- Là **file backend DUY NHẤT** bị chạm, và chỉ ở phần phục vụ static — không đụng route/handler/nghiệp vụ.

### 7.3 Dockerfile — chuyển sang **multi-stage** (thêm stage Node build)
```dockerfile
# ---- Stage 1: build FE ----
FROM node:20-slim AS webbuilder
WORKDIR /web
COPY admin-web/package*.json ./
RUN npm ci
COPY admin-web/ ./
RUN npm run build          # -> /web/../app/admin/static? KHÔNG: build trong stage này ra /web/dist

# (điều chỉnh outDir = "dist" trong stage build, rồi COPY sang đúng chỗ ở stage 2)

# ---- Stage 2: runtime Python (giữ nguyên phần cũ) ----
FROM python:3.12-slim
... (như Dockerfile hiện tại: cài requirements, COPY app, migrations, alembic.ini) ...
# Ghi đè thư mục static bằng bản build React:
COPY --from=webbuilder /web/dist ./app/admin/static
```
> Chi tiết outDir sẽ chốt khi code (build ra `dist` trong stage 1 rồi COPY, hoặc build thẳng — chọn cách rõ ràng, không lệ thuộc thứ tự COPY). **Stage Python giữ nguyên** → webhook/admin runtime không đổi.

### 7.4 `.dockerignore` / `.gitignore`
- `.dockerignore`: thêm `admin-web/node_modules`, `admin-web/dist`.
- `.gitignore`: `admin-web/node_modules`, `app/admin/static/*` (trừ `.gitkeep`).

### 7.5 Những thứ **KHÔNG đổi**
- `docker-compose.yml`, `redeploy.sh`, cấu hình Nginx, port 8002, `.env`.
- Logic nghiệp vụ & toàn bộ route API. File backend duy nhất bị chạm là `app/admin/main.py` — chỉ phần mount static (SPA fallback §7.2).

---

## 8. Lộ trình triển khai theo giai đoạn

| Pha | Nội dung | Kết quả |
|---|---|---|
| **P0 – Khung** | Tạo `admin-web/` (Vite+React+TS+antd), `client.ts` + `types.ts`, AuthContext, layout Topbar, **BrowserRouter**, ConfigProvider(viVN + theme thương hiệu §12), + **SPA fallback** ở `main.py` (§7.2). | App chạy, đăng nhập/đăng xuất, phân quyền menu, deep-link refresh OK. |
| **P1 – Bot cơ bản** | Dashboard (list bot + BillingCard), Bot detail, bật/tạm dừng/xoá, toggle status. | Parity phần "Bot của tôi". |
| **P2 – Wizard** | 5 bước (Steps): Basic → KB (Upload/Text/QA + hit-test + banner provision + poll) → Shop → Chat thử → Fanpage. | Parity wizard, kể cả polling KB/provision. |
| **P3 – Facebook** | OAuth flow (url → redirect → picker → link), nối thủ công, gỡ fanpage. | Parity FB. |
| **P4 – Admin billing** | Tổng quan, Khách hàng (list+detail+actions), Gói (CRUD), Hoá đơn (list/generate/mark-paid/void). | Parity toàn bộ admin. |
| **P5 – Build & deploy** | Dockerfile multi-stage, ignore files, xoá static cũ, tài liệu hoá. | `docker compose build && up` ra UI React. |
| **P6 – Nghiệm thu** | Đối chiếu checklist §10 trên server test. | Ký duyệt. |

> Có thể gộp P0–P4 nếu muốn nhanh; tách pha giúp review từng phần dễ hơn.

---

## 9. Khuyến nghị nâng cấp (ý tưởng hay — KHÔNG đổi nghiệp vụ/API)

> 🔖 **Phạm vi: ĐỂ DÀNH cho dev intern phát triển ở giai đoạn sau** — KHÔNG nằm trong đợt migration này.
> Migration lõi giữ đúng hành vi hiện tại: **fetch wrapper thủ công + polling `setTimeout`**, và **giữ `confirm/alert/prompt` gốc** để bám sát parity. Mục dưới là **backlog** cho intern:

Tất cả mục dưới chỉ cải thiện UX/chất lượng FE, **không** thêm/sửa endpoint:

1. **TanStack Query** cho fetch/poll: thay `setTimeout` thủ công của KB (`scheduleKBPoll`) và provision (`waitProvision`) bằng `refetchInterval` có điều kiện → gọn, ít lỗi rò timer.
2. **Modal thay `prompt/alert/confirm`:** lý do khoá khách, hiển thị mật khẩu reset (kèm nút Copy), xác nhận xoá → trải nghiệm tốt hơn, vẫn đúng luồng.
3. **Bảng AntD có tìm kiếm/sắp xếp/phân trang client-side** cho Khách hàng & Hoá đơn (dữ liệu trả về full list nên xử lý phía client, **không cần API phân trang**).
4. **Theme & thương hiệu:** ConfigProvider token primary `#2563eb` (giữ màu cũ) + bo góc, dark-mode tuỳ chọn.
5. **Skeleton/loading state** thay `"Đang tải…"`, `Result` cho trạng thái rỗng/lỗi.
6. **Code-splitting** cụm admin (lazy import) để bundle khách nhẹ hơn.
7. **Hiển thị token usage rõ hơn:** `Progress` + cảnh báo màu khi ≥80%/≥100% (giữ đúng ngưỡng/logic màu hiện có trong `renderBillingCard`).
8. **(Pha sau, tuỳ chọn) URL đẹp** bằng BrowserRouter + fallback FastAPI (xem §6).

> Toàn bộ §9 thuộc backlog của intern — **đợt migration này KHÔNG thực hiện** mục nào trong số đó.

---

## 10. Checklist nghiệm thu (đảm bảo không sót & không đổi nghiệp vụ)

- [ ] Đăng ký → tự đăng nhập → auto gán gói trial hiển thị đúng (BillingCard).
- [ ] Đăng nhập/đăng xuất; 401 (token hết hạn) → tự về màn đăng nhập.
- [ ] Phân quyền: tài khoản thường KHÔNG thấy menu admin; admin thấy đủ.
- [ ] Tạo bot: chờ provision KB; banner "đang khởi tạo"/"lỗi + thử lại" hoạt động.
- [ ] KB: upload file (drag & chọn), dán text, thêm Q&A, xoá doc; trạng thái indexing tự cập nhật; hit-test trả kết quả.
- [ ] Chat thử: gửi/nhận, giữ `conversation_id`, cảnh báo khi app RAG chưa sẵn sàng.
- [ ] Nối Fanpage: qua OAuth (redirect → picker → link) **và** thủ công; gỡ fanpage.
- [ ] Bot detail: KPI token/chat tháng, danh sách fanpage, cấu hình, sửa/bật-tắt/xoá.
- [ ] Billing enforcement KHÔNG đổi (server lo); FE chỉ hiển thị `status_label` (active/overdue/over_cap/suspended).
- [ ] Admin – Tổng quan: KPI + xếp hạng theo token.
- [ ] Admin – Khách: list, detail, suspend/activate, đổi quyền, reset mật khẩu (hiện 1 lần), gán gói + ngày hết hạn, xoá.
- [ ] Admin – Gói: thêm/sửa/xoá; field code disabled khi sửa; hard_cap/max trống = ∞.
- [ ] Admin – Hoá đơn: generate theo `period`, đánh dấu đã thu (gia hạn +30 ngày do BE xử lý), huỷ.
- [ ] `docker compose build && up`: container admin phục vụ UI React tại `/`; `curl :8002/health` OK; asset tải được.
- [ ] So khớp từng response: không field nào FE đòi hỏi mà BE không trả (dựa trên `shared_schemas.py`).

---

## 11. Rủi ro & cách giảm

| Rủi ro | Giảm thiểu |
|---|---|
| Sót tính năng khi viết lại | Bám bảng §4 + checklist §10; review theo pha. |
| Lệch hành vi 401/upload/poll | Tái dùng đúng logic `api()`/`apiUpload()`/poll; viết `client.ts` 1 nguồn. |
| Deep-link `/customers` refresh 404 | SPA fallback ở FastAPI (§7.2) trả `index.html`; router include TRƯỚC mount nên không che API. |
| Redirect FB sai sau khi đổi FE | FB vẫn về root `/?fb_session=…`; đọc `location.search` ở boot → redirect URI BE **không đổi**. |
| Bundle lớn / tải chậm | antd tree-shake (ES import), code-split admin, `base:"/"`. |
| Server không có Node | Build trong Docker multi-stage; runtime vẫn Python thuần. |
| Mất phiên đăng nhập khi chuyển | Giữ nguyên key `localStorage["token"]`. |

---

## 12. Quyết định đã chốt & việc cần bạn cung cấp

**Đã chốt (2026-06-08):**
1. **Thư mục source FE:** `admin-web/`. ✅
2. **Phạm vi nâng cấp UX (§9):** **để sau** — backlog cho dev intern, đợt này KHÔNG làm. ✅
3. **Routing:** **BrowserRouter + SPA fallback** (URL đẹp). ✅ → kéo theo thay đổi serving §7.2.
4. **Xoá hẳn 3 file static cũ** (`index.html`/`styles.css`/`app.js`) sau khi React chạy ổn. ✅
5. **Theme thương hiệu:** **CÓ** → cần bạn cung cấp (xem dưới). Trước khi có, P0 tạm dùng primary `#2563eb`, thay sau không tốn công.

**⏳ Cần bạn gửi để áp theme thương hiệu (mục 5):**
- File **logo** (SVG/PNG nền trong; bản ngang cho topbar, và favicon nếu có) — đường dẫn/đính kèm.
- **Mã màu**: primary, (tuỳ chọn) màu phụ/success/warning/danger, màu nền.
- **Font** (nếu có guideline) + tên thương hiệu hiển thị trên topbar (thay "🤖 Chatbot Manager").
> Nếu chưa sẵn, tôi vẫn khởi động P0 với màu hiện tại và ráp logo/màu khi bạn gửi.

---

### Tóm tắt 1 dòng
Dựng app **React + TS + Ant Design + Vite** trong `admin-web/`, build ra `app/admin/static` qua **Docker multi-stage**, **BrowserRouter + SPA fallback** (URL đẹp, chỉ chạm `main.py` ở lớp serving), **giữ nguyên toàn bộ API & nghiệp vụ**; §9 là backlog cho intern; triển khai theo 6 pha với checklist parity để nghiệm thu.
