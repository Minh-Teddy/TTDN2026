# HỢP ĐỒNG API — CRM ↔ Chatbot (v1)

> Tài liệu cho **team dev CRM**. Chatbot sẽ gọi các endpoint dưới đây để tư vấn khách.
> Làm **đúng** spec này thì phía chatbot **không phải sửa adapter** (đã code sẵn theo
> hợp đồng — `app/integrations/providers/own_crm.py`). Spec máy đọc: `crm_chatbot_api.openapi.yaml`.

**Phạm vi v1:** chỉ **đọc** (read-only) 3 module — Sản phẩm, Kho, Đơn hàng. Không
ghi/sửa dữ liệu. Đơn vị tiền: VND (số nguyên, không thập phân).

---

## 0. Quy ước chung

| Mục | Quy ước |
|---|---|
| Base path | `/api/chatbot` (đặt sau domain CRM của tenant, vd `https://crm.cuaban.vn`) |
| Method | Chỉ `GET` (v1) |
| Định dạng | JSON, UTF-8. `Content-Type: application/json` |
| Thời gian | ISO 8601 UTC, vd `2026-06-15T09:00:00Z` |
| Tiền | Số nguyên VND (vd `250000`), kèm `currency: "VND"` |
| Mã hoá | Bắt buộc HTTPS |

### 0.1 Xác thực

Mỗi **tenant** (chủ shop) có **một API key** do CRM cấp. Chatbot gửi key qua header:

```
Authorization: Bearer <API_KEY_CUA_TENANT>
```

- Key có scope **chỉ đọc 3 module**, gắn với đúng tenant đó (không thấy dữ liệu tenant khác).
- Key sai/thiếu → **401**. Key đúng nhưng không đủ quyền → **403**.
- CRM nên cho tenant tự xem/thu hồi key trong trang quản trị CRM.

### 0.2 Định dạng lỗi (mọi endpoint)

```json
{ "error": { "code": "invalid_api_key", "message": "Mô tả ngắn gọn" } }
```

| HTTP | code gợi ý | Khi nào |
|---|---|---|
| 400 | `invalid_params` | Thiếu/sai tham số bắt buộc |
| 401 | `invalid_api_key` | Thiếu/sai Bearer key |
| 403 | `forbidden` | Key không đủ quyền |
| 404 | `not_found` | Không có dữ liệu (xem riêng quy tắc tra đơn §3) |
| 429 | `rate_limited` | Vượt giới hạn (kèm header `Retry-After`) |
| 5xx | `server_error` | Lỗi nội bộ CRM |

### 0.3 Phân trang

Endpoint danh sách dùng `page` (bắt đầu **1**) + `page_size` (mặc định 50, **tối đa 200**).
Trả về `page`, `page_size`, `has_more` (còn trang sau hay không).

### 0.4 Rate limit (khuyến nghị)

Trả các header `X-RateLimit-Limit`, `X-RateLimit-Remaining`, và `Retry-After` khi 429.
Chatbot sẽ tự backoff. Gợi ý tối thiểu ~60 request/phút/tenant.

---

## 1. GET `/api/chatbot/products` — danh sách / tìm sản phẩm

Dùng để **đồng bộ sản phẩm vào KB** (chatbot kéo định kỳ) và tìm nhanh.

**Query params**

| Param | Kiểu | Bắt buộc | Mô tả |
|---|---|---|---|
| `q` | string | không | Từ khoá tìm theo tên/mô tả |
| `category` | string | không | Lọc theo danh mục |
| `updated_after` | ISO 8601 | không | Chỉ trả sản phẩm cập nhật **sau** mốc này (đồng bộ tăng tiến) |
| `page` | int | không | Mặc định 1 |
| `page_size` | int | không | Mặc định 50, tối đa 200 |

> **Quan trọng cho đồng bộ:** phải hỗ trợ `updated_after` + sắp xếp ổn định để chatbot
> chỉ kéo phần thay đổi. Mỗi sản phẩm phải có `updated_at` chính xác.

**Response 200**

```json
{
  "items": [
    {
      "sku": "SP001",
      "name": "Serum B5 phục hồi da",
      "description": "Serum cấp ẩm, làm dịu da kích ứng...",
      "usage": "Thoa 3-4 giọt sau toner, sáng và tối.",
      "price": 250000,
      "currency": "VND",
      "category": "skincare",
      "image_url": "https://crm.cuaban.vn/img/sp001.jpg",
      "updated_at": "2026-06-15T09:00:00Z"
    }
  ],
  "page": 1,
  "page_size": 50,
  "has_more": false
}
```

| Field item | Kiểu | Bắt buộc | Ghi chú |
|---|---|---|---|
| `sku` | string | ✅ | Mã định danh sản phẩm (duy nhất) |
| `name` | string | ✅ | Tên hiển thị |
| `description` | string\|null | nên có | Mô tả/công dụng — **nguồn chính để bot tư vấn** |
| `usage` | string\|null | nên có | Cách dùng |
| `price` | number\|null | nên có | VND, số nguyên |
| `currency` | string | không | Mặc định `"VND"` |
| `category` | string\|null | không | Danh mục |
| `image_url` | string\|null | không | Ảnh |
| `updated_at` | ISO 8601 | ✅ | Mốc cập nhật (cho đồng bộ tăng tiến) |

---

