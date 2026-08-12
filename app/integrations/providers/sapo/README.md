# Tích hợp Sapo Adapter

Quá trình tích hợp adapter kết nối với hệ thống **Sapo** đã được hoàn thiện theo
kiến trúc Adapter Pattern hiện có của dự án, tương tự provider KiotViet.

Adapter tuân thủ interface `Connector`, chuẩn hóa dữ liệu Sapo về canonical
schemas và tương thích với các luồng kết nối CRM, đồng bộ Knowledge Base, tra tồn
kho và tra đơn hàng hiện tại.

## Các thay đổi đã thực hiện

### 1. Thành phần cấu trúc

Tất cả file triển khai nằm trong:

```text
app/integrations/providers/sapo/
```

#### `connector.py`

Triển khai lớp `SapoConnector` với các chức năng:

- **Auth**: HTTP Basic Auth bằng `api_key:api_secret`.
- **Config**: yêu cầu URL cửa hàng, API key và API secret từ tenant.
- **Test Connection**: gọi endpoint sản phẩm với `limit=1`.
- **Search Products**: tìm sản phẩm theo SKU, code, tên và danh mục.
- **Check Inventory**: tìm variant theo SKU và đọc dữ liệu tồn kho.
- **Lookup Order**: tra mã đơn và đối chiếu số điện thoại trước khi trả thông tin.
- **Sync Products**: phân trang và phát lần lượt từng canonical `Product`.
- **Retry**: xử lý rate limit và lỗi server tạm thời.
- **Registry**: đăng ký provider bằng `@register`.

#### `mapper.py`

Chuyển JSON thô của Sapo thành:

- `Product`
- `InventoryItem`
- `OrderInfo`

Mapper không gọi HTTP và không để schema riêng của Sapo lọt ra tầng chatbot.

#### `tests/test_adapter.py`

Bộ kiểm thử sử dụng `httpx.MockTransport`, không gọi API thật.

Các nhóm test bao gồm:

- Auth và kiểm tra credential.
- Chuẩn hóa URL cửa hàng.
- Retry và xử lý lỗi HTTP.
- Mapping product, variant, inventory và order.
- Tìm kiếm sản phẩm qua nhiều trang.
- Chuẩn hóa tiếng Việt có dấu/không dấu.
- Ranking và loại bỏ kết quả trùng.
- Tra tồn kho và tra đơn an toàn.
- Đồng bộ sản phẩm nhiều trang.
- Kiểm tra adapter trong registry.

#### `__init__.py`

Import module `connector` để cơ chế auto-discovery của provider package tải và
đăng ký `SapoConnector`.

## Cấu hình kết nối

Tenant cần cung cấp:

| Field | Mô tả |
|---|---|
| `base_url` | Domain hoặc URL cửa hàng Sapo |
| `api_key` | API key của ứng dụng riêng |
| `secret` | API secret của ứng dụng riêng |

Các dạng URL được chấp nhận:

```text
demo-shop.mysapo.net
https://demo-shop.mysapo.net
https://demo-shop.mysapo.net/admin
```

Adapter chuẩn hóa về:

```text
https://demo-shop.mysapo.net
```

Ví dụ credential giả:

```json
{
  "base_url": "https://demo-shop.mysapo.net",
  "api_key": "demo-api-key",
  "secret": "demo-api-secret"
}
```

Không sử dụng credential thật trong source code, test, README hoặc commit Git.

## Cơ chế xác thực

Sapo sử dụng HTTP Basic Auth:

```text
Authorization: Basic base64(api_key:api_secret)
```

Hai secret field được integration service đóng gói thành JSON:

```json
{
  "api_key": "...",
  "secret": "..."
}
```

Secret được mã hóa trước khi lưu vào `crm_connections` và chỉ được giải mã khi
dựng connector.

Adapter kiểm tra riêng các trường hợp:

- Thiếu URL cửa hàng.
- URL không thuộc `*.mysapo.net`.
- Thiếu API key.
- Thiếu API secret.
- Credential không phải JSON hợp lệ.

Thông báo lỗi không chứa API key hoặc API secret.

## Endpoint sử dụng

### Kiểm tra kết nối

```http
GET /admin/products.json?limit=1&page=1
```

Kết nối được xem là hợp lệ khi credential đúng và API trả dữ liệu thành công.

### Sản phẩm

```http
GET /admin/products.json?page={page}&limit={limit}
```

