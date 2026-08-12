# KẾ HOẠCH — Chatbot cho KHÁCH CUỐI trên Messenger (khai thác dữ liệu KiotViet / Sapo / Shopify)

> Khách cuối nhắn vào Fanpage/Zalo của shop. Bot đóng vai **trợ lý tư vấn bán hàng**:
> tư vấn sản phẩm, báo giá, kiểm tra còn hàng và tra cứu đơn — **chỉ từ dữ liệu công
> khai** của hệ thống bán hàng tenant đang kết nối (KiotViet / Sapo / Shopify / Own CRM).
> Đây là luồng **khách-cuối**, tách hẳn với *Trợ lý kinh doanh cho chủ shop* (xem
> `KE_HOACH_TRO_LY_KINH_DOANH.md` — phân tích/báo cáo, owner-only).

**Phương án đã chốt (19/06/2026):**
- **Phạm vi dữ liệu: CHỈ CÔNG KHAI.** Sản phẩm + tồn kho + tra đơn bằng (mã đơn + SĐT/
  email khớp). Không trả dữ liệu cá nhân (lịch sử mua, điểm tích luỹ, công nợ) ở đợt này
  — chừa cờ `auth_level` để giai đoạn sau cắm OTP.
- **Độ tươi: tồn kho gọi LIVE, giá lấy từ KB đã đồng bộ.** Đúng mô hình hybrid đã chốt ở
  `KE_HOACH_TICH_HOP_CRM.md` (sản phẩm → KB, kho → live).
- **Vai bot: TRỢ LÝ TƯ VẤN BÁN HÀNG.** Ngoài tra cứu, bot chủ động gợi ý sản phẩm phù
  hợp / combo / sản phẩm liên quan bằng semantic search trên KB.

**Trạng thái:** CHƯA code — bản thiết kế. **Tận dụng nguyên hạ tầng B1–B4** của
`app/integrations/` (interface `Connector`, canonical `Product`/`InventoryItem`/
`OrderInfo`, worker sync, `crm_connections`). Đợt này **không đụng lõi/canonical**; việc
mới chủ yếu là **nâng định tuyến lên Dify Agent + tool** và **prompt vai tư vấn**.

---

## 1. Mục tiêu & nguyên tắc

1. **Chỉ đọc, chỉ công khai.** Bot không sở hữu dữ liệu, không CRUD, không chạm dữ liệu
   cá nhân của khách ở đợt này. Hệ thống bán hàng là system of record.
2. **Tái dùng tối đa B1–B4.** Dùng lại canonical model, adapter của 3 intern, worker
   sync, bảng `crm_connections`. Không tạo schema/model mới cho đợt này.
3. **Capability-aware & degrade graceful.** Mỗi provider khai khả năng khác nhau
   (xem §4); thiếu khả năng hoặc đang lỗi → bot trả lời lịch sự bằng KB / mời để lại
   thông tin, **không bao giờ sập, không bịa số liệu**.
4. **Cô lập tenant tuyệt đối.** Tool resolve `customer_id` từ bot token của page, rồi
   mới lấy connection active. Không nhận `customer_id`/`base_url` từ input LLM.
5. **Không bịa.** Giá/tồn/đơn phải đến từ dữ liệu thật; không có dữ liệu → nói chưa tra
   được + chuyển hướng (mời để lại SĐT / nhắn giờ hành chính).

---

## 2. Bản đồ chủ đề khách cuối HỎI ĐƯỢC

5 nhóm chủ đề, ánh xạ thẳng vào dữ liệu 3 hệ thống cung cấp:

