# Hướng dẫn viết Adapter tích hợp (cho intern)

Tài liệu này để **3 bạn làm 3 adapter song song (KiotViet / Sapo / Shopify) mà không
đụng nhau**. Đọc hết trước khi code.

---

## 1. Nguyên tắc vàng

1. **Mỗi người sở hữu đúng 1 thư mục** `app/integrations/providers/<key>/`. Chỉ sửa
   trong đó.
2. **KHÔNG sửa bất kỳ file lõi nào** (xem §2). Cần đổi lõi → tạo issue, lead làm.
3. **KHÔNG sửa thư mục của người khác.** Mọi thứ bạn cần đã nằm trong thư mục bạn.
4. **Không phải sửa `providers/__init__.py`** — adapter được nạp tự động. Đây là lý do
   3 người không bị xung đột file.

---

## 2. Cấu trúc & quyền sở hữu

| Đường dẫn | Ai sửa | Ghi chú |
|---|---|---|
| `providers/kiotviet/` | Intern A | Adapter KiotViet (trọn thư mục) |
| `providers/sapo/` | Intern B | Adapter Sapo |
| `providers/shopify/` | Intern C | Adapter Shopify |
| `providers/_template/` | Lead | Bản mẫu để copy — không sửa |
| `base.py`, `registry.py`, `service.py`, `schemas.py`, `sync.py`, `tools.py`, `seed.py`, `devcheck.py`, `providers/__init__.py`, `providers/own_crm.py` | **Lead** | Lõi — KHÔNG đụng |

`.github/CODEOWNERS` ép quy tắc này khi review PR.

Một thư mục adapter gồm:
```
providers/<key>/
  __init__.py        # import .connector (giữ nguyên)
  connector.py       # lớp Connector — phần chính
  mapper.py          # map JSON hệ thống -> canonical
  tests/test_adapter.py
  README.md
```

---

## 3. Bắt đầu

KiotViet/Sapo/Shopify đã có sẵn thư mục khung. Nếu làm hệ thống MỚI: copy cả
`providers/_template/` thành `providers/<key>/`, đổi `_template` → `<key>` trong các
import, đặt `key`/`display_name`/`capabilities`/`config_schema`.

---

## 4. Hợp đồng adapter (interface `Connector`)

Phải cài 5 method (+ `ensure_token` nếu OAuth). **Mọi method trả về canonical model**,
không trả JSON thô:

| Method | Trả về | Ghi chú |
|---|---|---|
| `test_connection()` | `bool` | Gọi 1 endpoint nhẹ, `True` nếu OK |
| `search_products(q, …, page, page_size)` | `ProductPage` | Danh sách `Product` + phân trang |
| `check_inventory(sku)` | `InventoryItem` | Tồn real-time theo SKU |
| `lookup_order(order_code, phone)` | `OrderInfo` | Không khớp → `raise OrderNotFound` |
| `sync_products(since)` | async generator `Product` | `yield` từng sản phẩm (phân trang) |
| `ensure_token()` | `None` | OAuth: refresh token; api_key: để trống |

Metadata bắt buộc đặt trên lớp: `key` (== tên thư mục), `display_name`, `auth_type`,
`capabilities`, `config_schema.fields`.

`capabilities` chỉ dùng trong: `products`, `inventory`, `orders`, `realtime_stock`.
Chỉ khai cái bạn THỰC SỰ làm — router sẽ tôn trọng (thiếu thì bot degrade, không lỗi).

---

## 5. Quy tắc mapping (mapper.py)

- Map **field hệ thống → canonical** (`Product` / `InventoryItem` / `OrderInfo`). Không
  để rò field gốc ra ngoài.
- **Tiền:** số nguyên VND. **Thời gian:** parse về `datetime` (ISO 8601).
- `Product`: tối thiểu `sku`, `name`; nên có `description`, `usage`, `price`, `updated_at`.
- Viết hàm map thuần (input dict → canonical) để **test bằng JSON mẫu** dễ dàng.

---

## 6. Auth

