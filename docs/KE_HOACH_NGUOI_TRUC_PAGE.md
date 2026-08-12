# KẾ HOẠCH — Tắt bot khi người trực page trả lời (Human Takeover)

> Yêu cầu: **Khi khách nhắn cho page, nếu người trực page (nhân viên) đã trả lời thì
> chatbot KHÔNG phản hồi nữa** cho cuộc hội thoại đó.

**Phương án đã chốt:** Phát hiện người trực qua **event `echo` của Facebook** → ghi
**mốc "người trực trả lời gần nhất"** theo từng hội thoại → khi khách nhắn tiếp, nếu
trong **N phút** qua có người trực thì bot im. Không thêm độ trễ cho luồng thường.

**Trạng thái:** CHƯA code — chờ phía yêu cầu chốt các mốc/điều kiện ở **§7**.

---

## 1. Mục tiêu & nguyên tắc

1. **Không cướp lời người trực:** một khi nhân viên đã nhảy vào trả khách, bot ngừng
   chen ngang trong suốt phiên đó.
2. **Không phạt UX khách thường:** 99% hội thoại không có người trực → bot vẫn trả lời
   **tức thì**, KHÔNG thêm delay.
3. **Tín hiệu chắc chắn, không đoán mò:** dựa trên event thật của Facebook
   (`message_echoes`), không canh timer.
4. **Tiết kiệm token:** khi đang có người trực thì **chặn trước khi gọi Dify** → không
   tốn chi phí sinh câu trả lời sẽ bị bỏ.
5. **Tận dụng hạ tầng có sẵn:** webhook + bảng trạng thái hội thoại đã có; sửa tối thiểu,
   không đụng nghiệp vụ khác. Tuân thủ §9 (chuẩn intern) như các module trước.

---

## 2. Bối cảnh hiện trạng (bám code)

- `app/webhook/facebook.py:117-119` — đang có **"Echo loop guard"**: *mọi* event
  `is_echo` đều bị `return` ngay. Đây chính là nơi Facebook báo "page vừa gửi đi một
  tin" — gồm cả tin **do bot gửi** lẫn tin **do người trực gõ tay**. Hiện code đang vứt
  bỏ toàn bộ tín hiệu này → cần tách nhánh.
- Xử lý chạy nền trong `background_tasks` → `_process_message` (`facebook.py:207`). Giữa
  lúc nhận tin và lúc gửi (`facebook.py:298`) có gọi Dify (vài giây) → có "khoảng trống"
  để chèn check.
- Trạng thái hội thoại lưu ở bảng `conversation_mapping`, key =
  `platform_user_id = "page_id:sender_psid"` (`app/core/models.py:463`). Đây đúng là đơn
  vị "từng hội thoại / từng khách trên từng page".
- Đã xác nhận: người trực trả lời qua **Page Inbox / Meta Business Suite**; webhook **đã
  bật field echo**; dùng **1 app Facebook chung** → `app_id` của bot là **cố định**, lọc
  được "echo do bot gửi" vs "echo do người gõ tay".

---

## 3. Vì sao chọn phương án này (so với 2 hướng ban đầu)

| Hướng | Mô tả | Vì sao KHÔNG chọn / chọn |
|---|---|---|
| **1. Tăng thời gian chờ** | Delay trước khi bot trả lời để người trực kịp vào | ❌ Không điều khiển được độ trễ "FB→webhook" (FB bắn tức thì). Phần còn lại = "webhook ngủ N giây" → **phạt UX của mọi khách**. Chọn N kiểu gì cũng thua: ngắn thì người trực không kịp, dài thì bot như bị treo. Vẫn không chặn được takeover giữa hội thoại. |
| **2. Check trước khi gửi (đơn lẻ)** | Bot gen xong, ngay trước khi gửi mới kiểm tra người trực đã trả lời chưa | ⚠️ Đúng *vị trí* nhưng **bot nhanh hơn người gõ tay** → lúc check (giây thứ 3–5) người trực còn chưa kịp trả lời → bot gửi trước → vài chục giây sau người trực mới gửi → **vẫn 2 câu**. Một mình không đủ. |
| **✅ Chốt: echo + mốc N phút** | Hứng echo người trực → ghi mốc thời gian → khách nhắn tiếp, nếu trong N phút qua có người trực thì bot im | ✅ Biến "không phản hồi nữa" thành sự thật cho cả các tin **tiếp theo** (không chỉ tin đầu). Không thêm delay cho luồng thường. Tiết kiệm token. Sửa nhỏ. |

