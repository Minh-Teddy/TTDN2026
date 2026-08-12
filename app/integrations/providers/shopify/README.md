# Adapter Shopify — chủ sở hữu: **<intern C>**

Bạn chỉ làm việc trong thư mục này. Không sửa file ngoài `providers/shopify/`.

- **Auth:** header `X-Shopify-Access-Token` (đã set sẵn) · **secret:** access_token
- **base_url:** `https://<shop>.myshopify.com` · **API:** `/admin/api/2024-01/...`
- **Tra đơn:** Shopify dùng mã đơn + **email** (không phải SĐT). Quy ước: nhận email qua
  tham số `phone` của `lookup_order(order_code, phone)` — ghi rõ trong câu trả lời cho khách,
  và thống nhất với lead nếu cần đổi.

Việc cần làm: điền `connector.py` (5 method) và `mapper.py`.

```bash
python -m app.integrations.devcheck shopify
```
Khi xanh hết → bỏ comment `@register` và import `register`.

Checklist: [docs/HUONG_DAN_VIET_ADAPTER.md](../../../../docs/HUONG_DAN_VIET_ADAPTER.md) §"Definition of Done".