- **api_key:** đặt header trong `__init__`, `ensure_token()` để trống. (Shopify, Sapo)
- **OAuth2:** `secret` là JSON `{client_id, client_secret}` hoặc `{access_token,
  refresh_token}`. Cài `ensure_token()`: lấy/refresh access_token, lưu `self._token`;
  gọi `ensure_token()` ở đầu mỗi request cần token. (KiotViet)
- **Bảo mật:** không log token/secret. Không hardcode khoá. Tôn trọng rate-limit (nếu
  429 → nghỉ theo `Retry-After`).

---

## 7. Lỗi & độ bền

- Hệ thống trả 4xx/5xx hoặc mạng lỗi → `raise ConnectorError(msg, status, body)`.
- Tra đơn không khớp mã+SĐT → `raise OrderNotFound(...)` (KHÔNG raise lỗi khác).
- Không nuốt lỗi im lặng; cũng không để exception lạ lọt ra (bọc về `ConnectorError`).
- HTTP client: dùng `self._client` (đã set `transport=self._transport` cho test). Nhớ
  `aclose()`.

---

## 8. Kiểm thử (bắt buộc trước khi mở PR)

```bash
# 1) Kiểm tra tĩnh (metadata, capabilities, khởi tạo) + live smoke nếu có sandbox:
python -m app.integrations.devcheck <key>

# Live smoke (tuỳ chọn) — set biến môi trường rồi chạy lại lệnh trên:
export KIOTVIET_BASE_URL=...  KIOTVIET_SECRET='{"client_id":"...","client_secret":"..."}'
export KIOTVIET_SKU=SP001  KIOTVIET_ORDER=ABC123  KIOTVIET_PHONE=09xx

# 2) Unit test mapper + connector (httpx.MockTransport — không gọi mạng thật):
python app/integrations/providers/<key>/tests/test_adapter.py
```

Viết test mapper với JSON mẫu thật của hệ thống; viết ít nhất 1 test connector dùng
`MockTransport` cho `check_inventory` và `lookup_order`.

---

## 9. Definition of Done (checklist trước khi merge)

- [ ] Đủ 5 method + `ensure_token` (nếu OAuth), trả canonical đúng.
- [ ] `capabilities` khai đúng cái đã làm.
- [ ] `config_schema.fields` đủ để tenant nhập kết nối.
- [ ] `python -m app.integrations.devcheck <key>` xanh (tĩnh) + live smoke chạy với sandbox.
- [ ] Có test mapper + test connector (MockTransport) pass.
- [ ] `lookup_order` không khớp → `OrderNotFound`; lỗi hệ thống → `ConnectorError`.
- [ ] Đã **bỏ comment `@register`** và `import register`.
- [ ] Chỉ thay đổi file trong thư mục của mình (git diff sạch ngoài thư mục).

---

## 10. Quy trình Git

- Nhánh riêng mỗi người: `feat/adapter-kiotviet`, `feat/adapter-sapo`, `feat/adapter-shopify`.
- **1 adapter = 1 PR.** PR chỉ đụng thư mục của bạn (CODEOWNERS sẽ chặn nếu lệch).
- Rebase thường xuyên theo nhánh chính để khỏi lệch xa. Vì mỗi người 1 thư mục nên gần
  như **không có merge conflict**.
- PR phải xanh checklist §9 + có lead review.

---

## 11. Khi cần đổi lõi (base/schemas/registry…)

Đừng tự sửa. Tạo issue mô tả nhu cầu (vd "OrderInfo cần thêm field địa chỉ") → lead cập
nhật lõi cho cả 3 người dùng chung. Việc này giữ canonical model nhất quán.

---

## 12. Gợi ý nhanh theo hệ thống

| Hệ thống | Auth | Lưu ý chính |
|---|---|---|
| KiotViet | OAuth2 client_credentials + header `Retailer` | Token ~24h, tồn = `onHand` theo chi nhánh |
| Sapo | Basic Auth `api_key:secret` | Shape API giống Shopify; tồn = `variant.inventory_quantity` |
| Shopify | Header `X-Shopify-Access-Token` | Tra đơn theo mã + **email** (không phải SĐT) |

Chi tiết auth/endpoint xem README trong từng thư mục adapter.
