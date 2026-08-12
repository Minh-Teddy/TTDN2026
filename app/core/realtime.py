"""
app/core/realtime.py

Hằng số kênh Postgres NOTIFY/LISTEN dùng CHUNG giữa process ghi (webhook, qua
app.core.repository._create_usage_warnings_if_crossed) và process đọc/forward
SSE (admin, qua app.admin.notification_bus). Đặt ở core vì repository.py
(được cả hai process import) là nơi phát NOTIFY, không được phép import
ngược từ app.admin.
"""

NOTIFICATION_CHANNEL = "customer_notifications"
