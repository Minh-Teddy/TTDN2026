# KẾ HOẠCH — Định tuyến CRM v2: bỏ keyword, dùng LLM (Agent + tool)

> Thay **pre-router theo từ khoá** (`app/integrations/tools.py::_route`) bằng **định
> tuyến bằng LLM**: LLM nhận diện ý định (tồn kho / tra đơn / không phải CRM) + **trích
> entity** (tên sản phẩm, mã đơn, SĐT) thay cho regex. Mục tiêu: bắt được mọi cách diễn
> đạt (vd "áo sơ mi còn **nhiều** hàng không, muốn đặt **số lượng lớn**") mà keyword v1
> bỏ sót.

**Hiện trạng:** v1 keyword (`_INVENTORY_KW`/`_ORDER_KW` + regex) → sót câu diễn đạt lệch
keyword → rơi xuống Dify thuần, không có dữ liệu CRM. Đã có pipeline grounded-generation
(gather facts → ghép query → guardrail) ở §6b `KE_HOACH_CHATBOT_KHACH_CUOI.md`; v2 chỉ
thay **bước nhận-diện-ý-định**, giữ nguyên phần còn lại.

**Phương án khuyến nghị (chốt … chờ xác nhận): B — LLM-router phía backend.**

---

## 1. Hai cách làm "Agent + tool"

| | **B — LLM-router phía backend (khuyến nghị)** | **A — Dify-native Agent + HTTP tool** |
|---|---|---|
| LLM quyết định gì | Phân loại ý định + trích entity (trả JSON) | Tự gọi tool qua function-calling trong Dify |
| Ai gọi connector | **Backend ta** (sau khi có JSON) | Dify gọi ngược HTTP về tool endpoint của ta |
| Cô lập tenant | **Dễ** — backend tự resolve `customer_id` từ token, LLM không thấy | **Khó** — Dify custom tool là cấp workspace, không per-app; phải truyền token ký qua tool args, LLM có thể bỏ/sửa |
| Thao tác Dify | Dựng **1 app "CRM Router"** dùng chung (giống KB Generator) | Dựng **custom tool provider + OpenAPI + agent app**, cấu hình per-app |
| Tái dùng pipeline §6b | **Gần như 100%** | Phải làm lại luồng |
| Bảo mật | Cao (tenant ở backend) | Phải tự dựng token ký + chống LLM rò tenant |
| Độ rủi ro / công sức | Thấp, tăng dần | Cao, nhiều mảnh brittle |

**Vì sao chọn B:** điểm quyết định là **cô lập tenant**. Dify custom tool lưu credential ở
cấp workspace (dùng chung mọi app) → không phân biệt được tenant; muốn phân biệt phải để
LLM mang token ký trong tham số tool — mà LLM có thể bỏ/bịa → vừa brittle vừa rủi ro bảo
mật. Hướng B giữ `customer_id` **hoàn toàn ở backend** (đúng §9.1 plan CRM), LLM chỉ thấy
văn bản khách. B cũng tái dùng nguyên pipeline đã code và không bắt bạn thao tác Dify
phức tạp.

> A vẫn để dành cho tương lai (multi-turn tool-use phức tạp, hoặc khi mở MCP) — xem §7.

---

## 2. Kiến trúc B

```mermaid
flowchart TB
  U[Tin nhắn khách] --> WH[Webhook / Chat thử]
  WH --> R{LLM-router\napp Dify 'CRM Router'}
  R -->|JSON: intent=inventory + product| GI[gather facts: search + check_inventory]
  R -->|JSON: intent=order + code/phone| GO[gather facts: lookup_order]
  R -->|intent=none| DIFY[Dify chat thường]
  GI --> FACTS[CrmFacts]
  GO --> FACTS
  FACTS --> Q[Ghép facts vào query -> Dify -> guardrail]
  Q --> ANS[Trả lời khách]
  R -. router lỗi/timeout .-> KW[Fallback keyword v1]
  KW --> GI
```

**Thành phần mới:**
1. **App Dify "CRM Router"** (Chatflow, dùng chung — mô hình giống "KB Generator"):
   - Input: tin nhắn khách (+ vài lượt gần nhất cho anaphora).
   - Output: **JSON thuần**, ví dụ:
     ```jsonc
     {"intent": "inventory", "product": "áo sơ mi nam Oxford trắng size L",
      "order_code": null, "phone": null}
     // hoặc {"intent": "order", "product": null, "order_code": "ABC123", "phone": "09xx"}
     // hoặc {"intent": "none"}
     ```
   - Model **rẻ/nhanh** (vd Gemini Flash Lite) — đây là bước phân loại, không cần model mạnh.
   - Service key lưu `.env` (`DIFY_CRM_ROUTER_API_KEY`), y hệt `DIFY_KBGEN_API_KEY`.
