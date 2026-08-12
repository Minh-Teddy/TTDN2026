# KẾ HOẠCH — Trợ lý KINH DOANH cho chủ shop (Analytics/BI trên CRM)

> Chủ shop đăng nhập admin-web, chat với một **Trợ lý kinh doanh** để hỏi số liệu &
> phân tích bán hàng (doanh thu, đơn, khách chi nhiều, bán chạy, sắp hết, sắp hết
> hạn…). Đây là luồng **owner-only**, tách hẳn với *Chatbot khách cuối* (xem
> `KE_HOACH_CHATBOT_KHACH_CUOI.md`). Tận dụng hạ tầng connector B1–B4 của
> `app/integrations/`; **số liệu kinh doanh TUYỆT ĐỐI không lộ cho khách cuối.**

**Phương án đã chốt (19/06/2026):**
- **Người dùng & kênh:** **Chủ shop, trong admin-web** (đã có React+AntD). Đăng nhập =
  biết `customer_id` → an toàn PII/bí mật kinh doanh.
- **Nguồn số liệu: HYBRID.** Câu *factual* (doanh thu/đơn/bán chạy/sắp hết/HSD) lấy từ
  **CRM**; câu *insight* (RFM/tiềm năng/xu hướng/sở thích) **mình tự tính** (đợt 2).
- **Phạm vi đợt 1: CHỈ TẦNG A (factual).** Tầng B (insight) để đợt 2.

**Trạng thái:** CHƯA code — bản thiết kế. Đụng lõi `app/integrations/` (thêm capability
`reports` + canonical model báo cáo) nên do **lead** làm; intern chỉ cài method trong
adapter của mình ở vòng 2.

---

## 1. Mục tiêu & nguyên tắc

1. **Owner-only, cô lập tuyệt đối.** `customer_id` lấy từ **phiên đăng nhập admin-web**,
   backend ký vào token gửi cho Dify tool — **không bao giờ nhận từ input LLM** (bám
   `KE_HOACH_TICH_HOP_CRM.md` §9.1).
2. **Chỉ đọc, không bịa.** Số liệu phải đến từ CRM (Tầng A) hoặc lớp analytics tính từ
   dữ liệu thật (Tầng B). Thiếu dữ liệu → nói thẳng chưa có, không suy đoán số.
3. **Tái dùng B1–B4.** Dùng lại interface `Connector`, registry, `crm_connections`,
   `build_connector`, `crypto.py`. Đợt này **chỉ mở rộng** hợp đồng (thêm method
   report), không làm lại.
4. **Capability-aware & degrade.** Provider khai `reports` mới có; thiếu khả năng (vd
   không có HSD) → trả "hệ thống chưa hỗ trợ", không lỗi.
5. **Dữ liệu của chủ shop là của chính họ.** Khác luồng khách cuối: ở đây chủ shop xem
   tên/SĐT khách của chính mình → **KHÔNG cần mask PII** (họ đã có dữ liệu này trong CRM).
6. **Không để LLM sinh SQL / chạm DB nguồn.** LLM chỉ chọn tool + diễn đạt số đã tổng hợp.

---

## 2. Ranh giới với luồng khách cuối

| | Trợ lý kinh doanh (file này) | Chatbot khách cuối |
|---|---|---|
| Người dùng | **Chủ shop** (đã đăng nhập) | Khách lạ trên Messenger |
| Kênh | admin-web | Fanpage/Zalo |
| Dữ liệu | Doanh thu, top khách, phân tích (nhạy cảm) | Sản phẩm/tồn/đơn công khai |
| Bản chất câu hỏi | Tổng hợp / phân tích | Tra cứu 1 điểm |
| PII | Chủ xem KH của chính mình (OK) | Không lộ PII |
| App Dify | **1 Agent dùng chung** (chỉ tool, không KB per-tenant) | app-per-tenant (RAG KB) |

> **Bất biến an toàn:** không một câu hỏi nào của khách cuối được chạm tới các tool/endpoint
> trong file này. Hai luồng dùng chung adapter nhưng tách hoàn toàn về định tuyến & xác thực.

---

## 3. Hai tầng câu hỏi

**Tầng A — factual (đợt 1, lấy từ CRM):**