| # | Nhóm chủ đề | Ví dụ câu hỏi | Nguồn dữ liệu | Cơ chế |
|---|---|---|---|---|
| 1 | **Tư vấn & tìm sản phẩm** | "Có serum cho da dầu không?", "Sản phẩm nào hợp tặng mẹ?", "So sánh A với B" | Catalog (mô tả, công dụng, danh mục, tag) | **RAG trên KB** (đã sync) |
| 2 | **Giá sản phẩm / biến thể** | "Cái này bao nhiêu?", "Size L giá khác không?" | `price` trong catalog | **KB** (giá đã sync) |
| 3 | **Còn hàng / tồn kho** | "Còn hàng không?", "Còn size M màu đen?", "Chi nhánh nào còn?" | Tồn real-time | **Tool `check_inventory` LIVE** |
| 4 | **Tra cứu đơn** | "Đơn ABC123 tới đâu rồi?", "Bao giờ nhận được?" | Trạng thái + vận đơn + ETA | **Tool `lookup_order` công khai** (mã + SĐT/email) |
| 5 | **Thông tin & chính sách shop** | "Shop ở đâu?", "Phí ship?", "Đổi trả thế nào?", "Mấy giờ mở?" | Thông tin shop + chi nhánh | **KB** (+ địa chỉ chi nhánh từ CRM nếu có) |

> **Nhóm 1 + 5 đi qua KB (RAG)** — không cần tool, chỉ cần catalog/chính sách đã sync.
> **Nhóm 3 + 4 đi qua tool live** — gọi adapter trực tiếp.
> **Nhóm 2 (giá)** nằm trong document KB cùng sản phẩm → bot báo giá khi tư vấn mà
> không cần gọi live (đánh đổi: giá có thể trễ tới chu kỳ sync — xem §6).

### 2.1 Vai "trợ lý tư vấn bán hàng" (nhóm 1)

Vì đã chốt bot **chủ động tư vấn**, không chỉ tra cứu:

- **Gợi ý theo nhu cầu:** "da dầu mụn" → semantic search KB trả sản phẩm phù hợp +
  giải thích vì sao hợp (dựa `usage`/`description`).
- **Cross-sell / combo:** sau khi khách quan tâm 1 món → gợi ý món đi kèm (dựa
  `category`/tag trong catalog).
- **Chốt mềm:** khi sản phẩm còn hàng (đã check live) → mời đặt / để lại SĐT cho nhân
  viên, **không tự tạo đơn** (write-back ngoài phạm vi).
- **Ranh giới:** chỉ gợi ý sản phẩm CÓ trong catalog đã sync; không bịa sản phẩm/khuyến
  mãi không có dữ liệu.

---

## 3. Kiến trúc & định tuyến

Hiện tại kênh khách dùng **pre-router theo từ khoá** (`app/integrations/tools.py
::try_crm_answer`) cho tồn kho + tra đơn, phần còn lại đẩy sang Dify RAG. Để làm vai
**tư vấn bán hàng** mượt, đợt này **nâng lên Dify Agent + tool** (LLM tự định tuyến) —
đúng định hướng §3/§12 của `KE_HOACH_TICH_HOP_CRM.md`.

```mermaid
flowchart TB
  U[Khach cuoi - Messenger/Zalo] --> WH[Webhook backend]
  WH -->|resolve tenant tu page token| AG[Dify Agent: Tro ly tu van ban hang]
  AG -->|RAG: tu van / gia / chinh sach| KB[(KB vector per-tenant)]
  AG -->|tool check_inventory| INV[Integration layer - LIVE]
  AG -->|tool lookup_order| ORD[Integration layer - LIVE]
  INV --> ADP[Adapter provider dang ket noi]
  ORD --> ADP
  ADP -->|HTTP| EXT[KiotViet / Sapo / Shopify / Own CRM]
  KB --> ANS[LLM soan cau tra loi tieng Viet]
  INV --> ANS
  ORD --> ANS
```

Agent có đúng **2 tool live** (`check_inventory`, `lookup_order`) + **RAG trên KB**; tool
nhận `bot_token`/`page_id` (backend chèn) → resolve `customer_id` → connection active.
**LLM không bao giờ thấy `customer_id`.**

