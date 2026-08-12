# KẾ HOẠCH — Tích hợp CRM / hệ thống nghiệp vụ (Connector Catalog)

> Biến chatbot thành **lớp AI khai thác dữ liệu** đứng trên các hệ thống nghiệp vụ
> (CRM/ERP/POS…) của nhiều bên, thay vì tự xây module quản lý sản phẩm/kho bên trong.
> Có một **module quản lý tích hợp**: dev viết adapter cho từng hệ thống, admin
> bật/tắt trong catalog, tenant chọn 1 hệ thống để kết nối. Giai đoạn 1 cho 3 module:
> **Sản phẩm, Khách hàng, Kho hàng**; provider đầu tiên là **CRM tự phát triển**, sau
> đó tới **KiotViet**…

**Phương án đã chốt (15/06/2026):**
Mô hình **Connector Catalog** — *dev code adapter mỗi provider, admin chỉ bật/tắt +
nhập secret nền tảng* · Ưu tiên **REST API** (DB chỉ dự phòng qua read-replica) ·
**Mỗi tenant 1 CRM active tại 1 thời điểm**, nhưng DB là *nhiều dòng + 1 active* (chừa
sẵn multi-source) · Module Khách/Đơn **giai đoạn đầu tra cứu công khai**, cờ
`auth_level` chừa chỗ cắm OTP · **Hybrid**: Sản phẩm đồng bộ vào KB, Kho & Đơn gọi
trực tiếp real-time.

**Trạng thái:** CHƯA code — bản thiết kế để team CRM và team chatbot bám theo.

---

## 1. Mục tiêu & nguyên tắc

1. **Hệ thống nguồn là system of record.** Chatbot không sở hữu dữ liệu; chỉ đọc và
   diễn đạt. Không có màn CRUD sản phẩm trong app.
2. **Connector Catalog.** Một module quản lý các hệ thống cho phép kết nối:
   - **Dev** viết adapter cho từng provider (mỗi provider auth/endpoint/phân trang/
     rate-limit khác nhau → bắt buộc code, không no-code được cho CRM bất kỳ).
   - **Admin** bật/tắt provider trong catalog + nhập secret nền tảng (vd OAuth app
     KiotViet) + duyệt.
   - **Tenant** chọn 1 provider, tự nhập credential, test, kết nối.
3. **Anti-Corruption Layer + canonical model.** AI chỉ biết canonical
   (`Product`/`InventoryItem`/`OrderInfo`); thêm provider = thêm adapter, không đụng AI.
4. **API-first.** CRM tự phát triển → dựng nhóm endpoint read-only riêng cho chatbot
   → adapter mỏng. DB chỉ dự phòng qua read-replica chỉ-đọc.
5. **Hybrid theo bản chất dữ liệu** (xem §5): tĩnh + ngữ nghĩa → KB; real-time → live.
6. **Capability-aware & degrade graceful.** Mỗi provider khai báo hỗ trợ module/khả
   năng nào; provider thiếu khả năng hoặc đang lỗi → bot vẫn trả lời bằng KB, không sập.
7. **An toàn mặc định.** Không PII trong KB; cô lập tenant tuyệt đối; không để LLM
   sinh SQL; secret mã hoá Fernet (`crypto.py`).
8. **Tận dụng hạ tầng có sẵn:** KB-per-tenant (Dify Dataset), `dify_dataset.py`, bảng
   `knowledge_documents` (cờ `source_type`), `crypto.py`, httpx async — KHÔNG làm lại.

**Phần phải build mới:** 2 bảng `integration_providers` + `crm_connections` · package
`app/integrations/` (interface `Connector` + registry + canonical + adapter Own CRM) ·
3 tool live · worker đồng bộ sản phẩm · admin UI catalog · tenant UI connect+test ·
nhóm API read-only phía CRM.

---

## 2. Kiến trúc tổng thể

