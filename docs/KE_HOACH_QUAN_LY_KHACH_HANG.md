# Master Plan — Module Quản lý Khách hàng + Bảng giá (Pricing & Billing)

> Mục tiêu: admin có **module quản lý khách hàng** (xem/khoá/phân quyền/usage) và **bảng giá + hoá đơn**
> cho mô hình **gói tháng + hạn mức token, vượt tính thêm**, **tự chặn khi vượt trần/quá hạn/bị khoá**,
> thanh toán **thủ công** (admin đánh dấu đã thu). Liên quan §3, §8 của `KE_HOACH_TRIEN_KHAI.md`.

**Quyết định đã chốt (2026-06-08):**
1. Mô hình giá = **gói tháng + included tokens + overage** (vượt tính thêm).
2. Enforcement = **tự chặn**: bot ngừng trả lời khi khách bị khoá / quá hạn thanh toán / chạm **trần cứng**.
3. Thanh toán = **thủ công** (admin bấm "đã thu").

---

## 0. Hiện trạng & khoảng cách

| Có sẵn | Thiếu (làm ở plan này) |
|---|---|
| `Customer` (email, password_hash, name, **is_admin**, **is_active**, created_at) | UI/API admin quản lý khách (list/chi tiết/khoá/role) |
| Khách tự đăng ký/đăng nhập (`auth.py`, bcrypt+JWT) | `is_admin` đang phải set tay bằng SQL → cần UI |
| `usage_logs` (token theo **bot**), `monitoring` gộp theo bot/khách/tháng | Bảng giá (`pricing_plans`), gán gói cho khách, **quota** |
| `require_admin`, `/monitoring/overview` (admin) | **Hoá đơn** (sinh từ usage, đánh dấu đã thu) |
| `sell_price_per_million_tokens` (1 đơn giá toàn cục) | **Enforcement** ở webhook (chặn khi vượt/khoá) |

> Điểm mấu chốt: usage hiện ghi **theo bot**; quản lý khách + billing cần gộp **theo customer** (customer → nhiều bot).

---

## 1. ⚠️ Hoà giải "vượt tính thêm" vs "tự chặn" — 2 ngưỡng token

Hai yêu cầu này mâu thuẫn nếu chỉ có 1 ngưỡng. Giải pháp: **mỗi gói có 2 mốc**:

```
0 ──────────── included_tokens ──────────── hard_cap_tokens ──────▶
   (trong gói)     │  vùng OVERAGE (tính thêm)  │   (CHẶN — bảo vệ chi phí)
                   │  overage_price_per_million │
```
- **`included_tokens`**: nằm trong giá gói. Vượt mốc này → tính **overage** theo `overage_price_per_million`.
- **`hard_cap_tokens`** (nullable): **trần cứng** — chạm là bot ngừng trả lời (chống "cháy túi" Dify). `null` = không chặn theo usage (chỉ chặn khi khoá/quá hạn).
- Khách muốn xài thêm → nâng gói hoặc admin nới `hard_cap`.

**Bot bị chặn khi (bất kỳ điều nào):**
1. `customer.is_active = false` (bị khoá), hoặc
2. **Quá hạn thanh toán**: `now > plan_expires_at + grace_days`, hoặc
3. **Chạm trần**: `hard_cap_tokens` có giá trị và `used_tokens_tháng >= hard_cap_tokens`.

---

## 2. Data model (Alembic `0005_billing`)

### 2.1 `pricing_plans` — gói dịch vụ (mới)
| cột | kiểu | ghi chú |
|---|---|---|
| id | UUID PK | |
| code | varchar unique | slug: `trial`/`starter`/`pro` |
| name | varchar | tên hiển thị |
| description | text | |
| price_monthly | numeric(12,2) | giá/tháng (VND) |
| included_tokens | bigint | hạn mức kèm gói |
| overage_price_per_million | numeric(12,2) | đơn giá vượt (VND/1tr token) |
| hard_cap_tokens | bigint null | trần cứng (null = không chặn theo usage) |
| max_bots | int null | giới hạn số bot (null = ∞) |
| max_fanpages | int null | giới hạn Fanpage (null = ∞) |
| is_active | bool | còn bán không |
| sort_order | int | thứ tự hiển thị |
| created_at / updated_at | timestamptz | |