### 3.1 Luồng còn hàng (LIVE)

```mermaid
sequenceDiagram
  participant U as Khach
  participant AG as Dify Agent
  participant I as Integration layer
  participant C as Provider API
  U->>AG: "Ao thun den size M con khong?"
  AG->>I: check_inventory(sku=..., variant=size M/den)
  I->>I: resolve tenant -> connection active -> build_connector
  I->>I: ensure_token (refresh neu OAuth het han)
  I->>C: GET inventory (live)
  C-->>I: {quantity, available, warehouse/branch}
  I-->>AG: canonical InventoryItem
  AG-->>U: "Da con 4 cai size M mau den o chi nhanh HCM a"
```

### 3.2 Luồng tra đơn (CÔNG KHAI)

```mermaid
sequenceDiagram
  participant U as Khach
  participant AG as Dify Agent
  participant I as Integration layer
  participant C as Provider API
  U->>AG: "Don ABC123 toi dau roi?"
  AG->>U: "Em xin so dien thoai/email dat don de tra giup minh a"
  U->>AG: 09xx (hoac email voi Shopify)
  AG->>I: lookup_order(code=ABC123, phone/email)
  I->>C: GET orders/lookup (chi tra khi ma + dinh danh KHOP)
  alt Khop
    C-->>I: {status, eta, tracking}
    I-->>AG: OrderInfo (auth_level=public)
    AG-->>U: "Don dang giao, du kien 20/06, ma van don ..."
  else Khong khop
    I-->>AG: OrderNotFound
    AG-->>U: "Em chua tim thay don khop, minh kiem tra lai ma/so dt giup em a"
  end
```

### 3.3 Một template provider-aware — KHÔNG tách studio theo provider

> **Quyết định (19/06/2026):** giữ **một template DSL duy nhất** (đang dựng ở
> `app/studios/templates.py::build_rag_dsl`). **KHÔNG** fork workflow/studio theo
> KiotViet/Sapo/Shopify. Tách studio theo provider sẽ đẻ ra tổ hợp *provider × tenant ×
> loại bot*, mỗi lần sửa prompt phải nhân lên, và đi ngược ACL/canonical (§1.2,
> `KE_HOACH_TICH_HOP_CRM.md` §11: "thêm provider = thêm adapter, không sửa AI").

Khác biệt provider hấp thụ ở **2 nơi**, không phải ở workflow:

1. **Tối ưu lấy dữ liệu** → adapter `connector`/`mapper` (canonical hoá). Đây là nơi
   mỗi intern tối ưu cho hệ thống của mình.
2. **Khác biệt hội thoại nhỏ** (khoá tra đơn email vs SĐT, có/không HSD, đa chi nhánh)
   → **bake vào prompt + cờ capability lúc provision**, đọc từ connection CRM active.

Vì DSL dựng tươi bằng code per-tenant, chỉ cần thêm **1 tham số `provider_ctx`** — không
đụng topology:

```python
# Lúc provision: đọc connection CRM active của tenant -> dựng context provider.
def build_provider_ctx(connection, provider) -> dict:
    caps = set(provider.capabilities or [])
    return {
        "key": provider.key,                                  # kiotviet|sapo|shopify|own_crm
        "order_lookup_id": "email" if provider.key == "shopify" else "phone",
        "has_inventory": bool(caps & {"inventory", "realtime_stock"}),
        "has_branches": provider.key == "kiotviet",           # đa chi nhánh
        "has_expiry": provider.key == "kiotviet",             # HSD/lô
    }

def build_rag_dsl(*, name, dataset_id, persona, shop_name, shop_info,
                  llm_provider, llm_model, embedding_provider, embedding_model,
                  provider_ctx: dict | None = None):          # <-- THÊM (mặc định None)
    ...
    # node LLM: text = _llm_prompt(persona, shop_name, shop_info) + _provider_rules(provider_ctx)
```

