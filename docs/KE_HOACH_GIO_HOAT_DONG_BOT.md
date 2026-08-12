# KẾ HOẠCH — Giờ hoạt động của bot + Trả lời dự phòng sau N phút khi người trực (QTV) im

> **Yêu cầu (theo nhu cầu thực tế của khách hàng):**
> 1. **Set giờ hoạt động của chatbot** — chọn **nhiều khoảng giờ trong 24h**, **khác nhau theo
>    từng thứ trong tuần** (vd 17:00–06:00 hôm sau; hệ thống tự xử lý phần "qua nửa đêm",
>    khách KHÔNG phải tự chia 17:00–00:00 và 00:00–06:00).
> 2. **Ngoài giờ hoạt động** — bot ở chế độ **dự phòng**: khi khách nhắn, bot **chờ N phút**;
>    nếu **QTV (người trực page) không trả lời** trong N phút thì **bot mới trả lời**.
>
> **Trạng thái:** ĐÃ CODE XONG P1–P6 (2026-06-22, py_compile sạch + unit-test logic lịch pass).
> Chờ bạn `./redeploy.sh` lên server test (migration `0013` + build admin-web). Giao **code-only**,
> bạn tự deploy như các module trước. Tuân thủ **§9 chuẩn intern**.
>
> **Quan hệ với plan cũ:** Plan này **gộp & thay thế** [KE_HOACH_NGUOI_TRUC_PAGE.md](KE_HOACH_NGUOI_TRUC_PAGE.md)
> — chính là phần mở rộng câu **C4** ("khác N theo giờ; ngoài giờ không ai trực → bot luôn trả lời").
> Tín hiệu `human_last_reply_at` (echo) của plan kia là **đầu vào** cho plan này.

---

## 1. Mục tiêu & nguyên tắc

1. **Bot biết "giờ nào mình là chủ lực, giờ nào mình là dự phòng"** — theo lịch per-bot, khách tự cấu hình.
2. **Trong giờ hoạt động:** bot trả lời **tức thì** (giữ nguyên trải nghiệm hiện tại), trừ khi
   phát hiện có người trực vừa nhảy vào (chống cướp lời — tái dùng cơ chế echo).
3. **Ngoài giờ hoạt động:** bot **im N phút**, nhường QTV; QTV im hết N phút thì bot trả lời thay.
   **Không gửi tin trấn an** (chốt với phía yêu cầu).
4. **Tiết kiệm token:** khi bị QTV "cướp" trong N phút → **không gọi Dify** (huỷ job trước khi sinh câu).
5. **Không vướng policy Facebook:** trả lời trễ 5–30 phút **nằm gọn trong cửa sổ 24h** (xem §3).
6. **Hạ tầng gọn:** **không thêm Redis/Celery**. Dùng **hàng đợi trong Postgres + 1 poller** tái dùng
   đúng pattern vòng lặp nền `token_refresh_loop` đã có. An toàn với `--workers 2` nhờ `SKIP LOCKED`.
7. **Tương thích ngược:** bot chưa bật lịch → chạy y như hiện tại (trả lời ngay).
8. **Giữ mạch hội thoại khi bot tiếp quản (Hybrid):** nếu QTV *đã từng* trả lời rồi mới im, bot **nạp lại
   vài lượt gần nhất (khách + NV)** làm bối cảnh khi tiếp quản → không hỏi lại từ đầu, không mâu thuẫn với
   điều NV đã nói. Nếu QTV *chưa từng* trả lời → không cần nạp gì (không có context để mất).

---

## 2. Bối cảnh hiện trạng (bám code)

- **Webhook FB** `app/webhook/facebook.py`:
  - `_ack_and_schedule` (dòng 112): **"Echo loop guard"** dòng **119** — *mọi* event `is_echo` bị
    `return` ngay → đang **vứt bỏ** tín hiệu "page vừa gửi 1 tin" (gồm cả tin người trực gõ tay).
  - `_process_message` (dòng 208): chỗ xử lý chính — resolve bot/token (`_resolve_routing` dòng 171),
    billing gate (`can_serve`), lệnh `/reset`, CRM live, gọi Dify (dòng 284), `send_message` (dòng 311),
    ghi `record_usage` (dòng 320). **Đây là khối cần refactor thành hàm dùng-lại** cho poller.
  - ⚠️ **Lưu ý đúng/sai page_id:** vòng lặp POST (dòng 102–107) tính
    `evt_page_id = event.recipient.id or entry.id`. Với tin **khách → page**, `recipient.id` = **page** (đúng).
    Nhưng với **echo** (page là người gửi), `recipient.id` = **khách** → dùng làm page_id sẽ **SAI**.
    Hiện không lộ vì echo bị bỏ ngay. Khi bắt đầu xử lý echo, **page thật phải lấy từ `entry.id`**,
    còn `recipient.id` = **khách**. Plan này sửa đúng chỗ đó (§6.4).
