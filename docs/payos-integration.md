# Tích hợp PayOS — Tài liệu triển khai

> Ngày triển khai: 2026-06-09
> Branch: `payos_toan`
> Phiên bản PayOS API: v2 (REST, không dùng SDK)

---

## Mục lục

1. [Tổng quan](#1-tổng-quan)
2. [Luồng thanh toán](#2-luồng-thanh-toán)
3. [Cấu hình môi trường](#3-cấu-hình-môi-trường)
4. [Database migration](#4-database-migration)
5. [Backend — files thay đổi](#5-backend--files-thay-đổi)
6. [Frontend — files thay đổi](#6-frontend--files-thay-đổi)
7. [API endpoints](#7-api-endpoints)
8. [Cài đặt Webhook trên PayOS Dashboard](#8-cài-đặt-webhook-trên-payos-dashboard)
9. [Chạy migration trong Docker](#9-chạy-migration-trong-docker)
10. [Lưu ý triển khai production](#10-lưu-ý-triển-khai-production)
11. [Xử lý sự cố](#11-xử-lý-sự-cố)

---

## 1. Tổng quan

Tích hợp cổng thanh toán **PayOS** (Việt Nam) cho phép khách hàng tự nâng cấp gói dịch vụ ngay trong admin panel bằng cách quét mã QR hoặc thanh toán qua link.

**Công nghệ:**
- Gọi trực tiếp PayOS REST API v2 qua `httpx` (không dùng SDK)
- Chữ ký HMAC-SHA256 với `checksum_key`
- Frontend polling mỗi 3 giây để phát hiện thanh toán thành công
- Webhook nhận xác nhận từ PayOS và kích hoạt gói tự động

---

## 2. Luồng thanh toán

```
Khách bấm "Nâng cấp"
        │
        ▼
POST /billing/checkout
  ├─ Huỷ đơn pending cũ (nếu có)
  ├─ Gọi PayOS API tạo payment link
  ├─ Lưu PaymentOrder (status=pending) vào DB
  └─ Trả về: checkout_url, qr_code, order_code
        │
        ▼
Frontend mở PaymentModal
  ├─ Hiển thị QR code (via api.qrserver.com)
  ├─ Hiển thị countdown 15 phút
  ├─ Nút "Mở trang thanh toán" (checkout_url)
  └─ Polling GET /billing/payment/{order_code} mỗi 3s
        │
        ▼ (khách quét QR và thanh toán)
        │
PayOS gọi POST /billing/payos/webhook
  ├─ Log raw body để debug
  ├─ Parse + validate Pydantic
  ├─ Xác thực chữ ký HMAC-SHA256
  ├─ Cập nhật PaymentOrder.status = "paid"
  ├─ Cập nhật Customer.plan_id + plan_expires_at
  └─ Trả {"success": true}
        │
        ▼
Frontend polling phát hiện status="paid"
  ├─ Đóng modal, hiện thông báo thành công
  └─ Refresh billing info
```

**Trạng thái đơn hàng:** `pending` → `paid` / `cancelled` / `expired`

---

## 3. Cấu hình môi trường

Thêm vào file `.env`:

```env
# ===== PayOS =====
PAYOS_CLIENT_ID=your_client_id_here
PAYOS_API_KEY=your_api_key_here
PAYOS_CHECKSUM_KEY=your_checksum_key_here

# URL frontend hiển thị sau thanh toán (phải khớp route React)
PAYOS_RETURN_URL=http://localhost:8002/billing/payment-result
PAYOS_CANCEL_URL=http://localhost:8002/billing/payment-result?cancelled=1
```

> Lấy 3 key trên tại: **[business.payos.vn](https://business.payos.vn)** → Nhà phát triển → Thông tin tích hợp

Tham chiếu `app/core/config.py`:

```python
payos_client_id: str = ""
payos_api_key: str = ""
payos_checksum_key: str = ""
payos_return_url: str = "http://localhost:8002/billing/return"
payos_cancel_url: str = "http://localhost:8002/billing/cancel"
```

---

## 4. Database migration

### Migration file

**`migrations/versions/0006_payment_orders.py`**

- Revision: `0006`
- Down revision: `0005`
- Tạo bảng `payment_orders`

### Lệnh SQL tạo bảng trực tiếp (dùng khi chạy trong Docker)

```sql
CREATE TABLE payment_orders (
    id          UUID PRIMARY KEY,
    order_code  BIGINT NOT NULL UNIQUE,
    customer_id UUID NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    plan_id     UUID NOT NULL REFERENCES pricing_plans(id) ON DELETE CASCADE,
    amount      INTEGER NOT NULL,
    months      INTEGER NOT NULL DEFAULT 1,
    status      VARCHAR(20) NOT NULL DEFAULT 'pending',
    payos_payment_link_id VARCHAR(64),
    checkout_url TEXT,
    qr_code      TEXT,
    created_at  TIMESTAMPTZ DEFAULT now(),
    paid_at     TIMESTAMPTZ,
    expires_at  TIMESTAMPTZ
);

CREATE INDEX ix_payment_orders_order_code  ON payment_orders(order_code);
CREATE INDEX ix_payment_orders_customer_id ON payment_orders(customer_id);

-- Cập nhật alembic version
UPDATE alembic_version SET version_num = '0006';
```

Chạy trực tiếp qua container postgres:

```bash
docker exec -i aichatbot-postgres psql -U aichatbot_user -d aichatbot_db -c "
CREATE TABLE payment_orders (
    id UUID PRIMARY KEY,
    order_code BIGINT NOT NULL UNIQUE,
    customer_id UUID NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    plan_id UUID NOT NULL REFERENCES pricing_plans(id) ON DELETE CASCADE,
    amount INTEGER NOT NULL,
    months INTEGER NOT NULL DEFAULT 1,
    status VARCHAR(20) NOT NULL DEFAULT 'pending',
    payos_payment_link_id VARCHAR(64),
    checkout_url TEXT,
    qr_code TEXT,
    created_at TIMESTAMPTZ DEFAULT now(),
    paid_at TIMESTAMPTZ,
    expires_at TIMESTAMPTZ
);
CREATE INDEX ix_payment_orders_order_code ON payment_orders(order_code);
CREATE INDEX ix_payment_orders_customer_id ON payment_orders(customer_id);
UPDATE alembic_version SET version_num = '0006';
"
```

### SQLAlchemy model (`app/core/models.py`)

```python
class PaymentOrder(Base):
    __tablename__ = "payment_orders"
    id: Mapped[uuid.UUID]         = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_code: Mapped[int]       = mapped_column(BigInteger, unique=True, nullable=False, index=True)
    customer_id: Mapped[uuid.UUID]= mapped_column(ForeignKey("customers.id", ondelete="CASCADE"), nullable=False, index=True)
    plan_id: Mapped[uuid.UUID]    = mapped_column(ForeignKey("pricing_plans.id", ondelete="CASCADE"), nullable=False)
    amount: Mapped[int]           = mapped_column(nullable=False)
    months: Mapped[int]           = mapped_column(default=1, nullable=False)
    status: Mapped[str]           = mapped_column(String(20), default="pending", nullable=False)
    payos_payment_link_id: Mapped[str | None] = mapped_column(String(64))
    checkout_url: Mapped[str | None]          = mapped_column(Text)
    qr_code: Mapped[str | None]               = mapped_column(Text)
    created_at: Mapped[datetime]  = mapped_column(DateTime(timezone=True), server_default=func.now())
    paid_at: Mapped[datetime | None]   = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None]= mapped_column(DateTime(timezone=True))
    customer: Mapped["Customer"]   = relationship()
    plan: Mapped["PricingPlan"]    = relationship()
```

---

## 5. Backend — files thay đổi

### `app/core/payos_service.py` _(mới)_

Service gọi PayOS REST API:

| Hàm | Mô tả |
|-----|-------|
| `generate_order_code()` | Tạo order_code ngẫu nhiên 13 chữ số (timestamp + random) |
| `create_payment_link(...)` | POST `/v2/payment-requests` → trả `checkoutUrl`, `qrCode`, `paymentLinkId` |
| `get_payment_info(order_code)` | GET `/v2/payment-requests/{order_code}` |
| `cancel_payment_link(payment_link_id)` | POST `/v2/payment-requests/{id}/cancel` |
| `verify_webhook_signature(data, sig)` | HMAC-SHA256 xác thực chữ ký webhook |

**Cơ chế ký (checksum):**
```
payload = sort(keys) → "amount=X&cancelUrl=Y&description=Z&..."
signature = HMAC-SHA256(checksum_key, payload)
```

Fields dùng khi tạo link: `amount`, `cancelUrl`, `description`, `orderCode`, `returnUrl`

Fields dùng khi xác thực webhook: `amount`, `description`, `orderCode`, `reference`, `transactionDateTime`, `paymentLinkId`, `code`, `desc`, `counterAccountBankId`, `counterAccountBankName`, `counterAccountName`, `counterAccountNumber`, `virtualAccountName`, `virtualAccountNumber`, `currency`, `accountNumber`

---

### `app/admin/routes/billing.py` _(sửa)_

Giữ nguyên 2 endpoint cũ, thêm 3 endpoint mới:

| Method | Path | Auth | Mô tả |
|--------|------|------|-------|
| GET | `/billing/plans` | JWT | Lấy danh sách gói active |
| GET | `/billing/me` | JWT | Thông tin billing + hoá đơn của khách |
| POST | `/billing/checkout` | JWT | Tạo đơn thanh toán PayOS |
| GET | `/billing/payment/{order_code}` | JWT | Polling trạng thái đơn |
| POST | `/billing/payos/webhook` | _(không)_ | Nhận webhook từ PayOS |

**Webhook endpoint** nhận `Request` raw (không parse Pydantic trực tiếp) để tránh 422:
```python
raw = await request.body()
logger.info("PayOS webhook raw: %s", raw.decode())
try:
    body = PayosWebhookIn.model_validate(json.loads(raw))
except Exception as exc:
    logger.error("parse error: %s", exc)
    return {"success": True}   # luôn trả 200
```

---

### `app/shared_schemas.py` _(sửa — thêm cuối file)_

```python
class CheckoutIn(BaseModel):
    plan_id: uuid.UUID
    months: int = Field(default=1, ge=1, le=12)

class CheckoutOut(BaseModel):
    order_code: int
    checkout_url: str
    qr_code: str
    amount: int
    plan_name: str
    expires_in_seconds: int = 900

class PaymentStatusOut(BaseModel):
    order_code: int
    status: str          # pending | paid | cancelled | expired
    plan_name: str | None = None
    plan_expires_at: datetime | None = None

class PayosWebhookData(BaseModel):
    orderCode: int
    amount: int
    description: str
    reference: str | None = None
    transactionDateTime: str | None = None
    paymentLinkId: str | None = None
    code: str | None = None
    desc: str | None = None
    counterAccountBankId: str | None = None
    counterAccountBankName: str | None = None
    counterAccountName: str | None = None
    counterAccountNumber: str | None = None
    virtualAccountName: str | None = None
    virtualAccountNumber: str | None = None
    currency: str = "VND"
    accountNumber: str | None = None

class PayosWebhookIn(BaseModel):
    code: str
    desc: str
    success: bool
    data: PayosWebhookData
    signature: str
```

---

### `app/admin/main.py` _(sửa)_

Thêm `Cache-Control: no-cache` cho `index.html` trong `SPAStaticFiles` để tránh browser cache gây lỗi 404 JS sau khi rebuild:

```python
if path in ("", "/", "index.html") or not path.startswith("assets/"):
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    response.headers["Pragma"] = "no-cache"
```

---

## 6. Frontend — files thay đổi

### Files mới

| File | Mô tả |
|------|-------|
| `admin-web/src/components/PaymentModal.tsx` | Modal hiển thị QR code, countdown, polling trạng thái |
| `admin-web/src/pages/PaymentResult.tsx` | Trang `/billing/payment-result` — hiện kết quả sau redirect từ PayOS |
| `admin-web/src/pages/PaymentReturn.tsx` | Trang `/billing/return` — redirect về /pricing sau 5s |
| `admin-web/src/pages/PaymentCancel.tsx` | Trang `/billing/cancel` — redirect về /pricing sau 5s |

### Files sửa

**`admin-web/src/api/types.ts`** — thêm 2 interface:
```typescript
export interface CheckoutOut {
  order_code: number;
  checkout_url: string;
  qr_code: string;
  amount: number;
  plan_name: string;
  expires_in_seconds: number;
}
export interface PaymentStatusOut {
  order_code: number;
  status: "pending" | "paid" | "cancelled" | "expired";
  plan_name?: string | null;
  plan_expires_at?: string | null;
}
```

**`admin-web/src/pages/Pricing.tsx`** — thay thế "coming soon" modal bằng checkout flow thực tế:
- `handleUpgrade()` → gọi `POST /billing/checkout` → mở `PaymentModal`
- `handlePaid()` → refresh billing info + thông báo thành công

**`admin-web/src/App.tsx`** — thêm 3 route trong `RequireAuth`:
```tsx
<Route path="/billing/return"         element={<PaymentReturn />} />
<Route path="/billing/cancel"         element={<PaymentCancel />} />
<Route path="/billing/payment-result" element={<PaymentResult />} />
```

### PaymentModal — chi tiết

- QR code render qua `api.qrserver.com` với `data=` là chuỗi QR từ PayOS
- Countdown 15 phút, chuyển màu đỏ khi còn < 60 giây
- Polling `GET /billing/payment/{order_code}` mỗi **3 giây**
- Khi `status === "paid"`: hiện màn hình thành công → sau 1.5s tự gọi `onPaid()`
- Khi `status === "expired"` hoặc `"cancelled"`: hiện màn hình lỗi, cho đóng modal

---

## 7. API endpoints

### POST `/billing/checkout`

**Request:**
```json
{
  "plan_id": "uuid",
  "months": 1
}
```

**Response 200:**
```json
{
  "order_code": 1234567890123,
  "checkout_url": "https://pay.payos.vn/web/...",
  "qr_code": "00020101...",
  "amount": 299000,
  "plan_name": "Pro",
  "expires_in_seconds": 900
}
```

**Lỗi có thể xảy ra:**
- `404` — plan_id không tồn tại hoặc không active
- `400` — gói miễn phí không cần thanh toán
- `502` — PayOS API trả lỗi (credentials sai, amount không hợp lệ...)

---

### GET `/billing/payment/{order_code}`

**Response 200:**
```json
{
  "order_code": 1234567890123,
  "status": "paid",
  "plan_name": "Pro",
  "plan_expires_at": "2026-07-09T10:00:00Z"
}
```

Trạng thái: `pending` | `paid` | `cancelled` | `expired`

---

### POST `/billing/payos/webhook`

Không yêu cầu auth. PayOS gọi khi có giao dịch.

**Request body (từ PayOS):**
```json
{
  "code": "00",
  "desc": "Thành công",
  "success": true,
  "data": {
    "orderCode": 1234567890123,
    "amount": 299000,
    "description": "Goi pro x1th",
    "accountNumber": "...",
    "reference": "TF230204212323",
    "transactionDateTime": "2026-06-09 10:00:00",
    "paymentLinkId": "abc123...",
    "code": "00",
    "desc": "Thành công",
    "currency": "VND"
  },
  "signature": "hmac_sha256_hex..."
}
```

**Response luôn là 200:**
```json
{"success": true}
```

---

## 8. Cài đặt Webhook trên PayOS Dashboard

### Local development (dùng ngrok)

**Bước 1:** Chạy ngrok tunnel:
```bash
ngrok http 8002
```

Output: `Forwarding https://xxxx.ngrok-free.app -> http://localhost:8002`

**Bước 2:** Kiểm tra ngrok đang chạy:
```bash
curl http://localhost:4040/api/tunnels
```

**Bước 3:** Vào [business.payos.vn](https://business.payos.vn):
1. Chọn merchant đúng với `PAYOS_CLIENT_ID`
2. Menu **Nhà phát triển** → **Cài đặt webhook**
3. Điền URL: `https://xxxx.ngrok-free.app/billing/payos/webhook`
4. Bấm **Lưu** → **Kiểm tra**

**Bước 4:** Xem log xác nhận:
```bash
docker logs aichatbot-admin -f --tail 20
```

Kết quả mong đợi:
```
INFO app.admin.routes.billing: PayOS webhook raw: {"code":"00","desc":...}
INFO: POST /billing/payos/webhook HTTP/1.1" 200 OK
```

> **Lưu ý:** Ngrok free plan đổi URL mỗi lần restart → cần cập nhật lại URL trên dashboard.

### Production

```
PAYOS_RETURN_URL=https://yourdomain.com/billing/payment-result
PAYOS_CANCEL_URL=https://yourdomain.com/billing/payment-result?cancelled=1
```

Webhook URL trên PayOS Dashboard: `https://yourdomain.com/billing/payos/webhook`

---

## 9. Chạy migration trong Docker

### Vấn đề

`alembic upgrade head` từ trong container `aichatbot-admin` thất bại vì `DATABASE_URL` dùng `127.0.0.1` (loopback của container, không phải postgres container).

### Giải pháp: `run_migration.sh`

File `run_migration.sh` (đã có trong image):
```sh
#!/bin/sh
ORIG_URL=$(python -c "from app.core.config import settings; print(settings.database_url)")
FIXED_URL=$(echo "$ORIG_URL" | sed 's|@127\.0\.0\.1:|@host.docker.internal:|')
export DATABASE_URL="$FIXED_URL"
echo "Running alembic with: $DATABASE_URL"
alembic "$@"
```

**Cách dùng:**
```bash
# Upgrade lên latest
docker exec aichatbot-admin bash run_migration.sh upgrade head

# Kiểm tra version hiện tại
docker exec aichatbot-admin bash run_migration.sh current

# Downgrade
docker exec aichatbot-admin bash run_migration.sh downgrade 0005
```

---

## 10. Lưu ý triển khai production

| Hạng mục | Cần làm |
|----------|---------|
| Credentials | Điền đủ `PAYOS_CLIENT_ID`, `PAYOS_API_KEY`, `PAYOS_CHECKSUM_KEY` vào `.env` |
| Return/Cancel URL | Cập nhật thành domain thật trong `.env` |
| Webhook URL | Cập nhật trên PayOS Dashboard thành `https://yourdomain.com/billing/payos/webhook` |
| HTTPS | Webhook bắt buộc HTTPS (PayOS không gửi đến HTTP endpoint trên production) |
| Migration | Chạy `run_migration.sh upgrade head` sau khi deploy |
| Gia hạn | Logic tự động: nếu còn hạn → cộng thêm; nếu hết hạn → bắt đầu từ hôm nay |

---

## 11. Xử lý sự cố

### 422 Unprocessable Entity trên `/billing/payos/webhook`

**Nguyên nhân:** Payload test của PayOS không khớp schema Pydantic.

**Fix đã áp dụng:** Endpoint nhận `Request` raw, parse thủ công, luôn trả 200.

---

### 500 trên `POST /billing/checkout`

**Nguyên nhân:** Bảng `payment_orders` chưa tồn tại (migration chưa chạy).

**Fix:** Chạy SQL tạo bảng trực tiếp qua postgres container (xem [mục 4](#4-database-migration)).

---

### 404 trên `localhost:8002` (JS file not found)

**Nguyên nhân:** Browser cache `index.html` cũ sau rebuild (hash JS thay đổi).

**Fix:** Thêm `Cache-Control: no-cache` cho `index.html` trong `SPAStaticFiles`.

---

### Alembic không chạy được trong container

**Nguyên nhân:** `127.0.0.1` trong `DATABASE_URL` = loopback của container, không phải postgres.

**Fix:** Dùng `run_migration.sh` thay thế `@127.0.0.1:` → `@host.docker.internal:`.

---

### Webhook URL không hoạt động (error code: null trên dashboard)

**Kiểm tra:**
1. Ngrok có đang chạy không: `curl http://localhost:4040/api/tunnels`
2. URL trên dashboard có đúng ngrok URL + path `/billing/payos/webhook` không
3. Container admin có đang chạy không: `docker ps`
4. Log: `docker logs aichatbot-admin -f --tail 20`