```python
def _provider_rules(ctx: dict | None) -> str:
    if not ctx:
        return ""                                  # tenant chưa nối CRM -> không thêm gì
    id_label = "email đặt đơn" if ctx["order_lookup_id"] == "email" else "số điện thoại đặt đơn"
    rules = [f"- Khi khách tra đơn, xin {id_label} (bắt buộc khớp mã đơn) rồi mới tra."]
    if not ctx["has_expiry"]:
        rules.append("- Không theo dõi hạn sử dụng; khách hỏi HSD -> xin lỗi, mời để lại liên hệ.")
    if ctx["has_branches"]:
        rules.append("- Khi báo tồn kho, nêu rõ chi nhánh nếu có.")
    return "Quy tắc theo hệ thống bán hàng của shop:\n" + "\n".join(rules) + "\n\n"
```

Hệ quả:
- **Thêm provider mới** (Haravan/Nhanh.vn…): thêm adapter + vài dòng trong
  `build_provider_ctx`/`_provider_rules` — **không tạo studio mới, không đổi workflow**.
- **Cải tiến prompt 1 lần** → áp cho mọi tenant, mọi provider.
- **Tenant đổi CRM / chưa nối CRM**: re-provision (hoặc `provider_ctx=None`) → vẫn 1 template.
- Khi expose tool CRM thành Dify tool (KC-2/KC-3), **cùng `provider_ctx`** quyết định
  agent degrade ra sao (vd thiếu `has_inventory` → không mời hỏi tồn). Vẫn 1 template.

---

## 4. Capability matrix — 3 hệ thống trả lời được tới đâu

> Bảng dựa trên năng lực API phổ biến; **intern sở hữu adapter xác nhận field chính
> xác** khi cài. Provider thiếu khả năng → khai thiếu trong `capabilities` → bot tự
> degrade, không lỗi.

| Năng lực | KiotViet | Sapo | Shopify | Ghi chú |
|---|---|---|---|---|
| Tư vấn/mô tả sản phẩm (KB) | ✅ | ✅ | ✅ | Cần sync `name/description/category` đầy đủ |
| Giá sản phẩm | ✅ basePrice | ✅ | ✅ variant price | Lấy từ KB (đã sync) |
| Biến thể size/màu | ⚠️ qua thuộc tính | ✅ variant | ✅ variant | KiotViet map thuộc tính → biến thể |
| Tồn kho real-time | ✅ onHand | ✅ | ✅ | Live |
| **Tồn theo chi nhánh** | ✅ mạnh (đa CN) | ✅ theo location | ✅ theo location | "Chi nhánh nào còn?" — KiotViet rõ nhất |
| Tra đơn — khoá khớp | mã + **SĐT** | mã + **SĐT** | mã + **email** | ⚠️ Shopify dùng email, không phải SĐT |
| Vận đơn / tracking | ✅ trạng thái giao | ✅ | ✅ tracking_url | Diễn đạt theo field có |
| Điểm tích luỹ / lịch sử mua | (có nhưng cá nhân) | — | — | **Ngoài phạm vi đợt này** (cần OTP) |
| Hạn sử dụng / lô | ⚠️ vài ngành | ✗ | ✗ | Khách hỏi HSD → chỉ KiotViet, còn lại degrade |

**Câu degrade mẫu khi thiếu năng lực:** *"Mục này bên em chưa tra tự động được ạ, anh/
chị để lại SĐT em nhờ nhân viên hỗ trợ nhé."*

---

## 5. Câu KHÔNG trả lời ở đợt này (chốt ranh giới)

Để tránh hứa quá khi demo:

- **Dữ liệu cá nhân của khách:** "tôi đã mua gì", "điểm của tôi còn bao nhiêu", "công nợ"
  → cần xác thực OTP → **giai đoạn 2** (cờ `auth_level=verified`).