- **Background loop có sẵn:** `app/webhook/main.py` lifespan (dòng 32) khởi động
  `token_refresh_loop` (`app/services/zalo_token.py:123`) bằng `asyncio.create_task` + huỷ khi shutdown.
  → **Khuôn mẫu** để thêm poller deferred-reply.
- **Chạy `--workers 2`** (docker-compose) → poller chạy ở **cả 2 worker** → bắt buộc `FOR UPDATE SKIP LOCKED`.
- **Model:**
  - `Bot` (`app/core/models.py:102`) đã có nhiều cột **JSONB** (`shop_info` dòng 116, `dify_inputs` dòng 121)
    → thêm cột `reply_schedule JSONB` cùng kiểu.
  - `ConversationMapping` (`app/core/models.py:495`): PK `platform_user_id` = `"page_id:psid"`.
  - `Customer.plan` eager-load; bot có `customer` để billing gate.
- **Config** `app/core/config.py`: pattern settings rõ ràng (`blocked_reply_message` dòng 83). **Chưa** có
  timezone hay `human_takeover`. `fb_app_id` (dòng 106) chính là **app_id app FB chung** → để lọc echo bot.
- **Admin:** route bot ở `app/admin/routes/bots.py` (prefix `/bots`, có `update_bot` PUT dòng 179, sub-route
  `fanpages`). FE React ở `admin-web/src/pages/BotDetail.tsx`, API ở `admin-web/src/api/{client,types}.ts`.
- **Hạ tầng hẹn-giờ: HIỆN CHƯA CÓ.** Chỉ có `BackgroundTasks` in-process (mất khi restart) + 1 vòng lặp nền.

---

## 3. Nghiên cứu khả thi & policy (đã verify)

| Yêu cầu | Facebook | Telegram | Zalo OA |
|---|---|---|---|
| **YC1 — Giờ hoạt động** | ✅ Logic phía mình, không phụ thuộc nền tảng | ✅ | ✅ |
| **YC2 — Fallback N phút khi QTV im** | ✅ **An toàn** (xem dưới) | ⚠️ Không có "người trực trên cùng danh tính" → ít áp dụng | ⚠️ Cửa sổ tương tác riêng + bắt người-trực hạn chế → verify khi tới |

**Vì sao YC2 không vướng policy FB:**
- **Cửa sổ chuẩn 24 giờ:** trong **24h kể từ tin cuối của khách**, page được gửi **bất kỳ** tin gì
  (standard messaging). Bot trả lời trễ **5–30 phút** ⇒ **luôn trong 24h** ⇒ gửi thoải mái, **không
  cần message tag / quyền đặc biệt**. (FB còn có tag `HUMAN_AGENT` tới 7 ngày, nhưng ta **không cần**.)
- **Phát hiện QTV trả lời = webhook `message_echoes`.** Tinh chỉnh quan trọng so với plan cũ:
  - Tin gửi từ **Page Inbox / Meta Business Suite** (người trực gõ tay) mang **`app_id = 263902037430900`**
    (app Page Inbox cố định của Meta).
  - Tin **bot** mang `app_id` = **app FB của bạn** (`settings.fb_app_id`).
  - ⇒ Phân biệt **bot vs người** chắc chắn: `app_id == fb_app_id` ⇒ bot (bỏ qua); còn lại (Page Inbox,
    app khác, hoặc thiếu app_id) ⇒ coi là **người trực**.

