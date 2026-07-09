"""SSN decryption — runs locally only, never exposed via API."""

import base64
import os
from typing import Optional
from cryptography.fernet import Fernet

ENCODING = "utf-8"
DEFAULT_SECRET = os.environ["CRYPTO_SECRET"]

# Pre-initialize cipher for performance (avoids re-creating per call)
_KEY = base64.b64encode(DEFAULT_SECRET.encode(ENCODING))
_CIPHER = Fernet(_KEY)


def decrypt_string(data, secret: Optional[str] = None) -> Optional[str]:
    if data is None or (hasattr(data, '__class__') and data != data):  # handles NaN
        return None
    data = str(data)
    if not data or not data.startswith("gAAAAA"):
        return None

    cipher = _CIPHER
    if secret:
        key = base64.b64encode(secret.encode(ENCODING))
        cipher = Fernet(key)

    try:
        plain_text = cipher.decrypt(data.encode(ENCODING))
        decoded = plain_text.decode(ENCODING)
        # Handle double-encryption
        if decoded.startswith("gAAAAA"):
            try:
                plain_text2 = cipher.decrypt(decoded.encode(ENCODING))
                return plain_text2.decode(ENCODING)
            except Exception:
                return decoded
        return decoded
    except Exception:
        return None