- **Khuyến mãi/giá động phức tạp** (giá theo nhóm KH, voucher cá nhân): đợt này chỉ báo
  giá niêm yết trong catalog.
- **Tạo/sửa/huỷ đơn (write-back):** ngoài phạm vi — bot chỉ tư vấn + thu SĐT để NV chốt.
- **Số liệu kinh doanh** (doanh thu, top khách…): thuộc *Trợ lý kinh doanh* owner-only,
  **tuyệt đối không trả cho khách cuối**.

---

## 6. Xử lý giá (KB) vs tồn (live)

- **Giá nằm trong document KB của sản phẩm** (worker sync ghi kèm `price`). Bot báo giá
  ngay khi tư vấn, không tốn call live.
- **Đánh đổi:** giá đổi ở CRM chỉ phản ánh sau chu kỳ sync. Giảm lệch bằng:
  1. Worker sync định kỳ ngắn + **webhook `product-changed`** (đã có trong plan CRM §8.3)
     để cập nhật giá gần real-time.
  2. (Tuỳ chọn) câu chốt mềm kèm disclaimer: *"giá tham khảo, em xác nhận lại khi lên
     đơn ạ"* — bật/tắt theo tenant.
- **Tồn luôn live** → không bao giờ báo "còn hàng" sai do cache lâu (cache ngắn ~30s như
  plan CRM §5).

---

## 6b. Nâng câu trả lời CRM bằng LLM — grounded generation (ĐÃ CODE, flag `crm_llm_enrich`)

> Chốt 2026-06-22. Trước đây `app/integrations/tools.py` trả **template tĩnh** và **bỏ
> qua Dify** → câu cứng, kém "wow". Nâng cấp: **số ghim cứng, lời để LLM tự do**.

**Nguyên tắc:** tách dữ kiện (facts, chính xác từ CRM) khỏi lời văn (LLM soạn). Số
liệu KHÔNG để LLM bịa; LLM chỉ diễn đạt + tư vấn + mời chào quanh facts.

**Luồng (khi bật cờ):**
1. `gather_crm_facts(customer_id, text)` — chỉ **gom dữ kiện** `CrmFacts` (tên, sku, giá,
   tồn, kho; **hết hàng → tìm sản phẩm thay thế còn hàng**; còn hàng → vài món cross-sell;
   hoặc trạng thái đơn). Không trả câu cuối.
2. Webhook **GHÉP `render_facts_for_llm(facts)`** (khối chỉ thị + `<live>…</live>`) vào
   **ĐẦU câu hỏi** gửi Dify — **KHÔNG cần khai biến phía Dify**, chạy cho mọi bot cũ+mới.
3. LLM (app Dify hiện tại) soạn câu tư vấn/bán hàng dùng đúng số trong `<live>`.
4. **Guardrail `numbers_ok()`**: đối chiếu số (giá/tồn) trong câu LLM với facts; lệch hoặc
   LLM trả rỗng → dùng `render_fallback(facts)` = chính các template cũ (lưới an toàn).

**Quyết định đã chốt:** (a) **ghép facts vào câu hỏi** (không đụng Dify) thay vì biến
input; (b) guardrail + fallback template; (c) mức bán = tư vấn + gợi thay thế khi hết
hàng + cross-sell.

**An toàn deploy:** cờ `crm_llm_enrich` **mặc định OFF** → giữ nguyên hành vi cũ
(template, bỏ qua Dify). Vì facts đi thẳng trong query nên **bật ON không cần đụng Dify
Studio / không re-provision**:
1. Set `crm_llm_enrich=true` (env/settings) + restart.
2. Đảm bảo tenant đã **nối CRM active** và **mapper adapter đã điền đúng** (nếu chưa,
   facts sai → câu trả lời sai dù đúng cơ chế).

