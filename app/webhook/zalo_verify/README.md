# Xác thực quyền sở hữu domain — Zalo

Bỏ file xác thực Zalo cấp vào thư mục này để app webhook phục vụ tại đường dẫn gốc.

## Cách dùng
1. Trong dialog "Xác thực quyền sở hữu" của Zalo (developers.zalo.me → Webhook /
   Xác thực domain), bấm **tải file HTML** về (vd `KFYF6...Gv.html`).
2. Lưu file đó vào thư mục này, **đặt tên đúng theo đường dẫn Zalo kiểm tra** — tức
   có tiền tố `zalo_verifier`, ví dụ:
   `zalo_verifierKFYF6ApCMYKfy-0EyTrN3Zhlt2hMf0PrC3Gv.html`
   (Zalo kiểm tra URL `https://<domain>/zalo_verifier<token>.html`.)
3. Deploy lại / restart container `webhook`.
4. Kiểm tra mở được: `https://<domain-webhook>/zalo_verifier<token>.html`.
5. Quay lại Zalo bấm **Xác thực**.

Route phục vụ file này: `app/webhook/main.py` → `zalo_domain_verify`.
