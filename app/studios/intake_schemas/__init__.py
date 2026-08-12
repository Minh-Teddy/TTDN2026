"""
app/studios/intake_schemas — bộ câu hỏi phỏng vấn theo NGÀNH (config JSON).

Mỗi ngành = 1 file `<industry_key>.json` cùng thư mục. **Thêm ngành = thêm 1 file**,
không sửa code. Cấu trúc 1 file:

    {
      "industry_key": "spa",
      "label": "Spa / Thẩm mỹ viện",
      "version": 1,
      "sections": [
        { "id": "...", "title": "...", "required": true,
          "questions": [
            { "id": "...", "label": "...", "type": "text|textarea|number|tel|select|multiselect|repeater",
              "required": false, "placeholder": "...", "default": "...",
              "options": ["..."],                  // select / multiselect
              "fields": [ {"id","label","type"} ]  // repeater
            }
          ]
        }
      ]
    }

Loader cache theo process. `default.json` là fallback cho ngành chưa có file riêng.
"""

from __future__ import annotations

import json
import logging
from functools import lru_cache
from pathlib import Path

logger = logging.getLogger(__name__)

_DIR = Path(__file__).parent
DEFAULT_KEY = "default"


@lru_cache(maxsize=1)
def _index() -> dict[str, Path]:
    """Map industry_key -> đường dẫn file json (quét 1 lần)."""
    out: dict[str, Path] = {}
    for p in sorted(_DIR.glob("*.json")):
        out[p.stem] = p
    return out


@lru_cache(maxsize=64)
def load_schema(industry_key: str) -> dict:
    """Trả schema của ngành. Không có file -> dùng default.json. Lỗi -> raise."""
    idx = _index()
    path = idx.get(industry_key) or idx.get(DEFAULT_KEY)
    if path is None:
        raise FileNotFoundError(
            "Không tìm thấy schema phỏng vấn nào (thiếu cả default.json)."
        )
    data = json.loads(path.read_text(encoding="utf-8"))
    data.setdefault("industry_key", path.stem)
    return data


def has_industry(industry_key: str) -> bool:
    return industry_key in _index()


def list_industries() -> list[dict]:
    """Danh sách {key, label} cho dropdown FE. Bỏ default ra cuối."""
    items: list[dict] = []
    for key, path in _index().items():
        try:
            label = json.loads(path.read_text(encoding="utf-8")).get("label", key)
        except (ValueError, OSError):
            logger.warning("Schema phỏng vấn lỗi đọc: %s", path)
            label = key
        items.append({"key": key, "label": label})
    items.sort(key=lambda x: (x["key"] == DEFAULT_KEY, x["label"]))
    return items