### 2.2 `customers` — bổ sung cột
| cột thêm | kiểu | ghi chú |
|---|---|---|
| phone | varchar null | liên hệ |
| company | varchar null | tên shop/cty |
| notes | text null | ghi chú nội bộ (admin) |
| plan_id | UUID FK→pricing_plans null | gói hiện tại |
| plan_started_at | timestamptz null | bắt đầu chu kỳ |
| plan_expires_at | timestamptz null | **đã thanh toán tới ngày** (quá ngày = overdue) |
| suspended_at | timestamptz null | thời điểm khoá |
| suspended_reason | text null | lý do khoá |
| last_login_at | timestamptz null | theo dõi hoạt động |

> Giữ nguyên `is_active` làm cờ khoá (login đã check). `suspended_*` chỉ để lưu ngữ cảnh.

### 2.3 `monthly_usage` — bộ đếm theo KHÁCH/tháng (mới, cho enforcement O(1))
| cột | kiểu | ghi chú |
|---|---|---|
| customer_id | UUID | PK phần 1 |
| period | varchar(7) | `YYYY-MM`, PK phần 2 |
| total_tokens | bigint default 0 | cộng dồn |
| chat_count | int default 0 | |
| updated_at | timestamptz | |

> Cập nhật **tăng dần** mỗi lần `record_usage` (đã có bot→customer). Webhook đọc 1 dòng này để check quota → nhanh, không phải JOIN/SUM mỗi tin. `usage_logs` vẫn giữ chi tiết theo bot.

### 2.4 `monthly_invoices` — hoá đơn (mới)
| cột | kiểu | ghi chú |
|---|---|---|
| id | UUID PK | |
| customer_id | UUID FK | |
| period | varchar(7) | unique cùng customer_id |
| plan_name / plan_price / included_tokens / overage_price_per_million | **snapshot** | chốt tại thời điểm sinh hoá đơn (đổi gói sau không làm sai hoá đơn cũ) |
| used_tokens | bigint | từ `monthly_usage` |
| overage_tokens | bigint | `max(0, used - included)` |
| overage_amount | numeric(12,2) | `overage_tokens/1tr × overage_price` |
| total_amount | numeric(12,2) | `price_monthly + overage_amount` |
| currency | varchar default 'VND' | |
| status | varchar | `draft`/`issued`/`paid`/`void` |
| issued_at / due_date / paid_at / paid_note | | thanh toán thủ công |
| created_at / updated_at | | |

---

## 3. Backend API (tất cả dưới `require_admin`, trừ phần "khách tự xem")

### 3.1 Quản lý khách — `app/admin/routes/customers.py` (mới)
- `GET /admin/customers` — list: email, name, status, gói, **used/included token tháng**, #bot, last_login, created. Hỗ trợ search + filter status/gói.
- `GET /admin/customers/{id}` — chi tiết: hồ sơ, gói + hạn dùng, usage tháng, danh sách bot, hoá đơn.
- `PATCH /admin/customers/{id}` — sửa name/phone/company/notes.
- `POST /admin/customers/{id}/suspend` · `/activate` — khoá/mở (kèm lý do) → set `is_active`.
- `PATCH /admin/customers/{id}/role` — set/bỏ `is_admin` (⚠️ chặn tự hạ quyền chính mình / admin cuối cùng).
- `PATCH /admin/customers/{id}/plan` — gán gói + đặt `plan_expires_at` (đã thu tới ngày).
- `POST /admin/customers/{id}/reset-password` — đặt mật khẩu tạm (trả về 1 lần) / gửi link.
- `DELETE /admin/customers/{id}` — xoá (⚠️ cascade bot → **deprovision Dify** app+KB như `delete_bot`). Khuyến nghị **khoá thay vì xoá** để giữ lịch sử hoá đơn.

### 3.2 Bảng giá — `app/admin/routes/plans.py` (mới)
- `GET/POST /admin/plans`, `GET/PATCH/DELETE /admin/plans/{id}` (xoá mềm = `is_active=false` nếu đang có khách dùng).

### 3.3 Hoá đơn — `app/admin/routes/invoices.py` (mới)
- `GET /admin/invoices?period=&status=&customer_id=` — list.
- `POST /admin/invoices/generate?period=YYYY-MM` — sinh hàng loạt từ `monthly_usage` (idempotent: bỏ qua kỳ đã có).
- `GET /admin/invoices/{id}` — chi tiết.
- `POST /admin/invoices/{id}/mark-paid` — đánh dấu đã thu (+ `paid_note`) → có thể tự gia hạn `plan_expires_at` +1 tháng.
- `POST /admin/invoices/{id}/void` — huỷ.

