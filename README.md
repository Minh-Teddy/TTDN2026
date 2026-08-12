# Telegram AI Chatbot

Dự án chỉ còn một runtime: nhận tin nhắn Telegram qua webhook, gửi nội dung đến OpenAI và trả câu trả lời về Telegram.

## Cấu hình

1. Tạo bot bằng [@BotFather](https://t.me/BotFather) và lấy token.
2. Sao chép `.env.example` thành `.env`.
3. Điền `TELEGRAM_BOT_TOKEN`, `OPENAI_API_KEY` và URL HTTPS công khai vào `PUBLIC_BASE_URL`.
4. Đặt `TELEGRAM_WEBHOOK_SECRET` bằng chuỗi ngẫu nhiên chỉ gồm chữ, số, `_` và `-`.

Webhook được đăng ký tự động khi ứng dụng khởi động và có `PUBLIC_BASE_URL`.

## Chạy bằng Docker

```bash
cp .env.example .env
docker compose up --build
```

Dịch vụ chạy ở cổng `8000`. Health check: `GET /health`; webhook: `POST /webhook/telegram`.

## Chạy khi phát triển

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Bot hỗ trợ `/start`, `/help`, `/reset`. Ngữ cảnh được giữ trong bộ nhớ và mất khi ứng dụng khởi động lại.
