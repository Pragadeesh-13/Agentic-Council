"""Persistent local accounts and revocable, expiring application sessions."""

import hashlib
import hmac
import json
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path


class AuthStore:
    def __init__(self, path: str):
        self.path = path

    @contextmanager
    def _connect(self):
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=10)
        db.execute("CREATE TABLE IF NOT EXISTS accounts (username TEXT PRIMARY KEY, email TEXT UNIQUE, user TEXT, salt BLOB, password BLOB)")
        db.execute("CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, user TEXT, expires REAL)")
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def _password(password: str, salt: bytes) -> bytes:
        return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1)

    def create_user(self, username: str, email: str, full_name: str, password: str):
        user = {"id": "local_" + secrets.token_hex(16), "username": username,
                "email": email, "fullName": full_name}
        salt = secrets.token_bytes(16)
        digest = self._password(password, salt)
        try:
            with self._connect() as db:
                db.execute("INSERT INTO accounts VALUES (?, ?, ?, ?, ?)",
                           (username.casefold(), email.casefold(), json.dumps(user), salt, digest))
        except sqlite3.IntegrityError as exc:
            raise ValueError("Username or email already registered") from exc
        return user

    def authenticate(self, username: str, password: str):
        with self._connect() as db:
            row = db.execute("SELECT user, salt, password FROM accounts WHERE username = ?",
                             (username.casefold(),)).fetchone()
        # Hash unknown accounts too, to avoid a cheap username timing oracle.
        digest = self._password(password, row[1] if row else bytes(16))
        if row and hmac.compare_digest(digest, row[2]):
            return json.loads(row[0])
        return None

    def save_session(self, token: str, user: dict, expires: float):
        with self._connect() as db:
            db.execute("DELETE FROM sessions WHERE expires <= ?", (time.time(),))
            db.execute("INSERT OR REPLACE INTO sessions VALUES (?, ?, ?)",
                       (hashlib.sha256(token.encode()).hexdigest(), json.dumps(user), expires))

    def get_session(self, token: str):
        with self._connect() as db:
            row = db.execute("SELECT user, expires FROM sessions WHERE token = ? AND expires > ?",
                             (hashlib.sha256(token.encode()).hexdigest(), time.time())).fetchone()
        return (json.loads(row[0]), row[1]) if row else None

    def revoke_session(self, token: str):
        with self._connect() as db:
            db.execute("DELETE FROM sessions WHERE token = ?", (hashlib.sha256(token.encode()).hexdigest(),))