**Nguồn:** [Messenger Platform Policy Overview](https://developers.facebook.com/docs/messenger-platform/policy/policy-overview/) ·
[message_echoes webhook](https://developers.facebook.com/docs/messenger-platform/reference/webhook-events/message-echoes) ·
[24h rule + message tags](https://manychat.com/blog/an-updated-guide-to-facebooks-24-hour-rule-and-message-tags/).

> **Quyết định mở rộng:** thiết kế config **đa-nền-tảng** (có field `platform`) nhưng **bật YC2 cho Facebook trước**.
> Telegram/Zalo chỉ áp dụng YC1 (giờ hoạt động) ở giai đoạn đầu.

---

## 4. Mô hình nghiệp vụ thống nhất

Mỗi tin khách đến rơi vào **1 trong 2 chế độ** tuỳ thời điểm (giờ địa phương của tenant):

```
                 ┌─────────────────────────────────────────────┐
   Khách nhắn ──▶│  Bây giờ có nằm trong khoảng "giờ hoạt động"? │
                 └───────────────┬─────────────────┬───────────┘
                       CÓ (autonomous)       KHÔNG (standby)
                          │                        │
          ┌───────────────┘                        └──────────────┐
   Có người trực trong              Tạo/ cập nhật JOB hẹn giờ:
   takeover_window phút?            due_at = now + fallback_minutes
       ├─ Có  → BOT IM             (KHÔNG gọi Dify, KHÔNG gửi gì)
       └─ Không → TRẢ LỜI NGAY               │
          (Dify → send, như hiện tại)        ▼  (sau N phút, poller chạy)
                                     QTV đã trả lời (echo) sau tin khách?
                                       ├─ Có  → HUỶ job (bot im, không tốn token)
                                       └─ Không → BOT TRẢ LỜI (Dify → send)
```

- **Đơn vị phạm vi:** theo `conversation_key = "page_id:psid"` (từng khách trên từng page).
- **Tự phục hồi:** hết N phút QTV im → bot phục vụ lại; không cần thao tác tay.
- **Cả 2 chế độ dùng chung tín hiệu `human_last_reply_at`** (ghi từ echo) → code gọn, không trùng lặp.

---

## 5. Cấu hình lịch (per-bot)

Thêm cột **`bots.reply_schedule JSONB`** (mặc định `{}` = tắt → hành vi cũ). Cấu trúc:

```jsonc
{
  "enabled": true,                      // bật tính năng lịch cho bot này
  "platform": "facebook",               // giai đoạn đầu chỉ facebook bật YC2
  "timezone": "Asia/Ho_Chi_Minh",       // BẮT BUỘC tính theo giờ tenant (server thường UTC)
  "fallback_minutes": 5,                 // N — chờ bao lâu trước khi bot trả lời thay (standby)
  "takeover_window_minutes": 30,         // cửa sổ "có người trực" để bot né (autonomous)
  "windows": {                           // giờ hoạt động (autonomous) — KHÁC theo thứ
    "mon": [["17:00","06:00"]],          // 1 khoảng vắt qua nửa đêm — hệ thống tự hiểu
    "tue": [["17:00","06:00"]],
    "wed": [["08:00","12:00"],["17:00","22:00"]],  // NHIỀU khoảng trong ngày
    "thu": [["17:00","06:00"]],
    "fri": [["17:00","06:00"]],
    "sat": [["00:00","23:59"]],          // cả ngày
    "sun": []                            // rỗng = ngày này bot LUÔN ở chế độ dự phòng
  }
}
```

**Quy ước & validate:**
- `windows[day]` là list các cặp `["HH:MM","HH:MM"]`. **Không cần khách tự chia** khoảng qua nửa đêm:
  nếu `start >= end` ⇒ khoảng **vắt sang ngày hôm sau** (xử lý ở §6.3).
- `fallback_minutes ∈ [1, 120]`, `takeover_window_minutes ∈ [1, 180]`, `timezone` thuộc allowlist
  (mặc định `Asia/Ho_Chi_Minh`), `HH:MM` đúng định dạng 24h, day key ∈ {mon..sun}.
- Mặc định khi tạo bot mới hoặc chưa cấu hình: `enabled=false` (chạy hành vi cũ — trả lời ngay 24/7).

> **Vì sao JSONB trên `bots` thay vì bảng riêng:** quan hệ 1–1 với bot, dữ liệu nhỏ, đồng nhất với
> `shop_info`/`dify_inputs` đã có; tránh thêm join. (Bảng `pending_replies` và `human_takeover` ở dưới
> là dữ liệu vận hành theo hội thoại — tách riêng.)

---

## 6. Thiết kế kỹ thuật

### 6.1 DB — migration mới `0013_reply_schedule` (số tiếp theo sau 0012)

```sql
-- 1) cột lịch trên bots
ALTER TABLE bots ADD COLUMN reply_schedule JSONB NOT NULL DEFAULT '{}'::jsonb;

-- 2) trạng thái runtime / hội thoại: mốc người-trực + buffer transcript để nạp lại context (Hybrid)
CREATE TABLE human_takeover (
  platform            VARCHAR(20)  NOT NULL,
  conversation_key    VARCHAR(150) NOT NULL,   -- "page_id:psid"
  human_last_reply_at TIMESTAMPTZ,             -- NULL tới khi QTV trả lời lần đầu
  recent_turns        JSONB NOT NULL DEFAULT '[]'::jsonb,  -- [{role:'customer'|'agent', text, at}] các lượt bot CHƯA thấy, cap K
  updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (platform, conversation_key)
);

-- 3) hàng đợi trả lời hẹn-giờ (standby)
CREATE TABLE pending_replies (
  id               BIGSERIAL PRIMARY KEY,
  platform         VARCHAR(20)  NOT NULL,
  conversation_key VARCHAR(150) NOT NULL,      -- "page_id:psid"
  page_id          VARCHAR(64)  NOT NULL,
  sender_psid      VARCHAR(64)  NOT NULL,
  trigger_text     TEXT         NOT NULL,      -- tin khách (gộp nếu nhắn nhiều — xem §7)
  customer_msg_at  TIMESTAMPTZ  NOT NULL,      -- mốc tin khách cuối (để so với echo)
  due_at           TIMESTAMPTZ  NOT NULL,      -- = customer_msg_at + fallback_minutes
  status           VARCHAR(20)  NOT NULL DEFAULT 'pending', -- pending|processing|sent|cancelled|skipped|failed
  attempts         INT          NOT NULL DEFAULT 0,
  claimed_at       TIMESTAMPTZ,
  created_at       TIMESTAMPTZ  NOT NULL DEFAULT now(),
  updated_at       TIMESTAMPTZ  NOT NULL DEFAULT now()
);

-- 1 job "sống" / hội thoại (debounce): chỉ 1 hàng pending/processing mỗi key
CREATE UNIQUE INDEX uq_pending_live
  ON pending_replies (platform, conversation_key)
  WHERE status IN ('pending','processing');

-- poller quét nhanh
CREATE INDEX ix_pending_due ON pending_replies (status, due_at);
```

> Migration phải **idempotent** & tránh trùng số (bài học migration 0006 collision):
> kiểm tra cột/bảng tồn tại trước khi tạo; `down_revision` trỏ đúng `0012_integration_catalog`.

### 6.2 Repository (`app/core/repository.py`)

- `mark_human_reply(session, platform, key, ts, text=None)` — upsert `human_takeover`: set `human_last_reply_at`
  + **append lượt `{role:'agent', text, at}`** vào `recent_turns` (trim còn K cuối).
- `get_human_last_reply(session, platform, key) -> datetime | None`.
- `append_customer_turn(session, platform, key, text, at)` — upsert `human_takeover`, **append `{role:'customer'...}`**
  vào `recent_turns` (chỉ gọi ở nhánh standby — autonomous Dify đã tự nhớ). Trim K cuối.
- `get_recent_turns(session, platform, key) -> list` / `clear_recent_turns(session, platform, key)` — đọc & xoá
  buffer sau khi bot đã tiếp quản (đặt watermark sạch).
- `upsert_pending_reply(session, platform, key, page_id, psid, text, customer_msg_at, due_at)` —
  **debounce:** nếu đã có hàng `pending` cho key ⇒ cập nhật `trigger_text` (gộp), `customer_msg_at`, `due_at`;
  chưa có ⇒ insert. (Dựa unique index `uq_pending_live`, dùng `ON CONFLICT ... DO UPDATE`.)
- `cancel_pending_reply(session, platform, key, reason='human')` — set `status='cancelled'` các hàng live của key.
- `claim_due_replies(session, limit, now)` — `SELECT ... WHERE status='pending' AND due_at<=now
  ORDER BY due_at FOR UPDATE SKIP LOCKED LIMIT n`, set `status='processing'`, `claimed_at=now`, return rows.
- `finish_pending_reply(session, id, status)` — set kết quả cuối (`sent`/`cancelled`/`skipped`/`failed`).
- `reset_stuck_processing(session, older_than)` — reaper: `processing` quá lâu (vd >10 phút) → về `pending`
  (hoặc `failed` nếu `attempts` vượt ngưỡng). Chống job kẹt khi worker chết giữa chừng.

### 6.3 Bộ đánh giá lịch (`app/core/schedule.py` — module mới, thuần hàm, dễ unit-test)

```python
def is_autonomous_now(schedule: dict, now_utc: datetime) -> bool:
    """True nếu thời điểm hiện tại nằm trong 'giờ hoạt động' (bot chủ lực)."""
```
Thuật toán (xử lý gọn cả "qua nửa đêm" lẫn "Chủ nhật đêm vắt sang Thứ Hai"):
1. Đổi `now_utc` → giờ địa phương theo `schedule["timezone"]` (dùng `zoneinfo`).
2. Quy "tuần" về **phút-trong-tuần** `0..10079` (Mon 00:00 = 0).
3. Mỗi window `["s","e"]` ở day `d` → khoảng `[d*1440 + s, d*1440 + e]`; nếu `e <= s` ⇒ **wrap**:
   `e += 1440` (vắt sang ngày sau, mod 10080 ở biên Chủ nhật→Thứ Hai).
4. `now` thuộc giờ hoạt động ⇔ rơi vào bất kỳ khoảng nào (có xử lý biên tuần).
- `enabled=false` hoặc `windows` rỗng toàn bộ ⇒ trả về quy ước riêng: thực ra khi `enabled=false` ta
  **không gọi** hàm này (chạy luồng cũ). Khi `enabled=true` mà mọi ngày rỗng ⇒ luôn **standby**.
- Tiện ích phụ: `validate_schedule(dict) -> (ok, error)` cho admin API.

### 6.4 Webhook `app/webhook/facebook.py`

**(a) Tách nhánh echo** — sửa quanh dòng 102–107 + 119:
- Trong vòng lặp POST, truyền **`entry_page_id = entry.id`** (page thật) xuống `_ack_and_schedule`,
  KHÔNG dùng `recipient.id` cho echo.
- Trong `_ack_and_schedule`, khi `message.is_echo`:
  ```
  app_id = event["message"].get("app_id")
  if str(app_id) == settings.fb_app_id:      # tin do BOT gửi → loop guard (như cũ)
      return
  # còn lại = NGƯỜI TRỰC (Page Inbox 263902037430900 / app khác / thiếu app_id)
  customer_psid = event["recipient"]["id"]   # echo: page là sender, recipient là KHÁCH
  text = event["message"].get("text") or ""  # NỘI DUNG NV gõ — cần để nạp lại context (Hybrid)
  key = f"{entry_page_id}:{customer_psid}"
  → background_tasks.add_task(_record_human_reply, platform, key, text)
        # = mark_human_reply(ts, text) [append turn 'agent'] + cancel_pending_reply
  return
  ```
  > Theo A4 (plan người-trực): auto-reply/welcome của Meta cũng có thể sinh echo Page Inbox → **mặc định
  > vẫn coi là người trực** (an toàn: thà bot im nhầm còn hơn chen ngang). Giữ nguyên quyết định này.

**(b) Phân nhánh chế độ** — trong `_process_message`, **sau** billing gate + `/reset` + CRM live,
**trước** typing/Dify (khoảng dòng 267):
```
sched = bot.reply_schedule if bot else None
if not sched or not sched.get("enabled"):
    → luồng cũ: trả lời ngay (giữ nguyên 267–337)
else:
    if is_autonomous_now(sched, utcnow()):           # CHẾ ĐỘ CHỦ LỰC
        last = get_human_last_reply(PLATFORM, key)
        if last and last > utcnow() - takeover_window: return   # né người trực (Chốt A)
        turns = get_recent_turns(PLATFORM, key)      # Hybrid: nếu NV đã nói thì nạp lại context
        ctx = turns if any(t["role"]=="agent" for t in turns) else None
        → generate_and_reply(..., context_turns=ctx)   # = luồng cũ, đã refactor (6.6)
        if ctx: clear_recent_turns(PLATFORM, key)    # đã bàn giao context cho bot → xoá buffer
    else:                                            # CHẾ ĐỘ DỰ PHÒNG
        append_customer_turn(PLATFORM, key, text, utcnow())   # đệm để nạp lại sau (Hybrid)
        due = utcnow() + fallback_minutes
        upsert_pending_reply(... trigger_text=text, customer_msg_at=utcnow(), due_at=due)
        return    # KHÔNG gọi Dify, KHÔNG gửi gì (chốt: im lặng)
```

### 6.5 Poller deferred-reply (`app/services/deferred_reply.py` — mới)

```python
async def deferred_reply_loop(interval_seconds: int = 15) -> None:
    while True:
        try:
            await _reset_stuck()        # reaper processing kẹt
            await _process_due()        # claim + xử lý các job tới hạn
        except Exception:
            logger.exception("deferred_reply_loop iteration failed")
        await asyncio.sleep(interval_seconds)
```
`_process_due`:
1. `claim_due_replies(limit=20, now)` (SKIP LOCKED) → set `processing`, **commit ngay** (nhả lock trước khi gọi Dify).
2. Với mỗi job:
   - **Quá hạn cửa sổ?** `now - customer_msg_at > MAX_DEFER_AGE` (mặc định 60 phút) → `skipped` (tránh gửi
     tin "mồ côi"; vẫn an toàn trong 24h nhưng khách đã đi). Log.
   - **Bị người trực cướp?** `get_human_last_reply(key) >= customer_msg_at` → `cancelled` (bot im, **0 token**).
   - Ngược lại → **nạp context (Hybrid):** `turns = get_recent_turns(key)`; `ctx = turns nếu có lượt 'agent'`
     → `generate_and_reply(page_id, psid, trigger_text, context_turns=ctx)` (resolve routing + Dify + send + usage)
     → `sent`; nếu có `ctx` thì `clear_recent_turns(key)`.
     Lỗi → `attempts += 1`; nếu chưa vượt ngưỡng để lại `pending` (retry lượt sau), vượt → `failed`.

**An toàn 2 worker:** `claim_due_replies` dùng `FOR UPDATE SKIP LOCKED` ⇒ mỗi job chỉ 1 worker lấy.

### 6.6 Refactor dùng-lại (`app/webhook/facebook.py`)

Tách phần "sinh câu + gửi + ghi usage" hiện nằm rải trong `_process_message` (dòng ~267–337) thành:
```python
async def generate_and_reply(page_id, sender_psid, text, context_turns: list | None = None) -> None:
    # resolve routing → typing → get conv_id → [nạp context] → Dify → send → save conv_id → record_usage
```
- **Nạp context (Hybrid):** nếu `context_turns` có dữ liệu → dựng đoạn bối cảnh gọn:
  `"[Bối cảnh — nhân viên vừa trao đổi với khách]\nKhách: ...\nNV: ...\n[Hãy tiếp nối tự nhiên, đừng hỏi lại]"`.
  - **Cách v1 (mặc định, không đụng template):** prepend đoạn này vào `query` gửi Dify, có dấu phân tách rõ.
  - **Cách v2 (sạch hơn, tránh nhiễu RAG, làm sau):** truyền qua **biến `inputs.conversation_context`** để
    prompt template tham chiếu `{{conversation_context}}` (cần thêm biến vào DSL template ở studio).
- Luồng tức thì (autonomous) gọi hàm này.
- Poller (standby) cũng gọi đúng hàm này ⇒ **không trùng code**, billing/usage/conversation_id nhất quán.
- `_process_message` còn lại lo: resolve bot, billing gate, `/reset`, CRM, **chọn chế độ** rồi gọi `generate_and_reply`
  hoặc `upsert_pending_reply`.

### 6.7 Lifespan (`app/webhook/main.py`)

Thêm cạnh `token_task` (dòng 36–50):
```python
deferred_task = asyncio.create_task(deferred_reply_loop(15))
...
deferred_task.cancel(); await ... (nuốt CancelledError)
```
Chạy ở cả 2 worker — đã an toàn nhờ SKIP LOCKED.

### 6.8 Config (`app/core/config.py`)

Mặc định toàn cục (bot chưa set thì lấy default; per-bot override trong `reply_schedule`):
```python
default_timezone: str = "Asia/Ho_Chi_Minh"
deferred_poll_interval_sec: int = 15
deferred_max_age_minutes: int = 60          # job cũ hơn -> bỏ (khách đã đi)
transcript_max_turns: int = 8               # cap buffer recent_turns (Hybrid nạp context)
fb_page_inbox_app_id: str = "263902037430900"  # tham chiếu, không bắt buộc
```

### 6.9 Admin API (`app/admin/routes/bots.py`)

Sub-route theo đúng pattern `fanpages`:
- `GET /bots/{bot_id}/schedule` → trả `reply_schedule` (mặc định `{}`).
- `PUT /bots/{bot_id}/schedule` → `validate_schedule()`; lỗi → 422 với message rõ; ok → lưu. Chỉ chủ bot (`_get_owned_bot`).

### 6.10 Admin UI (`admin-web/src/pages/BotDetail.tsx` + `api/{client,types}.ts`)

Thêm **tab/thẻ "Lịch trả lời & người trực"** trong trang chi tiết bot:
- Switch **Bật lịch hoạt động**; select **Múi giờ**; `InputNumber` **N phút (dự phòng)** & **Cửa sổ người trực (phút)**.
- **Bộ soạn lịch theo thứ:** mỗi thứ (T2..CN) là danh sách khoảng `[TimePicker start]–[TimePicker end]`,
  nút **+ thêm khoảng / xoá**; tiện ích **"Sao chép sang ngày khác"**; hint "qua ngày hôm sau" khi `start ≥ end`.
- Hiển thị trạng thái hiện tại (badge) "Đang: Chủ lực / Dự phòng" tính ngay trên FE để khách hình dung.
- Tuân thủ **§9**: TypeScript chặt, AntD, không đụng nghiệp vụ khác, tách type vào `api/types.ts`.

---

## 7. Tình huống biên & cách xử lý

| # | Tình huống | Xử lý |
|---|---|---|
| E1 | Khách nhắn **nhiều tin** khi đang standby | **Debounce 1 job/hội thoại**: `upsert` **gộp** `trigger_text` (nối xuống dòng) + dời `due_at`. Khi fire, gửi **1 lượt** cho Dify (không sót tin, không spam). |
| E2 | **Qua nửa đêm / Chủ nhật→Thứ Hai** | Bộ đánh giá phút-trong-tuần + wrap (§6.3). Khách không phải tự chia. |
| E3 | **Timezone server ≠ tenant** | Luôn quy về tz trong `reply_schedule` (mặc định `Asia/Ho_Chi_Minh`). DST: VN không có DST; allowlist tz để tránh nhập sai. |
| E4 | **Server/poller down** lúc job tới hạn | Job vẫn nằm DB (bền). Khi sống lại, poller xử lý — nhưng nếu **quá `deferred_max_age` (60')** → `skipped` (tránh gửi muộn vô duyên; vẫn an toàn trong 24h). |
| E5 | **Worker chết giữa lúc xử lý** (`processing` kẹt) | Reaper `reset_stuck_processing` đưa về `pending` (hoặc `failed` nếu quá `attempts`). |
| E6 | **QTV trả lời ngay trước khi job fire** | `cancel_pending_reply` khi nhận echo + double-check `human_last_reply_at >= customer_msg_at` lúc fire → bot im, **0 token**. |
| E7 | **Bot `paused` / billing chặn / `/reset`** | Giữ nguyên các gate hiện có; **đặt TRƯỚC** nhánh chọn chế độ. Standby nhưng billing chặn ⇒ không enqueue. |
| E8 | **CRM live trả lời trực tiếp** | Vẫn chạy trước (như hiện tại). Nếu CRM trả lời ⇒ không vào nhánh lịch. (Cân nhắc: ở standby có nên để CRM trả ngay không? **Mặc định vẫn cho CRM trả ngay** — đó là dữ liệu factual, không phải "cướp lời" QTV. Ghi nhận, có thể chốt lại.) |
| E9 | **Echo do auto-reply/welcome của Meta** | Mặc định coi là người trực (A4) → bot né. Chấp nhận. |
| E10 | **Bot chưa bật lịch** | `enabled=false` ⇒ bỏ qua toàn bộ, chạy luồng cũ (trả lời ngay). |
| E11 | **QTV chưa từng trả lời, bot tiếp quản** (ca lõi) | Không có lượt `agent` trong buffer ⇒ **không nạp context** (không có gì để mất). Bot trả lời câu hỏi gốc. |
| E12 | **QTV đã trả lời rồi im, bot tiếp quản** | **Hybrid:** nạp `recent_turns` (khách+NV) làm bối cảnh khi gọi Dify (§6.6) → bot tiếp nối, không hỏi lại; xoá buffer sau khi bàn giao. |
| E13 | **Buffer phình to / token** | Cap **K=8 lượt cuối** (config `transcript_max_turns`), trim mỗi lần append; resume hiếm khi xảy ra nên chi phí thấp. |
| E14 | **`/reset` khi đang có buffer/takeover** | Xoá luôn `recent_turns` + `human_last_reply_at` + pending của hội thoại (về trạng thái sạch). |

---

## 8. Quyết định ĐÃ chốt (với phía yêu cầu)

1. ✅ **Mô hình 2 chế độ:** trong giờ hoạt động = bot trả lời **ngay** (chủ lực); ngoài giờ = bot **chờ N phút**,
   QTV im thì bot trả lời thay (dự phòng).
2. ✅ **Giờ hoạt động = nhiều khoảng tùy chọn trong 24h, KHÁC theo từng thứ** (không mặc định "đêm").
3. ✅ **Cấu hình per-bot, khách tự chỉnh** trong admin-web.
4. ✅ **Không gửi tin trấn an** — im lặng suốt N phút.
5. ✅ **Facebook trước**; Telegram/Zalo chỉ áp dụng YC1, bật YC2 sau khi verify.
6. ✅ **Hạ tầng: hàng đợi Postgres + poller** (không thêm Redis/Celery).
7. ✅ **Hybrid giữ context (chốt 2026-06-22):** QTV chưa từng trả lời → bot tiếp quản sạch; QTV đã trả lời rồi im
   → bot **nạp lại transcript** (vài lượt gần nhất) làm bối cảnh khi tiếp quản. Data lấy từ echo (có text) +
   tin khách (đã nhận qua webhook) → không mất, chỉ chưa nạp vào Dify.

**Mặc định kỹ thuật (đề xuất — phía yêu cầu xác nhận/ghi đè):**
`fallback_minutes = 5`, `takeover_window_minutes = 30`, `deferred_poll_interval = 15s`,
`deferred_max_age = 60 phút`, `transcript_max_turns = 8`, nạp context **v1 = prepend vào query**
(v2 input-variable làm sau), gộp tin khi khách nhắn nhiều (E1), CRM live vẫn trả ngay cả khi standby (E8).

---

## 9. Câu hỏi còn mở (không chặn code, chốt khi review)

| # | Câu hỏi | Đề xuất mặc định |
|---|---|---|
| Q1 | Khi job fire mà khách đã nhắn nhiều tin — gộp tất cả gửi Dify, hay chỉ tin cuối? | **Gộp tất cả** (E1) |
| Q2 | Ở standby, CRM live có nên trả lời ngay (không chờ N phút) không? | **Có** (factual, không phải cướp lời) |
| Q3 | Có cần nút **"Tắt bot thủ công" / "Trả lại cho bot"** cho 1 hội thoại trong admin không? | **Chưa cần** (phase sau) |
| Q4 | Có cần **ngày lễ/đặc biệt** override lịch không? | **Chưa cần** (phase sau) |
| Q5 | Có hiển thị **đếm job đang chờ / lịch sử** ở admin không? | **Chưa cần**, chỉ log (phase sau) |

---

## 10. Lộ trình triển khai

| Phase | Nội dung | File chính |
|---|---|---|
| **P1 — DB** | Migration `0013_reply_schedule` (cột `bots.reply_schedule` + bảng `human_takeover`, `pending_replies` + index). Cột model `Bot.reply_schedule`. | `migrations/versions/0013_*.py`, `app/core/models.py` |
| **P2 — Core** | `app/core/schedule.py` (evaluator + validate); settings mới; repository functions (§6.2). | `app/core/schedule.py`, `config.py`, `repository.py` |
| **P3 — Webhook** | Tách nhánh echo người-trực; refactor `generate_and_reply`; phân nhánh autonomous/standby; enqueue pending. | `app/webhook/facebook.py` |
| **P4 — Poller** | `deferred_reply.py` (claim + xử lý + reaper) + khởi động trong lifespan. | `app/services/deferred_reply.py`, `app/webhook/main.py` |
| **P5 — Admin API** | `GET/PUT /bots/{id}/schedule` + validate. | `app/admin/routes/bots.py` |
| **P6 — Admin UI** | Tab "Lịch trả lời & người trực" trong BotDetail + API client + types. | `admin-web/src/...` |

> Làm tuần tự P1→P6. P1–P4 đủ để chạy được nghiệp vụ (cấu hình tạm qua DB); P5–P6 cho khách tự chỉnh.

## 11. Kiểm thử (đề xuất)

- **Unit** `schedule.py`: wrap nửa đêm; nhiều khoảng/ngày; Chủ nhật→Thứ Hai; ngày rỗng; biên đúng phút;
  đổi timezone.
- **Unit** repository: debounce upsert (1 job/hội thoại); claim SKIP LOCKED không trùng (mô phỏng 2 phiên).
- **Tích hợp** webhook: (a) autonomous → trả ngay; (b) standby → enqueue, không gọi Dify; (c) echo người-trực
  → mark + cancel; (d) poller fire khi QTV im → gửi; (e) poller huỷ khi QTV đã trả lời (0 token).
- **Thủ công trên server test** (bạn tự deploy): set lịch 1 bot, nhắn trong/ngoài giờ, mô phỏng người trực
  trả lời trong Page Inbox, kiểm tra bot né & bot fallback đúng N phút.

---

## 12. Ghi chú vận hành

- **Giao code-only.** Bạn tự `./redeploy.sh` lên server test (như các module trước). Không chạy preview cục bộ.
- **Tuân thủ §9 chuẩn intern** (như Frontend React / KB Intake): tên rõ ràng, không phá API cũ, migration
  idempotent, không đụng nghiệp vụ khác, log đủ để debug.
- **Bảo mật log:** không log page token / app key (đã tắt httpx INFO ở `main.py:27`).
- Sau khi P1–P4 chạy ổn, cân nhắc bật dần YC1 cho Telegram (chỉ giờ hoạt động) và verify YC2 cho Zalo.
