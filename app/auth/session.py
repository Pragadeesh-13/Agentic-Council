import base64
import hashlib
import hmac
import json
import time
from typing import Dict, Any, Optional
from fastapi import Request

SESSION_COOKIE = "__session"
SIGNED_SESSION_COOKIE = "__session_sig"
SESSION_MAX_AGE_SECONDS = 60 * 60 * 24 * 7  # 7 days


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def sign_session_payload(user: Dict[str, Any], token: str, secret: str, max_age: int = SESSION_MAX_AGE_SECONDS) -> str:
    payload = {
        "user": user,
        "token": token,
        "exp": int(time.time()) + max_age,
    }
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    b64 = _b64url_encode(raw)
    sig = hmac.new(secret.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def verify_session_payload(signed_value: Optional[str], secret: str) -> Optional[Dict[str, Any]]:
    if not signed_value or "." not in signed_value or not secret:
        return None
    try:
        b64, sig = signed_value.rsplit(".", 1)
        expected = hmac.new(secret.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        payload = json.loads(_b64url_decode(b64).decode("utf-8"))
        if not isinstance(payload, dict):
            return None
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        user = payload.get("user")
        if not isinstance(user, dict):
            return None
        return payload
    except Exception:
        return None

PUBLIC_API_PATHS = {
    "/api/auth/firebase-config",
    "/api/auth/signup",
    "/api/auth/login",
    "/api/auth/google",
    "/health",
    "/api/health",
}


def parse_bearer_token(header: Optional[str]) -> Optional[str]:
    if not header:
        return None
    parts = header.strip().split()
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    return None


def extract_id_token(req: Request) -> Optional[str]:
    auth_header = req.headers.get("authorization")
    token = parse_bearer_token(auth_header)
    if token:
        return token
    cookie_token = req.cookies.get(SESSION_COOKIE)
    if cookie_token:
        return cookie_token
    return req.query_params.get("token")


class SessionGuard:
    def __init__(self, mode: Optional[str] = None, store=None):
        self._mode = mode.lower() if mode else None
        self._sessions: Dict[str, Dict[str, Any]] = {}
        self._expires: Dict[str, float] = {}
        self.store = store

    def register_session(self, token: str, user: Dict[str, Any]):
        if token and user:
            self._sessions[token] = user
            self._expires[token] = time.time() + SESSION_MAX_AGE_SECONDS
            if self.store:
                self.store.save_session(token, user, self._expires[token])

    def revoke_session(self, token: str):
        if self.store:
            self.store.revoke_session(token)
        self._expires.pop(token, None)
        if token in self._sessions:
            del self._sessions[token]

    @property
    def mode(self) -> str:
        if self._mode is not None:
            return self._mode
        from app.config import settings
        return getattr(settings, "auth_mode", "required").lower()

    @mode.setter
    def mode(self, val: Optional[str]):
        self._mode = val.lower() if val else None

    def is_protected_path(self, path: str) -> bool:
        norm = (path or "").rstrip("/")
        if norm in PUBLIC_API_PATHS:
            return False
        return norm.startswith("/api/") or norm == "/api"

    async def authenticate(self, req: Request) -> Dict[str, Any]:
        token = extract_id_token(req)

        if not token:
            if self.mode in ("open", "optional", "disabled"):
                return {"ok": True, "user": None, "status": 200}
            return {"ok": False, "user": None, "status": 401, "error": "Authentication required"}

        # A signed cookie alone cannot restore a revoked session.
        if self.store:
            stored = self.store.get_session(token)
            if stored:
                self._sessions[token], self._expires[token] = stored
                return {"ok": True, "status": 200, "user": stored[0]}
            if token in self._expires:
                self.revoke_session(token)

        if token in self._sessions:
            if self._expires.get(token, float("inf")) > time.time():
                return {"ok": True, "status": 200, "user": self._sessions[token]}
            self.revoke_session(token)

        return {"ok": False, "user": None, "status": 401, "error": "Invalid authentication token"}