### 3.4 Khách tự xem (không phải admin) — bổ sung vào `monitoring`/mới `billing.py`
- `GET /billing/me` — gói hiện tại, included/used token tháng, % dùng, ngày hết hạn, danh sách hoá đơn của chính mình.
- (Sau) `GET /billing/plans` nếu cho khách tự chọn/nâng gói.

---

## 4. Enforcement (webhook) — chặn khi vượt/khoá

Trong `app/webhook/facebook.py` (và Telegram/Zalo nếu cần), **trước khi gọi Dify**:
```
bot, page_token, inputs, api_key = _resolve_routing(page_id)
customer = bot.customer
if not _can_serve(customer, used_tokens_month):   # đọc monthly_usage
    -> KHÔNG gọi Dify. Gửi câu BLOCKED_REPLY_MESSAGE ("Dịch vụ đang tạm ngưng,
       vui lòng liên hệ shop…") cho khách, log lại để admin thấy.
    return
```
`_can_serve`: áp 3 điều kiện ở §1. Hàm dùng chung đặt trong `app/core/billing.py` (mới) để webhook + admin dùng lại.

**Ghi usage + đếm:** sửa `record_usage` (repository) để **đồng thời upsert `monthly_usage`** (`+= total_tokens`, `chat_count += 1`). Một transaction, không chặn trả lời (đã chạy sau khi gửi câu trả lời).

> Lưu ý: quota check dựa trên usage **tới thời điểm hiện tại** (tin trước). Token tin hiện tại biết sau (message_end) → có thể lố tối đa 1 tin, chấp nhận được.

---

## 5. Frontend (admin SPA — `app/admin/static`)

Thêm vào topbar (chỉ admin thấy): **Khách hàng**, **Gói dịch vụ**, **Hoá đơn**.

- **Khách hàng**: bảng (search, lọc status/gói) → mỗi dòng hiện status, gói, thanh token used/included, #bot. Bấm vào → **trang chi tiết khách**: hồ sơ + đổi gói + đặt hạn thanh toán, đồng hồ usage, danh sách bot, hoá đơn, nút Khoá/Mở, Reset mật khẩu.
- **Gói dịch vụ**: CRUD gói (giá, included, overage, hard_cap, max_bots/fanpages).
- **Hoá đơn**: list theo kỳ/status, nút **"Sinh hoá đơn tháng"**, mỗi hoá đơn có nút **"Đánh dấu đã thu"** / Huỷ.
- **Phía khách** (trang của họ): thêm thẻ "Gói & Hạn mức" (đang dùng X/Y token, hết hạn ngày…) + danh sách hoá đơn — minh bạch.

UX: ẩn thuật ngữ kỹ thuật với khách; cảnh báo trực quan khi dùng >80% / >100% / bị khoá.

---

## 6. Config (.env) bổ sung — *(đã chốt giá trị)*
```
BILLING_CURRENCY=VND
DEFAULT_PLAN_CODE=trial          # auto-gán khi khách đăng ký
TRIAL_DAYS=14                    # hạn dùng gói trial (token lấy từ gói trial)
OVERDUE_GRACE_DAYS=3             # ân hạn sau khi quá hạn mới chặn
BLOCKED_REPLY_MESSAGE=Dịch vụ đang tạm ngưng. Vui lòng liên hệ shop để được hỗ trợ.
```
> `sell_price_per_million_tokens` cũ thành **fallback** khi gói chưa đặt overage. Khi đăng ký:
> auto-gán gói `DEFAULT_PLAN_CODE` (trial) + `plan_expires_at = now + TRIAL_DAYS`.

---

## 7. Lộ trình (phân đợt)

| Đợt | Nội dung | Kết quả |
|---|---|---|
| **B1. Quản lý khách (core)** | Cột customers + API list/detail/suspend/role/reset/notes + UI "Khách hàng". `is_admin` set qua UI. | Admin quản được khách, hết phải SQL tay. |
| **B2. Bảng giá + gán gói** | `pricing_plans` CRUD + gán gói cho khách + auto-gán gói mặc định khi đăng ký. | Có gói, mỗi khách 1 gói + hạn mức. |
| **B3. Đếm usage + enforcement** | `monthly_usage` + sửa `record_usage` + `_can_serve` + chặn ở webhook + đồng hồ usage trên UI. | Vượt trần/khoá/quá hạn → bot tự ngừng. |
| **B4. Hoá đơn** | `monthly_invoices` + sinh hoá đơn từ usage + đánh dấu đã thu + trang hoá đơn (admin + khách). | Chốt sổ + thu tiền thủ công. |
| **B5 (sau)** | Cron tự sinh hoá đơn đầu tháng; email cảnh báo 80%/100%/hoá đơn; khách tự nâng gói; cổng thanh toán; audit log. | Tự động hoá. |