> Vấn đề timing minh hoạ (vì sao Hướng 2 đơn lẻ không đủ):
> ```
> 10:00:00  Khách gửi "Giá bao nhiêu?"  → FB → webhook → Dify gen
> 10:00:04  Webhook sắp gửi → CHECK: người trực trả lời chưa? → CHƯA → bot GỬI
> 10:00:20  Nhân viên đọc xong mới gõ "Dạ 500k ạ" → gửi
>           ⇒ Kết quả: 2 câu trả lời.
> ```
> Dùng **mốc N phút** (Chốt A bên dưới) thì tin **kế tiếp** của khách bot mới thật sự im.

---

## 4. Luồng cuối cùng

Hai loại event cùng vào webhook `/webhook/facebook` (cùng endpoint đang chạy):

### ① Event người trực gõ tay (echo) — sửa tại `facebook.py:117`
```
FB bắn echo (page vừa gửi đi 1 tin)
  ├─ echo.app_id == app của bot bạn   → bot tự gửi → BỎ QUA (chống loop, như hiện tại)
  └─ echo KHÔNG có app_id              → NGƯỜI TRỰC gõ tay
        → khách = echo.recipient.id   (KHÔNG phải sender.id — người gửi là page!)
        → key   = "page_id:recipient_id"
        → ghi  human_last_reply_at = now  cho hội thoại đó
```

### ② Event khách nhắn — thêm 2 chốt check trong `_process_message`
```
Khách gửi tin → key = "page_id:sender_psid"

  [CHỐT A — đầu hàm, TRƯỚC khi gọi Dify]
     nếu human_last_reply_at > (now - N phút)  → BOT IM, return
     → bỏ qua luôn Dify ⇒ KHÔNG tốn token

  → gọi Dify gen như cũ

  [CHỐT B — ngay trước facebook.py:298 send_message]   (chống race lúc đang gen)
     đọc lại human_last_reply_at → nếu trong N phút qua có người trực → NUỐT câu trả lời

  → gửi cho khách
```

- **Phạm vi:** theo `page_id:psid` → đúng "từng hội thoại"; khách khác không bị ảnh hưởng.
- **Tự bật lại:** hết N phút không có người trực hoạt động → bot phục vụ lại bình thường
  (không cần thao tác tay).

---

## 5. Thiết kế kỹ thuật

1. **DB — bảng mới `human_takeover`** (sạch hơn nhét cột vào `conversation_mapping`, vì
   echo có thể đến **trước khi** có `dify_conversation_id`):
   ```
   human_takeover(
     platform           VARCHAR(20),     -- "facebook"
     conversation_key   VARCHAR(150),    -- "page_id:psid"
     human_last_reply_at DATETIME,
     PRIMARY KEY (platform, conversation_key)
   )
   ```
   + migration mới (đánh số tiếp theo migration hiện tại).
2. **`repository.py`:**
   - `mark_human_reply(session, platform, key, ts)` — upsert mốc thời gian.
   - `get_human_last_reply(session, platform, key) -> datetime | None`.
3. **`webhook/facebook.py`:**
   - Tách nhánh echo người-trực tại dòng 117 (lọc theo `app_id`, lấy `recipient.id`).
   - Thêm **Chốt A** đầu `_process_message`, **Chốt B** trước `send_message`.
4. **`core/config.py` (settings):** thêm `human_takeover_window_minutes` (mặc định **30**),
   nạp từ env như `blocked_reply_message`.

---

## 6. Các quyết định ĐÃ chốt (với nội bộ dev)

- ✅ Người trực trả lời qua **Page Inbox / Meta Business Suite** → dùng echo.
- ✅ Webhook **đã bật echo**, **1 app chung** → lọc bot vs người bằng `app_id` cố định.
- ✅ Phát hiện bằng echo + **mốc "người trực gần nhất"**, cửa sổ **N phút** (mặc định 30).
- ✅ Phạm vi **theo từng hội thoại (khách)**, không tắt cả page.
- ✅ Chặn **trước khi gọi Dify** (Chốt A) để khỏi tốn token + chống race khi gen (Chốt B).

**Hạn chế đã biết (chấp nhận được):** lúc bot im, Dify không thấy tin người trực xử lý →
khi bot bật lại sau N phút, bot không "nhớ" nội dung người trực đã trao đổi.

---

## 7. ❓ CÂU HỎI CHỐT VỚI PHÍA YÊU CẦU

> Mục đích: chốt **các mốc** và **điều kiện** để bot **DISABLE (ngừng trả lời)** và
> **ENABLE (trả lời lại)**. Mỗi câu có **đề xuất mặc định** — phía yêu cầu chỉ cần xác
> nhận hoặc ghi đè.

### A. Điều kiện DISABLE bot (bot ngừng trả lời)