```mermaid
flowchart TB
  subgraph Channels["Kenh chat"]
    FB[Facebook Messenger]
    ZL[Zalo OA]
  end
  subgraph Bot["Chatbot AI - Dify"]
    AG[Agent / Router intent]
    KB[(KB vector per-tenant)]
  end
  subgraph Integ["Lop tich hop ta xay - app/integrations"]
    TOOLS[Tool chuan: search_products / check_inventory / lookup_order]
    REG[(Provider registry + crm_connections)]
    ADP[Adapter cua provider dang ket noi]
    SYNC[Worker dong bo san pham]
  end
  subgraph CRM["He thong nguon - per tenant"]
    API[REST API read-only]
    DB[(DB nguon)]
  end
  FB --> AG
  ZL --> AG
  AG -->|RAG doc| KB
  AG -->|goi tool live| TOOLS
  TOOLS --> REG
  TOOLS --> ADP
  ADP -->|HTTP| API
  SYNC -->|keo dinh ky / webhook| API
  SYNC -->|upsert document| KB
  API --> DB
```

---

## 3. Module quản lý tích hợp (Connector Catalog)

### 3.1 Ba vai trò

```mermaid
flowchart TB
  subgraph DEV["Dev - code"]
    A[Adapter Own CRM]
    K[Adapter KiotViet]
    S[Adapter Sapo...]
  end
  subgraph PLAT["Admin - catalog"]
    CAT[integration_providers: bat/tat + secret nen tang]
  end
  subgraph TEN["Tenant - app cua ta"]
    CONN[crm_connections: chon 1 provider, connect, test, 1 active]
  end
  A --> CAT
  K --> CAT
  S --> CAT
  CAT --> CONN
  CONN -->|goi qua adapter| EXT[Provider API that]
```

> **Admin KHÔNG tự thêm CRM mới qua UI** — chỉ bật/tắt provider mà dev đã code. Đây là
> giới hạn thực tế, đừng hứa no-code thêm CRM bất kỳ.
> *(Mở rộng về sau: một "generic REST connector" config-driven cho CRM REST đơn giản —
> admin khai base_url + field mapping qua UI không cần dev; xem §12.)*

### 3.2 Interface `Connector` (mọi adapter tuân theo)

```python
class Connector(ABC):
    key: str                      # "own_crm" | "kiotviet" | ...
    capabilities: set[str]        # {"products","inventory","orders","realtime_stock"}

    async def ensure_token(self) -> None: ...          # refresh OAuth nếu cần (no-op với api_key)
    async def test_connection(self) -> bool: ...       # validate credential
    async def search_products(self, q: str) -> list[Product]: ...
    async def check_inventory(self, sku: str) -> InventoryItem: ...
    async def lookup_order(self, code: str, phone: str) -> OrderInfo: ...
    async def sync_products(self, since: datetime | None) -> AsyncIterable[Product]: ...
```

Registry (code-defined): `register(connector_cls)`; `get_connector(connection)` trả về
instance đã bind credential của `crm_connections`. Tool live & worker chỉ gọi qua
interface này → không biết provider cụ thể.

### 3.3 Capability matrix (ví dụ)

| Provider | products | realtime_stock | orders | auth_type |
|---|---|---|---|---|
| Own CRM | ✅ sync | ✅ live | ✅ public lookup | api_key |
| KiotViet | ✅ sync | ✅ live | ✅ | oauth2 (+refresh) |

Router & UI tôn trọng capability: CRM thiếu `realtime_stock` → bot trả "em chưa tra
được tồn kho ạ", không lỗi.

---

## 4. Hai trục thiết kế & lựa chọn đã chốt

**Trục A — lấy dữ liệu:** **Gọi API CRM** (mặc định); chọc DB chỉ khi chưa có API, qua
read-replica chỉ-đọc, query allowlist sẵn — không để LLM sinh SQL tự do.

**Trục B — độ tươi:** **hybrid** — Sản phẩm đồng bộ vào KB, Kho & Đơn gọi trực tiếp.

**Tenant:** mỗi customer 1 CRM active; DB **nhiều dòng + 1 active** (partial unique
index theo `is_active`) để sau nới multi-source (CRM + WMS + POS) không phải migrate.

**Xác thực khách:** giai đoạn 1 công khai (mã đơn + SĐT khớp), cờ `auth_level` chừa OTP.

---

## 5. Ánh xạ 3 module → cách làm tối ưu