| Câu hỏi của chủ shop | Tool / method | Ghi chú |
|---|---|---|
| Doanh thu hôm nay? | `sales_summary(today)` | revenue + order_count + AOV |
| Số đơn hôm nay? | `sales_summary(today).order_count` | |
| Khách chi tiêu nhiều nhất? | `top_customers(period, 10)` | tên/SĐT — chủ xem được |
| Sản phẩm bán chạy nhất? | `best_sellers(period, 10)` | |
| Mặt hàng **đang** xu hướng? | `best_sellers(7d)` + so kỳ trước | factual-nhẹ (so sánh kỳ) |
| Sản phẩm sắp hết cần nhập? | `low_stock(threshold)` | |
| Sản phẩm sắp hết hạn? | `expiring_products(within_days)` | chỉ provider có HSD/lô |

**Tầng B — insight (đợt 2, mình tự tính):** hạng khách hàng (RFM), khách tiềm năng,
"khách mới nổi", phân tích sở thích mua, "mặt hàng *tiềm năng* lên xu hướng" (dự báo).
Xem §9.

---

## 4. Kiến trúc tổng thể

```mermaid
flowchart TB
  U[Chu shop] --> FE[admin-web: trang Tro ly kinh doanh]
  FE -->|POST /api/assistant/chat + session| BE[Backend admin]
  BE -->|resolve customer_id tu session| BE
  BE -->|goi Agent + token KY scope customer_id| AG[Dify Agent: Tro ly kinh doanh - 1 app chung]
  AG -->|tool reports| BE2[Tool dispatcher /api/assistant/tools/*]
  BE2 -->|verify token ky, KHONG nhan customer_id tu LLM| INT[Integration layer]
  INT --> ADP[Adapter provider active]
  ADP -->|HTTP| CRM[KiotViet / Sapo / Shopify / Own CRM]
  AG -->|so lieu canonical| ANS[LLM dien dat tieng Viet]
```

**Vì sao 1 Agent dùng chung (không app-per-tenant):** trợ lý kinh doanh **không dùng KB
riêng của shop**, chỉ gọi tool báo cáo. Tenant được phân biệt bằng **token ký** backend
chèn, không bằng app riêng → đỡ phải provision app cho mỗi shop.

---

## 5. Mở rộng hợp đồng connector (Tầng A) — `app/integrations/`

Thêm vào `base.py`:

```python
class Capability:
    ...
    REPORTS = "reports"        # factual: doanh thu/đơn/bán chạy/tồn thấp/HSD
    INSIGHTS = "insights"      # (đợt 2) phái sinh: RFM/tiềm năng/xu hướng
```

Method mới trên `Connector` (chỉ provider khai `reports` mới cài; thiếu →
`CapabilityNotSupported` → bot degrade):

```python
async def sales_summary(self, period: Period) -> SalesSummary
async def top_customers(self, period: Period, limit: int = 10) -> list[CustomerSpend]
async def best_sellers(self, period: Period, limit: int = 10) -> list[ProductSales]
async def low_stock(self, threshold: int | None = None, limit: int = 20) -> list[RestockAlert]
async def expiring_products(self, within_days: int = 30, limit: int = 20) -> list[ExpiryAlert]
```

Canonical model mới (`schemas.py`):

```python
class Period(BaseModel):
    kind: str                       # today|yesterday|this_week|this_month|last_7d|custom
    from_date: date | None = None
    to_date: date | None = None

class SalesSummary(BaseModel):
    period: Period
    revenue: Decimal
    order_count: int
    aov: Decimal | None = None          # giá trị đơn trung bình
    compare_pct: float | None = None    # % so kỳ trước (nếu tính được)
    currency: str = "VND"

class CustomerSpend(BaseModel):
    name: str
    phone: str | None = None            # chủ xem KH của mình -> KHÔNG mask
    total: Decimal
    order_count: int

class ProductSales(BaseModel):
    sku: str
    name: str
    qty_sold: int
    revenue: Decimal

class RestockAlert(BaseModel):
    sku: str
    name: str
    quantity: int
    warehouse: str | None = None
    suggested_reorder: int | None = None

class ExpiryAlert(BaseModel):
    sku: str
    name: str
    expiry_date: date
    days_left: int
    quantity: int
    batch: str | None = None
```

> **Quan trọng — nơi cài đặt method báo cáo:** Own CRM expose endpoint báo cáo sẵn (§6) →
> adapter mỏng. KiotViet/Sapo/Shopify **không phải lúc nào cũng có "doanh thu hôm nay"
> dạng sẵn** → adapter **cộng dồn từ list-endpoint** (kéo đơn trong kỳ rồi sum). Đây là
> phần nặng nhất của Tầng A và là việc của intern sở hữu adapter (vòng 2).

