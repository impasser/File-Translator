"""Password hashing, HMAC-signed session cookies, and client IP extraction."""

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any, Optional

from flask import Request


def hash_password(password: str, salt: Optional[str] = None) -> str:
    """Hash a password using PBKDF2-HMAC-SHA256."""
    actual_salt = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), actual_salt.encode("utf-8"), 200_000)
    return f"pbkdf2_sha256${actual_salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a plaintext password against a stored PBKDF2 hash."""
    try:
        algo, salt, _ = stored_hash.split("$", 2)
        if algo != "pbkdf2_sha256":
            return False
        expected = hash_password(password, salt)
        return hmac.compare_digest(expected, stored_hash)
    except ValueError:
        return False


def create_session_token(payload: dict[str, Any], secret_key: str, ttl_hours: int) -> str:
    """Create an HMAC-SHA256 signed session token."""
    data = dict(payload)
    data["exp"] = int(time.time()) + ttl_hours * 3600
    raw = json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).decode("ascii")
    sig = hmac.new(secret_key.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def verify_session_token(token: Optional[str], secret_key: str) -> Optional[dict[str, Any]]:
    """Verify and decode an HMAC-SHA256 signed session token."""
    if not token or "." not in token:
        return None
    try:
        b64, sig = token.rsplit(".", 1)
        expected_sig = hmac.new(secret_key.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected_sig):
            return None
        payload = json.loads(base64.urlsafe_b64decode(b64.encode("ascii")).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload
    except Exception:
        return None


def extract_client_ip(req: Request) -> str:
    """Extract client IP address, respecting reverse proxy headers."""
    forwarded = req.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    real_ip = req.headers.get("X-Real-IP")
    if real_ip:
        return real_ip.strip()
    return req.remote_addr or "unknown"