| Module | Bản chất | Cách làm | Vì sao |
|---|---|---|---|
| **Sản phẩm** | Tĩnh + ngữ nghĩa | **Đồng bộ → KB vector** | "Sản phẩm nào hợp da khô?" là tìm theo ngữ nghĩa → RAG mạnh nhất |
| **Kho hàng** | Real-time, số liệu | **Gọi trực tiếp** + cache ~30s | "Còn mấy cái?" đổi từng phút → tuyệt đối không sync |
| **Khách / Đơn** | Real-time + nhạy cảm | **Gọi trực tiếp** + xác thực | Không nhồi PII vào KB; phải biết người chat đúng là khách đó |

```mermaid
flowchart TD
  M[Tin nhan khach] --> R{Phan loai intent}
  R -->|Mo ta / cong dung / tu van| KB[RAG tren KB vector]
  R -->|Ton kho / con hang| INV[Tool check_inventory - live]
  R -->|Tra don / trang thai giao| ORD[Tool lookup_order - live]
  KB --> ANS[LLM soan cau tra loi]
  INV --> ANS
  ORD --> ANS
```

---

## 6. Mô hình dữ liệu

### 6.1 ERD

```mermaid
erDiagram
  customers ||--o{ crm_connections : "ket noi"
  integration_providers ||--o{ crm_connections : "dung provider"
  customers ||--o{ bots : "so huu"
  bots ||--o{ knowledge_documents : "co KB"
  integration_providers {
    uuid id PK
    string key
    string name
    string auth_type
    jsonb capabilities
    bool enabled
  }
  crm_connections {
    uuid id PK
    uuid customer_id FK
    uuid provider_id FK
    text auth_secret_enc
    jsonb config
    string status
    bool is_active
    timestamp token_expires_at
    timestamp last_sync_at
  }
```

### 6.2 `integration_providers` (catalog — dev/admin quản)

Danh mục provider hệ thống hỗ trợ. Bản ghi do dev seed (khớp adapter trong code),
admin chỉ bật/tắt (`enabled`) + nhập secret nền tảng (lưu ở `config`/biến mã hoá).
Cột chính: `key` (khớp `Connector.key`), `name`, `logo_url`, `auth_type`
(`api_key`/`oauth2`), `capabilities` (JSONB), `config_schema` (mô tả field tenant phải
nhập), `enabled`.

### 6.3 `crm_connections` (kết nối của tenant — nhiều dòng, 1 active)

```python
class CrmConnection(Base):
    """Kết nối CRM của 1 tenant tới 1 provider. Nhiều dòng/tenant, tối đa 1 active."""

    __tablename__ = "crm_connections"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("integration_providers.id", ondelete="RESTRICT"), nullable=False
    )
    base_url: Mapped[str | None] = mapped_column(String(255))
    # credential tenant nhập (api_key, hoặc {access_token, refresh_token}) -> MÃ HOÁ Fernet
    auth_secret_enc: Mapped[str] = mapped_column(Text, nullable=False)
    config: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)       # retailer, shop_id…
    field_mapping: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="not_connected", nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
```

> **1 active/tenant** ép bằng partial unique index:
> `CREATE UNIQUE INDEX uq_active_conn ON crm_connections(customer_id) WHERE is_active;`
> `auth_secret_enc` mã hoá Fernet (`crypto.py`); với OAuth lưu cả refresh token, dùng
> `token_expires_at` để `ensure_token()` tự refresh trước khi gọi.

### 6.4 Canonical model (`app/integrations/schemas.py`)

```python
class Product(BaseModel):      sku: str; name: str; description: str | None; usage: str | None; price: Decimal | None; category: str | None
class InventoryItem(BaseModel): sku: str; available: bool; quantity: int; warehouse: str | None
class OrderInfo(BaseModel):     order_code: str; status: str; eta: str | None; auth_level: str  # public | verified
```

### 6.5 Document sản phẩm trong KB

Dùng lại `knowledge_documents`, quy ước **`source_type = "crm_product"`**. Đồng bộ lại
chỉ xoá/cập nhật doc `crm_product` — không đụng tài liệu khách tự thêm.

### 6.6 Migration `0012_integration_catalog.py`