## 2. GET `/api/chatbot/inventory` — tồn kho real-time

Bot gọi **trực tiếp lúc trả lời** ("còn hàng không / còn mấy cái"). Cần phản ánh **số
liệu hiện tại**, không cache lâu phía CRM.

**Query params**

| Param | Kiểu | Bắt buộc | Mô tả |
|---|---|---|---|
| `sku` | string | ✅ | Mã sản phẩm cần kiểm tra |

**Response 200**

```json
{
  "sku": "SP001",
  "quantity": 12,
  "available": true,
  "warehouse": "HCM",
  "updated_at": "2026-06-16T03:10:00Z"
}
```

| Field | Kiểu | Bắt buộc | Ghi chú |
|---|---|---|---|
| `sku` | string | ✅ | |
| `quantity` | int | ✅ | Số lượng khả dụng (đã trừ giữ chỗ nếu có) |
| `available` | bool | ✅ | Còn bán hay không (nếu thiếu, bot suy ra `quantity > 0`) |
| `warehouse` | string\|null | không | Kho/chi nhánh |
| `updated_at` | ISO 8601 | không | |

`sku` không tồn tại → **404** `not_found`.

---

## 3. GET `/api/chatbot/orders/lookup` — tra cứu đơn (công khai, v1)

Cho khách tự tra trạng thái đơn. **v1 tra cứu công khai có kiểm soát:** chỉ trả khi
**`order_code` VÀ `phone` KHỚP cùng một đơn** (2 yếu tố yếu, chống dò).

**Query params**

| Param | Kiểu | Bắt buộc | Mô tả |
|---|---|---|---|
| `order_code` | string | ✅ | Mã đơn |
| `phone` | string | ✅ | SĐT đặt đơn — **phải khớp** với đơn |

**Response 200 (khớp)**

```json
{
  "order_code": "ABC123",
  "status": "shipping",
  "status_text": "Đang giao",
  "eta": "2026-06-18",
  "items_count": 3,
  "total": 540000,
  "currency": "VND",
  "auth_level": "public"
}
```

| Field | Kiểu | Bắt buộc | Ghi chú |
|---|---|---|---|
| `order_code` | string | ✅ | |
| `status` | string | ✅ | `pending` / `confirmed` / `shipping` / `delivered` / `cancelled`… |
| `status_text` | string\|null | nên có | Nhãn tiếng Việt để bot đọc tự nhiên |
| `eta` | string\|null | không | Dự kiến giao (ngày) |
| `items_count` | int\|null | không | Số mặt hàng |
| `total` | number\|null | không | Tổng tiền VND |
| `currency` | string | không | Mặc định `"VND"` |
| `auth_level` | string | ✅ | **Luôn `"public"` ở v1.** Để dành `"verified"` cho giai đoạn 2 (sau OTP) |

> **Quy tắc chống rò rỉ — bắt buộc:** mã đơn không tồn tại **HOẶC** SĐT không khớp →
> đều trả **404** `not_found` (cùng một phản hồi, **không** phân biệt để tránh dò mã).
> v1 **không** trả field cá nhân (địa chỉ đầy đủ, danh sách sản phẩm chi tiết, lịch sử).
> Các field đó chỉ mở khi `auth_level = "verified"` ở giai đoạn 2.

---

## 4. (Tuỳ chọn) Webhook `product-changed` — CRM gọi tới chatbot

Giúp đồng bộ sản phẩm **gần real-time** (thay vì chỉ kéo định kỳ). Khi sản phẩm
được tạo/sửa/xoá, CRM **POST** tới URL do chatbot cấp cho tenant:

```
POST {WEBHOOK_URL_CHATBOT_CAP}
Content-Type: application/json
X-Signature: sha256=<hex hmac của raw body, khoá = WEBHOOK_SECRET chatbot cấp>
```

```json
{
  "event": "product.updated",
  "sku": "SP001",
  "occurred_at": "2026-06-16T03:12:00Z"
}
```

- `event`: `product.created` | `product.updated` | `product.deleted`.
- Chatbot nhận tín hiệu rồi tự gọi lại `/products?updated_after=...` để lấy nội dung
  mới (payload chỉ cần báo "có thay đổi", **không** cần gửi toàn bộ dữ liệu).
- Ký HMAC-SHA256 trên raw body để chatbot xác thực nguồn. Chatbot trả `200` khi nhận OK.
- **Không bắt buộc cho v1** — nếu chưa làm, chatbot vẫn đồng bộ bằng cron + `updated_after`.

---

## 5. Checklist cho team CRM

- [ ] Cấp **API key per-tenant** (scope read 3 module), header `Authorization: Bearer`.
- [ ] `GET /api/chatbot/products` có `q`, `category`, `updated_after`, `page`,
      `page_size`; mỗi item có `sku` + `updated_at` chuẩn.
- [ ] `GET /api/chatbot/inventory?sku=` trả `quantity` + `available` real-time.
- [ ] `GET /api/chatbot/orders/lookup?order_code=&phone=` — **chỉ trả khi khớp cả 2**,
      lệch → 404; field `auth_level = "public"`.
- [ ] Lỗi theo §0.2; phân trang theo §0.3; rate-limit theo §0.4.
- [ ] (Tuỳ chọn) Webhook `product-changed` ký HMAC.
- [ ] Có tài khoản/sandbox để chatbot test trước khi go-live.