**File chạm:** `app/core/config.py` (cờ), `app/integrations/tools.py` (CrmFacts +
gather + guardrail + `render_facts_for_llm` trả khối chỉ thị+`<live>` để ghép query +
template fallback), `app/webhook/facebook.py` (gom facts → `_reply_now(crm_facts=…)` →
ghép vào `query` + guardrail). `templates.py` **không đổi** (không dùng biến Dify).
"Không tự tạo đơn" vẫn giữ.

---

## 7. An toàn & cô lập tenant

1. Tool resolve `customer_id` từ **page/bot token**, không từ input LLM (§9.1 plan CRM).
2. Mỗi tenant 1 connection active; bot chỉ đọc đúng connection đó.
3. Tra đơn **chỉ trả khi mã + định danh khớp**; không khớp → `OrderNotFound` (không phân
   biệt "sai mã" vs "sai SĐT" để chống dò).
4. Không log secret/token; secret giải mã ngay trước khi gọi (Fernet, `crypto.py`).
5. Provider lỗi/timeout → **degrade về KB / câu xin lỗi**, set `crm_connections.status=
   error` cho tenant tự xử; bot không lộ lỗi kỹ thuật cho khách.
6. Không nhồi PII vào KB — chỉ sản phẩm + chính sách shop được sync.

---

## 8. Lộ trình triển khai

| Bước | Nội dung | Kết quả thấy được |
|---|---|---|
| **KC-1** | Sync sản phẩm đầy đủ field tư vấn vào KB (name/description/usage/category/**price**), quy ước `source_type=crm_product` | Bot tư vấn + báo giá đúng catalog |
| **KC-2** | Dựng **Dify Agent "Trợ lý tư vấn bán hàng"** + prompt vai tư vấn + khai 2 tool (`check_inventory`, `lookup_order`) gọi về integration layer | Bot vừa RAG vừa gọi tool live |
| **KC-3** | Chuyển kênh khách từ keyword pre-router → Agent; giữ fallback an toàn (tenant chưa nối CRM vẫn chạy KB như cũ) | Định tuyến bằng LLM, mượt hơn |
| **KC-4** | Capability-aware degrade + câu mẫu cho từng tình huống thiếu năng lực / lỗi | Không sập, không bịa |
| **KC-5** | Test theo provider trên sandbox: KiotViet (SĐT, đa CN), Sapo (SĐT), Shopify (email) | Cả 3 hệ thống trả lời đúng đặc thù |
| **(sau)** | OTP → mở dữ liệu cá nhân (lịch sử/điểm) khi `auth_level=verified` | Khách tra thông tin cá nhân an toàn |

---

## 9. Phụ thuộc & việc cần chuẩn bị

- **3 adapter (KiotViet/Sapo/Shopify) đã merge** với `check_inventory` + `lookup_order` +
  `sync_products` đạt DOD (§9 `HUONG_DAN_VIET_ADAPTER.md`).
- **Khoá tra đơn theo provider** phải xử lý đúng: prompt Agent hỏi **email** khi tenant
  dùng Shopify, **SĐT** khi KiotViet/Sapo (suy từ `provider.key` của connection active).
- **App Dify "Trợ lý tư vấn bán hàng"** + API key cấu hình qua biến môi trường.
- **Thông tin shop & chính sách** (địa chỉ, phí ship, đổi trả, giờ mở) đưa vào KB —
  nguồn từ tenant nhập (Intake/KB management) hoặc chi nhánh từ CRM.
- Sandbox 3 hệ thống để test đặc thù (biến thể, đa chi nhánh, khoá tra đơn).

---

## 10. Mở rộng tương lai

- **OTP → dữ liệu cá nhân**: lịch sử mua, điểm tích luỹ (KiotViet), trạng thái đổi trả.
- **Write-back**: bot tạo đơn / giữ chỗ (cần idempotency + xác thực).
- **Gợi ý cá nhân hoá**: dựa lịch sử mua (sau khi có OTP) để cross-sell đúng hơn.
- **Đa kênh**: mở rộng Zalo OA / web chat dùng chung Agent.