- `revision = "0012"`, `down_revision = "0011"` (head hiện tại).
- Tạo `integration_providers` + `crm_connections` + partial unique index + seed
  provider `own_crm`. **Idempotent** theo lệ repo (xem `0006b`/`0008`).

---

## 7. Hợp đồng API phía CRM (team CRM dựng trước)

Nhóm endpoint read-only riêng cho chatbot, xác thực service-to-service bằng API key
per-tenant (`Authorization: Bearer <key>`), scope chỉ đọc 3 module.

```
GET  /api/chatbot/products?q=&category=&updated_after=&page=
GET  /api/chatbot/inventory?sku=
GET  /api/chatbot/orders/lookup?order_code=&phone=
POST /webhooks/product-changed
```

```jsonc
// GET /api/chatbot/products
{ "items": [ { "sku":"SP001","name":"Serum B5","description":"...","usage":"...",
               "price":250000,"category":"skincare","updated_at":"2026-06-15T09:00:00Z" } ],
  "page":1,"has_more":false }
// GET /api/chatbot/inventory?sku=SP001
{ "sku":"SP001","quantity":12,"available":true,"warehouse":"HCM" }
// GET /api/chatbot/orders/lookup?order_code=ABC123&phone=09xx   (chỉ trả khi mã + SĐT KHỚP)
{ "order_code":"ABC123","status":"shipping","eta":"2026-06-18","auth_level":"public" }
```

---

## 8. Các luồng hoạt động

### 8.1 Tenant kết nối CRM + vòng đời kết nối

```mermaid
sequenceDiagram
  participant T as Tenant
  participant UI as admin-web
  participant I as Integration layer
  participant C as Provider
  T->>UI: chon provider (Own CRM)
  alt auth_type = api_key
    T->>UI: nhap API key + base_url
  else auth_type = oauth2
    UI->>C: redirect OAuth, tenant cap quyen
    C-->>UI: authorization code
    I->>C: doi code lay access + refresh token
  end
  UI->>I: Test connection
  I->>C: goi thu (GET /products?limit=1)
  C-->>I: 200 OK
  I->>I: ma hoa secret, luu crm_connections status=connected is_active=true
  I-->>T: Ket noi thanh cong
```

```mermaid
stateDiagram-v2
  [*] --> not_connected
  not_connected --> connecting: tenant nhap credential
  connecting --> connected: test OK
  connecting --> error: test fail
  connected --> error: token het han / API loi
  error --> connected: re-auth
  connected --> disconnected: tenant ngat
  error --> disconnected: tenant ngat
  disconnected --> [*]
```

### 8.2 Luồng LIVE — hỏi tồn kho (Kho)

```mermaid
sequenceDiagram
  participant U as Khach
  participant D as Dify Agent
  participant I as Integration layer
  participant C as Provider API
  U->>D: "San pham X con hang khong?"
  D->>I: check_inventory [bot_token, sku=X]
  I->>I: resolve tenant -> connection active -> get_connector
  I->>I: ensure_token (refresh neu OAuth het han)
  I->>C: GET inventory sku=X
  C-->>I: {quantity:12, available:true}
  I-->>D: canonical InventoryItem
  D-->>U: "Con 12 san pham X a"
```

### 8.3 Luồng SYNC — đồng bộ sản phẩm vào KB (Sản phẩm)

```mermaid
sequenceDiagram
  participant C as Provider
  participant W as Worker dong bo
  participant DS as Dify Dataset API
  participant DB as knowledge_documents
  Note over C,W: Theo lich (cron) HOAC webhook product-changed
  W->>C: connector.sync_products(since=last_sync_at)
  C-->>W: san pham thay doi (canonical)
  loop moi san pham
    W->>W: render document Q&A sach
    W->>DS: create / update_document_by_text
    W->>DB: ghi source_type = crm_product
  end
  W->>W: cap nhat crm_connections.last_sync_at
```

### 8.4 Luồng tra ĐƠN — công khai + chỗ cắm OTP (Khách)

