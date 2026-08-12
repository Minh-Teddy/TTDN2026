"""
app/integrations/providers — tự động nạp MỌI adapter.

QUY TẮC QUAN TRỌNG (để 3 người làm song song không đụng nhau):
- KHÔNG sửa file này. Mỗi adapter chỉ cần tạo thư mục/ file riêng — nó sẽ tự được nạp.
- Module/thư mục bắt đầu bằng dấu "_" (vd `_template`) sẽ bị BỎ QUA.
- Việc đăng ký vào registry là do mỗi adapter tự gọi `@register` (xem README mẫu).

Cơ chế: duyệt mọi module/sub-package trực tiếp trong thư mục này và import chúng;
import sẽ chạy `@register` của adapter (nếu đã bật).
"""

import importlib
import pkgutil

__all__: list[str] = []

for _finder, _name, _ispkg in pkgutil.iter_modules(__path__):
    if _name.startswith("_"):
        continue  # bỏ qua _template và các tiện ích nội bộ
    importlib.import_module(f"{__name__}.{_name}")
    __all__.append(_name)