---

## 6. Hợp đồng API phía CRM tự phát triển (Own CRM)

Mở rộng nhóm read-only ở `KE_HOACH_TICH_HOP_CRM.md` §7, xác thực service-to-service bằng
API key per-tenant, **scope chỉ đọc báo cáo tổng hợp**:

```
GET /api/chatbot/analytics/sales-summary?period=today
GET /api/chatbot/analytics/top-customers?period=this_month&limit=10
GET /api/chatbot/analytics/best-sellers?period=this_week&limit=10
GET /api/chatbot/analytics/low-stock?threshold=5&limit=20
GET /api/chatbot/analytics/expiring?within_days=30&limit=20
```

```jsonc
// GET /analytics/sales-summary?period=today
{ "period": {"kind":"today"}, "revenue": 12500000, "order_count": 23,
  "aov": 543478, "compare_pct": 8.2, "currency": "VND" }
// GET /analytics/top-customers?period=this_month&limit=3
{ "items": [ {"name":"Nguyễn A","phone":"09xx","total":4200000,"order_count":6}, ... ] }
// GET /analytics/best-sellers?period=this_week&limit=3
{ "items": [ {"sku":"SP001","name":"Serum B5","qty_sold":48,"revenue":12000000}, ... ] }
// GET /analytics/low-stock?threshold=5
{ "items": [ {"sku":"SP009","name":"Toner X","quantity":3,"warehouse":"HCM"}, ... ] }
// GET /analytics/expiring?within_days=30
{ "items": [ {"sku":"SP012","name":"Sữa Y","expiry_date":"2026-07-10","days_left":21,"quantity":8}, ... ] }
```

---

## 7. Kênh owner + bảo mật

```mermaid
sequenceDiagram
  participant U as Chu shop
  participant FE as admin-web
  participant BE as Backend
  participant AG as Dify Agent
  participant T as Tool dispatcher
  participant C as Provider API
  U->>FE: "Doanh thu hom nay?"
  FE->>BE: POST /api/assistant/chat (session JWT)
  BE->>BE: resolve customer_id tu session; tao token KY {customer_id, exp ngan}
  BE->>AG: chat + token ky (la bien he thong, KHONG cho LLM doc)
  AG->>T: goi tool sales_summary(period=today) kem token ky
  T->>T: verify chu ky -> lay customer_id (KHONG nhan tu LLM)
  T->>C: connection active -> sales_summary(today)
  C-->>T: {revenue, order_count}
  T-->>AG: SalesSummary canonical
  AG-->>U: "Hom nay 23 don, doanh thu 12,5tr, tang ~8% so hom qua a"
```

Nguyên tắc bảo mật:
1. `customer_id` **chỉ** từ token ký của backend; tool **không** nhận `customer_id` từ
   tham số LLM sinh ra.
2. Token ký **TTL ngắn** (vài phút), scope đúng 1 tenant + 1 phiên.
3. Phân quyền: chỉ role chủ shop/được uỷ quyền của tenant đó mới mở được trang trợ lý.
4. Secret CRM mã hoá Fernet, giải mã ngay trước khi gọi, không log.
5. Provider lỗi/timeout → trả "chưa lấy được số liệu, thử lại sau", không lộ lỗi kỹ thuật;
   set `crm_connections.status=error`.

---

## 8. Capability theo provider (Tầng A)

> Intern sở hữu adapter xác nhận field chính xác khi cài. Thiếu khả năng → khai thiếu
> trong `capabilities` → bot degrade.

| Năng lực | KiotViet | Sapo | Shopify | Cách lấy |
|---|---|---|---|---|
| Doanh thu / số đơn theo kỳ | ✅ | ✅ | ✅ | Endpoint báo cáo hoặc cộng dồn đơn |
| Top khách chi tiêu | ✅ | ✅ | ✅ | Group theo khách trên đơn |
| Sản phẩm bán chạy | ✅ | ✅ | ✅ | Group line-items |
| Tồn thấp cần nhập | ✅ onHand | ✅ | ✅ | List tồn < ngưỡng |
| Sắp hết hạn (HSD/lô) | ⚠️ vài ngành | ✗ | ✗ | Chỉ KiotViet; còn lại degrade |
| So sánh kỳ (compare_pct) | tuỳ | tuỳ | tuỳ | Gọi 2 kỳ rồi tính, hoặc bỏ trống |