2. **`classify_intent(text, history) -> RouterResult`** trong `app/integrations/`:
   - Gọi app CRM Router qua `dify_client.chat(api_key=router_key)`, parse JSON.
   - **Lỗi/parse fail/timeout → fallback keyword v1** (giữ `_route` cũ làm lưới an toàn).
3. **`gather_crm_facts` dùng `classify_intent`** thay cho keyword: lấy `intent` + entity →
   gọi connector → dựng `CrmFacts`. **Mọi thứ phía sau giữ nguyên** (`render_facts_for_llm`,
   ghép query, `numbers_ok`, `render_fallback`).

---

## 3. Ý tưởng tốt nhất (tận dụng triệt để LLM-router)

1. **Trích entity, bỏ regex.** Router trả `product` đã chuẩn hoá (màu/size/biến thể) →
   `search_products` khớp tốt hơn hẳn `_extract_product_query`/`_ORDER_CODE_RE` hiện tại.
2. **Anaphora đa lượt.** Đưa 2–3 lượt gần nhất vào router → "còn **cái áo lúc nãy** không?"
   vẫn resolve được sản phẩm. Keyword v1 bất lực với việc này.
3. **Hai tầng fallback (đối xứng, rất an toàn):**
   - Router hỏng → **keyword v1** (không mất khả năng cũ).
   - LLM soạn sai số → **template** (guardrail §6b).
   → Xấu nhất = về đúng hành vi v1, không bao giờ tệ hơn.
4. **Một call làm hết** (intent + entity) → chỉ +1 LLM call rẻ mỗi tin có-thể-là-CRM.
5. **Chỉ chạy khi tenant có CRM active** (như hiện tại) → không tốn call cho bot chưa nối CRM.
6. **Chừa chỗ multi-source:** sau này router có thể trả thêm `module` (kho/đơn/khách) →
   map sang chọn connection theo capability (multi-source §12 plan CRM).
7. **Cùng pipeline cho Chat thử + webhook** (đã hợp nhất ở lượt trước) → sửa 1 nơi, cả 2 đúng.

---

## 4. Bảo mật

- `customer_id` **luôn resolve ở backend** từ bot/page token; **không** đưa vào router,
  **không** để LLM sinh ra. Router chỉ nhận **văn bản khách** (+ history).
- Tra đơn vẫn yêu cầu mã + SĐT/email khớp ở tầng connector; router chỉ *trích* các giá
  trị này từ câu khách, việc khớp do CRM quyết định (không khớp → `OrderNotFound`).
- Router không truy cập DB/secret; chỉ là bộ phân loại văn bản → văn bản.

---

## 5. Lộ trình

| Bước | Nội dung | Kết quả |
|---|---|---|
| **V2-1** | `build_crm_router_dsl` (Chatflow trả JSON) + `DIFY_CRM_ROUTER_API_KEY` trong config | Có app router để cấu hình trên Dify |
| **V2-2** | `classify_intent(text, history)` + parse JSON + **fallback keyword** | Nhận diện ý định bằng LLM, hỏng thì về keyword |
| **V2-3** | `gather_crm_facts` chuyển sang dùng `classify_intent` (giữ entity từ router) | Bắt được câu diễn đạt lệch keyword |
| **V2-4** | Cờ `crm_router_llm` (mặc định OFF) để bật/tắt router độc lập với `crm_llm_enrich` | Bật dần, an toàn rollback |
| **V2-5** | (tùy chọn) thêm history cho anaphora | Hiểu ngữ cảnh đa lượt |

> Cờ riêng `crm_router_llm`: router (nhận diện) và enrich (soạn câu) bật/tắt độc lập để
> dễ cô lập lỗi khi test.

---

## 6. Phụ thuộc & việc cần chuẩn bị

- **Dựng 1 app Dify "CRM Router"** (Chatflow, model Flash Lite, prompt trả JSON) — IT làm
  1 lần, lấy Service key bỏ vào `.env` (`DIFY_CRM_ROUTER_API_KEY`). Giống hệt quy trình
  "KB Generator" đã làm. **TRỐNG key → tự fallback keyword v1** (vẫn deploy/chạy được).
- Không cần custom tool / agent / OpenAPI trong Dify (đó là hướng A).

---

## 7. Phụ lục — Hướng A (Dify-native Agent + HTTP tool), để dành

Khi nào cân nhắc A: cần multi-turn tool-use phức tạp, hoặc đóng gói tool dạng **MCP**
cho nhiều sản phẩm tiêu thụ. Khi đó cần giải:
- **Cô lập tenant:** phát token ký TTL ngắn theo hội thoại, agent bắt buộc kèm vào mọi
  tool-call; backend verify chữ ký, không nhận `customer_id` thô.
- **Tool endpoint** `POST /api/tools/check_inventory|lookup_order` + OpenAPI; đăng ký
  custom tool provider trong Dify; gắn vào agent app per-tenant.
- Provision phức tạp hơn (Console API gắn tool cho từng app).
A không nằm trong đợt này.