Khi đồng bộ tăng dần:

```http
GET /admin/products.json?updated_at_min={since}
```

### Đơn hàng

```http
GET /admin/orders.json?name={order_code}&limit=50
```

Adapter thử cả mã nguyên bản và biến thể có hoặc không có ký tự `#`.

## Tìm kiếm sản phẩm

`search_products()` hỗ trợ:

- SKU chính xác.
- Product code.
- Variant code.
- Tên sản phẩm.
- Tên variant.
- Category hoặc collection.
- Tiếng Việt có dấu và không dấu.

Ví dụ:

```text
Áo thun xanh       ↔ ao thun xanh
Điện thoại Samsung ↔ dien thoai samsung
Sữa rửa mặt        ↔ sua rua mat
```

Thứ tự xếp hạng:

1. SKU chính xác.
2. Tên chính xác sau chuẩn hóa.
3. Tên bắt đầu bằng query.
4. Tên chứa query.
5. Các token của query xuất hiện trong tên.

Khi có query hoặc category, adapter quét nhiều trang cho đến khi hết dữ liệu
hoặc đạt giới hạn 50 trang. Kết quả trùng được loại bỏ theo SKU hoặc tên
canonical.

Category hiện được lọc phía client từ dữ liệu:

```text
product_type
category
collection
```

## Mapping product và variant

Trên Sapo, một sản phẩm có thể có nhiều variant. Adapter trải phẳng mỗi variant
thành một canonical `Product`.

Tên canonical có dạng:

```text
<Tên sản phẩm> - <Tên variant>
```

Ví dụ:

```text
Máy in hóa đơn - 76mm / to
```

Quy tắc chọn SKU:

```text
variant.sku
→ variant.code
→ product.code
→ product.sku
→ variant.id
→ product.id
```

Mapping chính:

| Canonical | Dữ liệu Sapo |
|---|---|
| `sku` | SKU/code/ID theo thứ tự ưu tiên |
| `name` | Tên product và variant |
| `description` | `description` hoặc `body_html` |
| `price` | Giá variant, fallback giá product |
| `currency` | Currency, mặc định `VND` |
| `category` | Product type/category/collection |
| `image_url` | Ảnh đầu tiên |
| `updated_at` | Ngày cập nhật variant hoặc product |

## Kiểm tra tồn kho

`check_inventory(sku)` tìm đúng variant theo SKU.

Shape thường dùng:

```json
{
  "sku": "SP001",
  "inventory_quantity": 12
}
```

Mapper cũng hỗ trợ payload tồn theo nhiều kho:

```json
{
  "sku": "SP001",
  "inventories": [
    {"branchName": "Chi nhánh 1", "onHand": 3},
    {"branchName": "Chi nhánh 2", "onHand": 5}
  ]
}
```

Quy tắc:

- Một kho: trả số lượng và tên kho.
- Nhiều kho: cộng tổng số lượng.
- Tồn âm: chuẩn hóa về `0`.
- Không tìm thấy SKU: raise `ConnectorError`.
- Không trả dữ liệu tồn giả.

Canonical `InventoryItem` hiện không có danh sách chi tiết nhiều kho, vì vậy khi
có nhiều kho adapter chỉ trả tổng tồn.

## Tra đơn hàng an toàn

`lookup_order(order_code, phone)` yêu cầu đồng thời:

- Mã đơn hợp lệ.
- Số điện thoại có tối thiểu 9 chữ số.
- Điện thoại khớp 9 số cuối với dữ liệu đơn hàng.

Điện thoại được tìm từ:

```text
customer.phone
order.phone
shipping_address.phone
billing_address.phone
```

Nếu điện thoại không khớp hoặc quá ngắn, adapter không trả chi tiết đơn và dùng
thông báo chung:

```text
Không tìm thấy đơn hàng phù hợp với thông tin đã cung cấp.
```

Cách này không tiết lộ đơn có tồn tại hay không.

Thứ tự ưu tiên trạng thái:

1. `fulfillment_status` nếu có trạng thái giao hàng hữu ích.
2. `financial_status`.
3. `status`.
4. `unknown`.

Trạng thái được map về canonical:

```text
pending
confirmed
shipping
delivered
cancelled
unknown
```

## Đồng bộ sản phẩm

`sync_products(since)`:

- Tải tối đa 100 product mỗi trang.
- Map đầy đủ tất cả variant.
- Không chỉ lấy variant đầu tiên.
- Loại bỏ variant trùng.
- Dừng khi response rỗng.
- Dừng khi trang có ít hơn 100 product.
- Giới hạn tối đa 50 trang.
- Gửi `updated_at_min` khi có `since`.

Các canonical `Product` được tầng sync chung chuyển thành document
`source_type="crm_product"` trong Dify Knowledge Base.

## HTTP client và retry

Adapter sử dụng `httpx.AsyncClient` với timeout 15 giây.

Các status được retry:

```text
429
500
502
503
504
```

Retry tối đa 3 lần với exponential backoff. Nếu có header `Retry-After`, adapter
ưu tiên thời gian từ header.

Không retry:

```text
400
401
403
404
```

Network error tạm thời được retry. Response thành công nhưng JSON không hợp lệ
sẽ được bọc thành `ConnectorError`.

Client luôn được đóng bằng:

```python
await connector.aclose()
```

## Bảo mật

Adapter đảm bảo:

- Không hard-code credential.
- Không log API secret.
- Không đưa credential vào exception.
- Không trả response body lỗi có thể chứa PII.
- Không log số điện thoại, email hoặc địa chỉ đầy đủ.
- Tra đơn chỉ trả dữ liệu khi mã đơn và điện thoại cùng khớp.
- Test chỉ sử dụng credential giả.
- Secret được mã hóa trước khi lưu DB.

## Kết quả kiểm tra

### Unit test

```text
20/20 test Sapo đạt
```

Các test dùng `httpx.MockTransport`, không gọi mạng thật.

### Static validation

```powershell
python -m app.integrations.devcheck sapo
```

Kết quả:

```text
Metadata hợp lệ
Capabilities hợp lệ
Connector khởi tạo thành công
Registry nhận provider sapo
```

### Live validation

Đã kiểm tra thành công với một cửa hàng Sapo thử nghiệm:

- Xác thực API thành công.
- Đọc danh sách sản phẩm thành công.
- Map product và variant thành công.
- Tra tồn theo SKU thành công.
- Endpoint đơn hàng truy cập được.

Shop thử nghiệm không có đơn hàng tại thời điểm kiểm tra nên chưa xác minh đầy
đủ trường hợp tra đơn live với mã đơn và điện thoại thật.

## Cách chạy test

### Mock test

```powershell
python app/integrations/providers/sapo/tests/test_adapter.py
```

Hoặc:

```powershell
pytest app/integrations/providers/sapo/tests -q
```

### Static devcheck

```powershell
$env:PYTHONIOENCODING = "utf-8"
python -m app.integrations.devcheck sapo
```

### Live smoke test

```powershell
$env:SAPO_BASE_URL = "https://demo-shop.mysapo.net"
$env:SAPO_SECRET = '{"api_key":"...","secret":"..."}'
$env:SAPO_SKU = "SP001"
$env:SAPO_ORDER = "1001"
$env:SAPO_PHONE = "090..."
python -m app.integrations.devcheck sapo
```

Không commit credential hoặc biến môi trường chứa credential thật.

## Giới hạn hiện tại

- Canonical schemas chưa có customer model hoặc customer capability, nên adapter
  chưa hỗ trợ tìm kiếm/đồng bộ khách hàng.
- Category/collection được lọc client-side.
- `updated_at_min` đã được gửi khi sync có `since`, nhưng hành vi cần phụ thuộc
  phiên bản Sapo Admin API của cửa hàng.
- Canonical inventory chỉ trả tổng tồn và một tên kho.
- Tra đơn live chưa được xác minh với đơn thật tại shop thử nghiệm.
- Chất lượng câu trả lời tồn kho phụ thuộc vào dữ liệu nguồn trên Sapo.

## Kết luận

Adapter Sapo đã hoàn thiện các chức năng Phase 1:

- Kết nối và kiểm tra credential.
- Tìm kiếm sản phẩm.
- Mapping đầy đủ variant.
- Tra tồn kho realtime.
- Tra đơn an toàn.
- Đồng bộ sản phẩm vào Knowledge Base.
- Retry và xử lý lỗi API.
- Đăng ký provider trong registry.
- Tương thích với luồng CRM live hiện tại.

Adapter đáp ứng interface `Connector`, sử dụng canonical schemas chung và không
yêu cầu thay đổi provider KiotViet, Shopify, Own CRM hoặc các file lõi integration.