**Câu degrade mẫu:** *"Hệ thống bán hàng của mình chưa hỗ trợ theo dõi hạn sử dụng nên
em chưa tổng hợp được phần này ạ."*

---

## 9. Tầng B — insight tự tính (đợt 2)

Vì đã chốt **insight tự tính**, đợt 2 dựng lớp analytics nhẹ:

- **Nguồn:** kéo đơn/khách/line-items lịch sử qua connector (hoặc endpoint dành riêng),
  lưu vào **bảng analytics tổng hợp per-tenant** + cache, worker refresh định kỳ.
- **Tính:**
  - **Hạng KH (RFM):** Recency/Frequency/Monetary → phân khúc (VIP/thân thiết/nguy cơ rời…).
  - **Khách tiềm năng / mới nổi:** tần suất & chi tiêu tăng nhanh kỳ gần vs kỳ trước.
  - **Sở thích mua:** category affinity từ line-items của từng khách.
  - **Mặt hàng sắp lên xu hướng:** gia tốc bán (velocity) tăng dần.
- **Capability `insights`** + method mới (`customer_segments`, `rising_customers`,
  `trending_up`…) trả canonical, LLM diễn đạt — **không để LLM tự suy từ dữ liệu thô**.

> **Lưu ý PII (đợt 2):** insight tự tính nghĩa là **kéo dữ liệu KH về DB mình** — đây là
> ngoại lệ so với nguyên tắc "không sở hữu dữ liệu". Ràng buộc: cô lập tenant tuyệt đối,
> lưu **dữ liệu phái sinh** (điểm/phân khúc) thay vì raw tối đa có thể, mã hoá tham chiếu
> nhạy cảm, có retention policy. Chốt chi tiết khi mở đợt 2.

---

## 10. Lộ trình triển khai

| Bước | Nội dung | Ai | Kết quả thấy được |
|---|---|---|---|
| **BA-1** | Hợp đồng `reports` + canonical báo cáo (base.py/schemas.py) | Lead | Adapter compile, `devcheck` xanh |
| **BA-3** | Own CRM expose `/analytics/*` | Team CRM | Có nguồn số thật (nhanh nhất, không phụ thuộc 3rd-party) |
| **BA-4** | Kênh owner `POST /api/assistant/chat` + token ký + tool dispatcher | BE | Backend resolve tenant an toàn |
| **BA-5** | App Dify Agent "Trợ lý kinh doanh" + khai 5 tool report | Lead | Agent chọn tool + diễn đạt |
| **BA-6** | Trang "Trợ lý kinh doanh" trong admin-web | FE | **Demo trên Own CRM**: doanh thu/đơn/top khách/bán chạy |
| **BA-2** | Cài method `reports` cho KiotViet/Sapo/Shopify (cộng dồn theo provider) | Intern (vòng 2) | Tenant 3rd-party dùng được |
| **(Đợt 2)** | Lớp analytics insight (Tầng B) + capability `insights` | — | RFM/tiềm năng/xu hướng/sở thích |

> Thứ tự ưu tiên: **BA-1 → BA-3 → BA-4/5/6 (demo Own CRM) → BA-2 (mở rộng 3rd-party)**.

---

## 11. Phụ thuộc & việc cần chuẩn bị

- 3 adapter (KiotViet/Sapo/Shopify) đã merge với các method B1–B4.
- Team CRM dựng `/api/chatbot/analytics/*` (Own CRM) trước để demo nhanh.
- App Dify Agent "Trợ lý kinh doanh" + API key cấu hình qua biến môi trường.
- Cơ chế **token ký** giữa backend ↔ Dify tool (HMAC/JWT TTL ngắn).
- Phân quyền role trong admin-web cho trang trợ lý.

---

## 12. Mở rộng tương lai

- **Cảnh báo chủ động (push):** sáng gửi tóm tắt doanh thu hôm qua / hàng sắp hết —
  dùng lại scheduler.
- **Biểu đồ:** trả kèm dữ liệu để FE render chart (doanh thu theo ngày, top SP).
- **Hỏi đa kỳ / so sánh tuỳ biến:** "so tháng này với tháng trước".
- **Multi-source:** Kho từ WMS, bán từ POS — route theo capability matrix.
