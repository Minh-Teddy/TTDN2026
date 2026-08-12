# Adapter KiotViet

Chỉ làm việc trong thư mục này. Không sửa file ngoài `providers/kiotviet/`.

## Auth & cấu hình
- **OAuth2 client_credentials** → access_token (~24h, cache theo `client_id` ở module).
- **secret** (đã giải mã) = JSON `{"client_id": "...", "client_secret": "..."}`
- **config** = `{"retailer": "<ten_gian_hang>"}` (phần trước `.kiotviet.vn`)
- Mọi request kèm header `Authorization: Bearer <token>` + `Retailer: <ten_gian_hang>`.
- **Token URL:** `https://id.kiotviet.vn/connect/token` (đã verify chạy được — KHÁC `.com` trong tài liệu).
- **Base API:** `https://public.kiotapi.com`

## Endpoint dùng (đã verify dữ liệu thật)
- **Sản phẩm / tồn kho:** `GET /products?includeInventory=true` — tồn = tổng `inventories[].onHand`
  (v1 trả tổng toàn shop; 1 chi nhánh → ghi `branchName`). KiotViet không search theo tên ở
  server → có `q` thì kéo cửa sổ rộng rồi lọc theo từ ở client.
- **Tra đơn:** mã **DH** → `GET /orders/code/{code}?includeOrderDelivery=true`;
  mã **HD** → `GET /invoices/code/{code}?includeInvoiceDelivery=true` (mã lạ → thử cả hai).
  SĐT khách ở `(order|invoice)Delivery.contactNumber` (so khớp 9 số cuối); trạng thái hiển
  thị ưu tiên trạng thái **giao hàng** (`delivery.statusValue`).

## Mapping
Xem `mapper.py` (`map_product` / `map_inventory` / `map_order`) — test bằng JSON mẫu thật.

## Kiểm thử
```bash
python -m app.integrations.devcheck kiotviet               # tĩnh (metadata/capabilities)
python app/integrations/providers/kiotviet/tests/test_adapter.py   # mapper + connector (mock)
```
`@register` đã bật (devcheck tĩnh xanh). Checklist: [docs/HUONG_DAN_VIET_ADAPTER.md](../../../../docs/HUONG_DAN_VIET_ADAPTER.md) §DoD.