> Khuyến nghị làm **B1 trước** (giá trị ngay, ít rủi ro), rồi B2→B3→B4.

---

## 8. Khuyến nghị — ✅ ĐÃ DUYỆT (áp dụng tất cả)
- **Snapshot** thông tin gói vào hoá đơn → đổi giá sau không làm sai hoá đơn cũ.
- **Token là gốc bất biến**, tiền tính theo snapshot rate (VND). Không dùng `total_price` của Dify để thu (đó là giá vốn).
- **Khoá thay vì xoá** khách (giữ lịch sử usage/hoá đơn). Xoá cứng chỉ khi cần + phải deprovision Dify.
- **Bảo vệ admin cuối cùng**: không cho tự hạ quyền/khoá chính mình, không xoá admin cuối.
- **Audit log** hành động admin (khoá/đổi gói/đánh dấu đã thu) — minh bạch, chống tranh chấp. (B5)
- **Gói `trial`** quota nhỏ khi đăng ký → onboarding mượt, vẫn chặn được chi phí.
- **Per-customer override** (nới `hard_cap`/included riêng cho khách đặc biệt) — cột override trên customer (tuỳ chọn).
- **Cảnh báo sớm** 80% quota (email/thông báo) trước khi chạm trần — giảm cú sốc bị chặn.
- **Ân hạn (grace)** vài ngày sau quá hạn mới chặn — tránh khoá nhầm khách đang chuyển khoản.

---

## 9. Quyết định đã chốt
1. Tiền = **VND**; kỳ tính = **tháng dương lịch** (khớp `monitoring`). ✅
2. **Ân hạn quá hạn = 3 ngày** (`OVERDUE_GRACE_DAYS=3`). ✅
3. Bot bị chặn → **gửi câu** `BLOCKED_REPLY_MESSAGE` (mặc định *"Dịch vụ đang tạm ngưng. Vui lòng liên hệ shop để được hỗ trợ."*). ✅
4. Khách đăng ký mới → **auto-gán gói `trial`** (50k token / 14 ngày). ✅
5. Gói mẫu → **seed sẵn (mock)** dưới đây, bạn chỉnh số sau. ✅

### 9.1 Gói mẫu seed (MOCK — sửa lại trong UI "Gói dịch vụ")
| code | name | price/tháng (VND) | included_tokens | overage (VND/1tr) | hard_cap_tokens | max_bots | max_fanpages |
|---|---|---|---|---|---|---|---|
| `trial` | Dùng thử | 0 | 50,000 | 0 *(không cho vượt)* | 50,000 | 1 | 1 |
| `starter` | Khởi đầu | 199,000 | 1,000,000 | 50,000 | 3,000,000 | 2 | 2 |
| `pro` | Chuyên nghiệp | 499,000 | 5,000,000 | 40,000 | 15,000,000 | 10 | 10 |
| `business` | Doanh nghiệp | 1,490,000 | 20,000,000 | 30,000 | *(null = không chặn)* | *(null = ∞)* | *(null = ∞)* |

> Ghi chú: `trial` đặt `hard_cap = included = 50k` → hết 50k token là **chặn ngay** (không tính overage). Các gói trả phí cho vượt mức (overage) tới `hard_cap` thì chặn. `business` không chặn theo usage (chỉ chặn khi khoá/quá hạn). **Số liệu chỉ là mock để seed**, bạn sửa trong UI sau.
> Seed các gói này bằng một migration data (hoặc script `seed_plans`) chạy 1 lần.

---

### Phụ lục — file dự kiến đụng tới
- `app/core/models.py` (+cột customers, +`pricing_plans`/`monthly_usage`/`monthly_invoices`)
- `app/core/billing.py` *(mới — `_can_serve`, tính overage)*, `app/core/repository.py` (`record_usage` upsert `monthly_usage`)
- `app/admin/routes/{customers,plans,invoices,billing}.py` *(mới)*, đăng ký ở `app/admin/main.py`
- `app/admin/routes/auth.py` (auto-gán gói mặc định + cập nhật `last_login_at`)
- `app/webhook/facebook.py` (gate `_can_serve` trước khi gọi Dify)
- `app/shared_schemas.py` (schemas plan/invoice/customer-admin)
- `app/admin/static/{app.js,index.html,styles.css}` (3 trang mới)
- `migrations/versions/0005_billing.py` *(mới)*; `app/core/config.py`, `.env.example`
