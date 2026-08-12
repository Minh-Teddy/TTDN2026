"""
app/core/crypto.py

Mã hoá/giải mã các secret cần lưu DB (page_access_token của Fanpage) bằng
Fernet (cryptography). Khoá lấy từ .env: TOKEN_ENCRYPTION_KEY.

Gen khoá:
  python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
"""

from __future__ import annotations

from functools import lru_cache

from cryptography.fernet import Fernet

from app.core.config import settings


@lru_cache(maxsize=1)
def _fernet() -> Fernet:
    key = settings.token_encryption_key
    if not key:
        raise RuntimeError(
            "TOKEN_ENCRYPTION_KEY chưa được cấu hình trong .env — "
            "không thể mã hoá/giải mã page_access_token."
        )
    return Fernet(key.encode() if isinstance(key, str) else key)


def encrypt(plaintext: str) -> str:
    """Mã hoá chuỗi -> token Fernet (str) để lưu DB."""
    return _fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt(token: str) -> str:
    """Giải mã token Fernet -> chuỗi gốc."""
    return _fernet().decrypt(token.encode("utf-8")).decode("utf-8")