```mermaid
sequenceDiagram
  participant U as Khach
  participant D as Dify Agent
  participant I as Integration layer
  participant C as Provider API
  U->>D: "Don ABC123 cua toi toi dau roi?"
  D->>I: lookup_order code=ABC123, phone=09xx
  alt Giai doan 1 - cong khai
    I->>C: GET orders/lookup?order_code=ABC123&phone=09xx
    C-->>I: {status, eta} neu ma + SDT khop
  else Giai doan 2 - sau enhance
    I->>U: yeu cau OTP gui toi SDT
    U->>I: nhap OTP
    I->>C: lookup kem xac thuc -> them field ca nhan
  end
  I-->>D: du lieu don theo auth_level
  D-->>U: tra loi
```

---

## 9. Bảo mật & cô lập tenant

1. **Cô lập tenant:** tool resolve `customer_id` từ bot token rồi mới đọc connection
   active; KHÔNG nhận `customer_id`/`base_url` trực tiếp từ input LLM.
2. **Secret:** `auth_secret_enc` mã hoá Fernet; giải mã ngay trước khi gọi HTTP; không log.
3. **OAuth:** lưu refresh token mã hoá, `ensure_token()` tự refresh; cho tenant **ngắt/
   thu hồi** kết nối; scope tối thiểu.
4. **Không PII trong KB:** chỉ sản phẩm được sync; khách/đơn luôn đi đường live.
5. **DB (nếu buộc dùng):** read-replica, least-privilege, query allowlist — không LLM-SQL.
6. **Chịu lỗi:** timeout ngắn + cache + circuit breaker; provider lỗi → degrade về KB,
   `crm_connections.status=error` + `last_error` hiện cho tenant tự xử.

---

## 10. Lộ trình triển khai

| Bước | Nội dung | Kết quả thấy được |
|---|---|---|
| **B1** | 2 bảng catalog/connection (migration 0012) + `app/integrations/` (interface `Connector` + registry + canonical + **adapter Own CRM**) + admin UI catalog (bật/tắt) + tenant UI **connect + test** (1 active) | Tenant chọn & kết nối được Own CRM |
| **B2** | **Sản phẩm:** endpoint `/products` phía CRM + worker sync vào KB (`source_type=crm_product`) | Bot trả lời mô tả/công dụng sản phẩm |
| **B3** | **Kho:** tool `check_inventory` live + cache + fallback theo capability | Bot trả lời "còn/hết, còn mấy cái" |
| **B4** | **Đơn/khách:** tool `lookup_order` công khai (mã đơn + SĐT) + cờ `auth_level` | Khách tra trạng thái đơn |
| **B5** | *(Đợt 2)* **Adapter KiotViet:** OAuth2 + refresh token + rate-limit + capability + sandbox | Tenant chọn KiotViet trong catalog |
| **B6** | *(sau)* Xác thực OTP → mở field khi `auth_level=verified` | Trả thông tin cá nhân an toàn |

---

## 11. Nguyên tắc kỹ thuật (tuân thủ chuẩn dự án)

- Tái dùng `dify_dataset.py`, `knowledge_documents`, `crypto.py`, httpx async client.
- Migration idempotent, `down_revision` nối đúng head (`0011` → `0012`).
- Secret luôn mã hoá; không plaintext; không log token.
- Adapter pattern: AI chỉ biết canonical; thêm provider = thêm adapter + 1 dòng catalog,
  không sửa router/AI.
- Mỗi provider mới cần: adapter code + bản ghi `integration_providers` + tài khoản
  sandbox để test + nút "Test connection" hoạt động.

---

## 12. Mở rộng tương lai

- **Thêm provider:** KiotViet → Sapo → Haravan → Nhanh.vn… mỗi cái 1 adapter.
- **Generic REST connector (config-driven):** cho CRM REST đơn giản, admin onboard qua
  UI (khai base_url + field mapping) không cần dev — giảm tải dev cho long tail.
- **MCP server:** đóng gói 3 tool thành MCP để Dify/agent và sản phẩm khác tiêu thụ.
- **Multi-source đồng thời:** nới "1 active" → mỗi module route tới connection khác
  nhau (CRM cho Khách, WMS cho Kho, POS cho bán) nhờ capability matrix.
- **Write-back:** cho bot tạo đơn / giữ chỗ / cập nhật khách — cần xác thực &
  idempotency kỹ hơn (ngoài phạm vi bản này).
```
