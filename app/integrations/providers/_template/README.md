# Mẫu adapter (copy-me)

Copy **cả thư mục `_template/`** thành `app/integrations/providers/<key>/` (vd `kiotviet/`),
rồi điền theo TODO trong `connector.py` và `mapper.py`.

Cấu trúc 1 adapter:
```
providers/<key>/
  __init__.py        # import connector (giữ nguyên, chỉ đổi đường dẫn _template -> <key>)
  connector.py       # lớp Connector: 5 method + metadata
  mapper.py          # map JSON hệ thống -> canonical
  tests/test_adapter.py
  README.md          # ghi chú riêng adapter (auth, endpoint...)
```

Kiểm tra nhanh khi làm:
```bash
python -m app.integrations.devcheck <key>        # tĩnh + (tuỳ chọn) live smoke
python app/integrations/providers/<key>/tests/test_adapter.py
```

**Đọc kỹ luật chung trước khi code:** [docs/HUONG_DAN_VIET_ADAPTER.md](../../../../docs/HUONG_DAN_VIET_ADAPTER.md)
