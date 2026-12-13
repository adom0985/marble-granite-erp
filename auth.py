import os
import hmac
import hashlib
import time
import base64
import json
from typing import Optional, Tuple
from fastapi import Request

AUTH_SECRET = os.environ.get("AUTH_SECRET", "marble_granite_erp_secret_key_2026_adom_secure_key")

# Built-in owner admin credentials (preserved)
AUTHORIZED_USERS = {
    "admin": "adom0985",
    "adom0985": "adom0985"
}


def _verify_pbkdf2(password: str, stored: str) -> bool:
    if not stored or "$" not in stored:
        return hmac.compare_digest(password or "", stored or "")
    parts = stored.split("$")
    if len(parts) != 3 or parts[0] != "pbkdf2_sha256":
        return False
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), parts[1].encode("utf-8"), 120_000).hex()
    return hmac.compare_digest(f"pbkdf2_sha256${parts[1]}${dk}", stored)


def authenticate_user_with_role(username: str, password: str) -> Optional[Tuple[str, str]]:
    """Returns (canonical_username, role) if valid, else None."""
    uname = (username or "").strip().lower()
    pwd = (password or "").strip()
    if uname in AUTHORIZED_USERS and hmac.compare_digest(AUTHORIZED_USERS[uname], pwd):
        return ("admin", "admin")
    try:
        from database import get_connection
        conn = get_connection()
        row = conn.execute(
            "SELECT username, password_hash, role, is_active FROM erp_users WHERE LOWER(username) = ?",
            (uname,),
        ).fetchone()
        conn.close()
        if row and row["is_active"] and _verify_pbkdf2(pwd, row["password_hash"]):
            return (row["username"], row["role"] or "accountant")
    except Exception:
        pass
    return None


def authenticate_user(username: str, password: str) -> Optional[str]:
    """Returns canonical username if valid, else None."""
    res = authenticate_user_with_role(username, password)
    return res[0] if res else None


def create_auth_token(username: str, expires_in_days: int = 30, role: str = "admin") -> str:
    """Creates a cryptographically secure HMAC-SHA256 signed token with RBAC role."""
    payload = {
        "sub": username,
        "role": role,
        "exp": int(time.time()) + (expires_in_days * 86400),
        "iat": int(time.time())
    }
    payload_bytes = json.dumps(payload, separators=(',', ':')).encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(payload_bytes).decode("utf-8").rstrip("=")
    sig = hmac.new(AUTH_SECRET.encode("utf-8"), payload_b64.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload_b64}.{sig}"


def verify_auth_token(token: str) -> Optional[dict]:
    """Verifies HMAC signature and expiration. Returns payload if valid, else None."""
    if not token or not isinstance(token, str) or "." not in token:
        return None
    try:
        payload_b64, sig = token.split(".", 1)
        expected_sig = hmac.new(AUTH_SECRET.encode("utf-8"), payload_b64.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected_sig):
            return None

        pad = len(payload_b64) % 4
        if pad:
            payload_b64 += "=" * (4 - pad)

        payload_bytes = base64.urlsafe_b64decode(payload_b64)
        payload = json.loads(payload_bytes.decode("utf-8"))

        if payload.get("exp", 0) < time.time():
            return None

        if "role" not in payload:
            payload["role"] = "admin"
        return payload
    except Exception:
        return None


def extract_token_from_request(request: Request) -> Optional[str]:
    """Extracts token from Authorization header, Cookie, or Query parameter."""
    auth_header = request.headers.get("authorization", "")
    if auth_header.startswith("Bearer "):
        return auth_header.split("Bearer ", 1)[1].strip()

    cookie_token = request.cookies.get("auth_token")
    if cookie_token:
        return cookie_token

    query_token = request.query_params.get("token")
    if query_token:
        return query_token

    return None
