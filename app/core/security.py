"""
app/core/security.py

Hash mật khẩu (bcrypt) + phát/giải mã JWT cho phiên đăng nhập khách (admin panel).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

from app.core.config import settings


# ===== Mật khẩu =====

def hash_password(password: str) -> str:
    """Hash mật khẩu bằng bcrypt. Trả về chuỗi để lưu customers.password_hash."""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """So khớp mật khẩu với hash đã lưu."""
    try:
        return bcrypt.checkpw(
            password.encode("utf-8"), password_hash.encode("utf-8")
        )
    except (ValueError, TypeError):
        return False


# ===== JWT =====

def create_access_token(subject: str, expires_minutes: int | None = None) -> str:
    """Tạo JWT, `subject` = customer_id (str)."""
    expire = datetime.now(timezone.utc) + timedelta(
        minutes=expires_minutes or settings.jwt_expire_minutes
    )
    payload = {"sub": subject, "exp": expire}
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> str | None:
    """Giải mã JWT, trả về subject (customer_id) hoặc None nếu không hợp lệ/hết hạn."""
    try:
        payload = jwt.decode(
            token, settings.jwt_secret, algorithms=[settings.jwt_algorithm]
        )
    except jwt.PyJWTError:
        return None
    return payload.get("sub")
