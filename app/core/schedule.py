"""
app/core/schedule.py

Bộ đánh giá "giờ hoạt động bot" (autonomous) — thuần hàm, dễ unit-test.
Xem KE_HOACH_GIO_HOAT_DONG_BOT.md §6.3.

Cấu trúc `reply_schedule` (JSONB trên bots):
{
  "enabled": true,
  "timezone": "Asia/Ho_Chi_Minh",
  "fallback_minutes": 5,
  "takeover_window_minutes": 30,
  "windows": {
     "mon": [["17:00","06:00"]],   # start >= end  -> vắt qua ngày hôm sau (tự xử lý)
     "wed": [["08:00","12:00"],["17:00","22:00"]],
     "sun": []                     # rỗng -> ngày này luôn ở chế độ dự phòng
  }
}

Quy ước:
- Trong "giờ hoạt động" (autonomous) -> bot trả lời ngay (chủ lực).
- Ngoài giờ -> chế độ dự phòng (chờ N phút khi QTV im).
- Khoảng `["00:00","00:00"]` = cả ngày (24h).
"""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DAY_KEYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_MIN_PER_DAY = 1440
_MIN_PER_WEEK = 7 * _MIN_PER_DAY

DEFAULTS = {
    "fallback_minutes": 5,
    "takeover_window_minutes": 30,
}


def _parse_hhmm(value: str) -> int:
    """'HH:MM' -> số phút từ 00:00. Raise ValueError nếu sai định dạng."""
    parts = str(value).split(":")
    if len(parts) != 2:
        raise ValueError(f"Giờ không hợp lệ: {value!r} (cần dạng HH:MM)")
    hh, mm = int(parts[0]), int(parts[1])
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        raise ValueError(f"Giờ ngoài khoảng: {value!r}")
    return hh * 60 + mm


def _resolve_tz(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name) if name else ZoneInfo("Asia/Ho_Chi_Minh")
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        return ZoneInfo("Asia/Ho_Chi_Minh")


def is_enabled(schedule: dict | None) -> bool:
    return bool(schedule) and bool(schedule.get("enabled"))


def fallback_minutes(schedule: dict | None) -> int:
    try:
        return int((schedule or {}).get("fallback_minutes") or DEFAULTS["fallback_minutes"])
    except (TypeError, ValueError):
        return DEFAULTS["fallback_minutes"]


def takeover_window_minutes(schedule: dict | None) -> int:
    try:
        return int(
            (schedule or {}).get("takeover_window_minutes")
            or DEFAULTS["takeover_window_minutes"]
        )
    except (TypeError, ValueError):
        return DEFAULTS["takeover_window_minutes"]


def is_autonomous_now(schedule: dict | None, now_utc: datetime | None = None) -> bool:
    """True nếu thời điểm hiện tại nằm trong 'giờ hoạt động' (bot chủ lực, trả lời ngay).

    Xử lý gọn cả khoảng qua nửa đêm lẫn vắt biên tuần (Chủ nhật đêm -> Thứ Hai).
    `now_utc` mặc định = bây giờ (UTC). Naive datetime được coi là UTC.
    """
    if not is_enabled(schedule):
        return False

    now_utc = now_utc or datetime.now(timezone.utc)
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)

    tz = _resolve_tz((schedule or {}).get("timezone"))
    local = now_utc.astimezone(tz)
    now_min = local.weekday() * _MIN_PER_DAY + local.hour * 60 + local.minute

    windows = (schedule or {}).get("windows") or {}
    for day_idx, key in enumerate(DAY_KEYS):
        for pair in windows.get(key, []) or []:
            try:
                start = _parse_hhmm(pair[0])
                end = _parse_hhmm(pair[1])
            except (ValueError, IndexError, TypeError):
                continue
            sm = day_idx * _MIN_PER_DAY + start
            em = day_idx * _MIN_PER_DAY + end
            if em <= sm:  # start >= end -> vắt qua ngày hôm sau (gồm cả "00:00"-"00:00" = 24h)
                em += _MIN_PER_DAY
            if sm <= now_min < em:
                return True
            # khoảng vắt qua biên tuần (Chủ nhật -> Thứ Hai): kiểm tra phần đầu tuần
            if em > _MIN_PER_WEEK and now_min < (em - _MIN_PER_WEEK):
                return True
    return False


def validate_schedule(data: dict) -> tuple[bool, str | None]:
    """Validate payload `reply_schedule` từ admin. Trả (ok, error_message)."""
    if not isinstance(data, dict):
        return False, "reply_schedule phải là object"

    if "enabled" in data and not isinstance(data["enabled"], bool):
        return False, "enabled phải là true/false"

    tz = data.get("timezone")
    if tz is not None:
        if not isinstance(tz, str):
            return False, "timezone phải là chuỗi"
        try:
            ZoneInfo(tz)
        except (ZoneInfoNotFoundError, ValueError, KeyError):
            return False, f"timezone không hợp lệ: {tz}"

    fb = data.get("fallback_minutes")
    if fb is not None and (not isinstance(fb, int) or not (1 <= fb <= 120)):
        return False, "fallback_minutes phải là số nguyên trong [1, 120]"

    tw = data.get("takeover_window_minutes")
    if tw is not None and (not isinstance(tw, int) or not (1 <= tw <= 180)):
        return False, "takeover_window_minutes phải là số nguyên trong [1, 180]"

    windows = data.get("windows")
    if windows is not None:
        if not isinstance(windows, dict):
            return False, "windows phải là object {thứ: [[start,end]...]}"
        for key, ranges in windows.items():
            if key not in DAY_KEYS:
                return False, f"Khoá ngày không hợp lệ: {key} (chỉ {', '.join(DAY_KEYS)})"
            if not isinstance(ranges, list):
                return False, f"windows[{key}] phải là danh sách khoảng"
            for pair in ranges:
                if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                    return False, f"Khoảng giờ ngày {key} phải dạng [start, end]"
                try:
                    _parse_hhmm(pair[0])
                    _parse_hhmm(pair[1])
                except ValueError as e:
                    return False, f"Ngày {key}: {e}"
    return True, None