| # | Câu hỏi | Đề xuất mặc định | Chốt |
|---|---|---|---|
| A1 | Loại tin nào của người trực được tính là "đã trực"? Chỉ **tin chữ (text)**, hay cả **ảnh / sticker / file / nút bấm**? | Tính **mọi loại** tin người trực gửi (text/ảnh/file…) | ☐ |
| A2 | Người trực chỉ **"đã xem" (seen)** hoặc **"đang gõ" (typing)** mà chưa gửi tin — có tính là đã trực không? | **KHÔNG** (FB không bắn echo đáng tin cho seen/typing; chỉ tính khi đã **gửi** tin) | ☐ |
| A3 | Có cần thêm nút **"Tắt bot thủ công"** cho 1 hội thoại / cả page trong admin không? | **Chưa cần** ở giai đoạn này (làm sau nếu muốn) | ☐ |
| A4 | Nếu **tin tự động/cấu hình của page** (auto-reply, welcome message của Meta) cũng sinh echo không app_id — có muốn coi đó là "người trực" không? | **KHÔNG** lý tưởng, nhưng FB khó phân biệt → **mặc định vẫn tính là người trực** (an toàn: thà bot im nhầm còn hơn chen ngang). Cần phía yêu cầu xác nhận. | ☐ |

### B. Điều kiện ENABLE bot (bot được trả lời lại)

| # | Câu hỏi | Đề xuất mặc định | Chốt |
|---|---|---|---|
| B1 | Sau khi có người trực, bot tự bật lại khi **hết N phút** không có người trực — đồng ý cơ chế này? | **Đồng ý** (tự bật lại sau N phút im ắng) | ☐ |
| B2 | Có muốn thêm nút **"Trả lại cho bot"** trong admin để bật lại sớm (trước khi hết N phút) không? | **Chưa cần** (làm sau nếu muốn) | ☐ |
| B3 | Khi khách gõ lệnh **`/reset`** — có **xoá luôn** trạng thái takeover (cho bot tiếp tục ngay) không? | **Có** (reset = về trạng thái sạch) | ☐ |
| B4 | Có cho phép **khách chủ động yêu cầu gặp bot** (vd gõ từ khoá "gặp bot"/"chatbot") để bật lại không? | **Chưa cần** | ☐ |

### C. Các MỐC thời gian & cấu hình

| # | Câu hỏi | Đề xuất mặc định | Chốt |
|---|---|---|---|
| C1 | **N = ?** phút (cửa sổ bot im tính từ tin người trực gần nhất). | **30 phút** | ☐ |
| C2 | Mốc tính N kể từ **tin người trực CUỐI CÙNG** (mỗi lần người trực gửi lại gia hạn thêm N phút) — đúng không? | **Đúng** (gia hạn theo hoạt động) | ☐ |
| C3 | N dùng **1 giá trị chung toàn hệ thống**, hay **cấu hình riêng theo từng page/khách hàng**? | **1 giá trị chung** trước (per-tenant để sau) | ☐ |
| C4 | Có cần **khác N theo giờ** (vd ngoài giờ hành chính không ai trực → bot luôn trả lời) không? | **Không** ở giai đoạn này | ☐ |

### D. Vận hành & quan sát (tùy chọn)

| # | Câu hỏi | Đề xuất mặc định | Chốt |
|---|---|---|---|
| D1 | Khi bot bị tắt cho 1 hội thoại, có cần **hiển thị trạng thái "đang có người trực"** ở đâu đó trong admin không? | **Chưa cần** (làm sau) | ☐ |
| D2 | Khi bot bị tắt, có cần **gửi thông báo/log nội bộ** cho ai không? | **Chỉ ghi log**, không notify | ☐ |
| D3 | Chấp nhận **hạn chế** ở §6 (bot không "nhớ" nội dung người trực đã trao đổi sau khi bật lại) không? | **Chấp nhận** | ☐ |

---

## 8. Lộ trình triển khai

1. **P1 — DB:** bảng `human_takeover` + migration.
2. **P2 — Repository:** `mark_human_reply` (upsert) + `get_human_last_reply`.
3. **P3 — Webhook:** tách nhánh echo người-trực (`facebook.py:117`) + Chốt A + Chốt B +
   xử lý `/reset` (theo B3) + settings `human_takeover_window_minutes`.
4. **P4 — (tùy chọn theo §7)** nút admin "Tắt bot / Trả lại cho bot", hiển thị trạng thái.

> Sau khi phía yêu cầu chốt §7, cập nhật lại "đề xuất mặc định" theo chốt thực tế rồi mới
> code. Giao **code-only**; bạn tự deploy lên server test như các module trước.
