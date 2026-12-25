import atexit
import hashlib
import hmac
import re
import secrets
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

from .vitals import DEFAULT_PATIENT_DB_PATH

ALLOWED_ROLES = ("patient", "doctor", "pharmacy")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s.]+\.[^@\s]+$")


def _is_valid_email(email: str) -> bool:
    if not email or not _EMAIL_RE.match(email):
        return False
    domain = email.split("@", 1)[1]
    if domain.endswith(".") or ".." in domain:
        return False
    return True


class AuthAndContactStore:
    """Thread-safe SQLite store for MediCare user accounts, sessions, and contact inquiries."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else DEFAULT_PATIENT_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn: Optional[sqlite3.Connection] = None
        self._init_schema()
        atexit.register(self.close)

    def _get_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            conn = sqlite3.connect(str(self.db_path), timeout=15.0, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            self._conn = conn
        return self._conn

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                except Exception:
                    pass
                self._conn = None

    def _init_schema(self) -> None:
        with self._lock:
            conn = self._get_conn()
            with conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS users (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        full_name TEXT NOT NULL,
                        email TEXT NOT NULL UNIQUE,
                        role TEXT NOT NULL DEFAULT 'patient',
                        password_hash TEXT NOT NULL,
                        profile_id TEXT NOT NULL UNIQUE,
                        created_at INTEGER NOT NULL
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS user_sessions (
                        token TEXT PRIMARY KEY,
                        user_id INTEGER NOT NULL,
                        created_at INTEGER NOT NULL,
                        expires_at INTEGER NOT NULL,
                        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS contact_messages (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        name TEXT NOT NULL,
                        email TEXT NOT NULL,
                        topic TEXT NOT NULL DEFAULT 'general',
                        message TEXT NOT NULL,
                        created_at INTEGER NOT NULL
                    )
                    """
                )

    @staticmethod
    def _hash_password(password: str, salt: Optional[bytes] = None) -> str:
        salt_bytes = salt if salt is not None else secrets.token_bytes(16)
        derived = hashlib.scrypt(password.encode("utf-8"), salt=salt_bytes, n=16384, r=8, p=1)
        return f"{salt_bytes.hex()}:{derived.hex()}"

    @classmethod
    def _verify_password(cls, password: str, stored_hash: str) -> bool:
        try:
            salt_hex, digest_hex = stored_hash.split(":", 1)
            salt_bytes = bytes.fromhex(salt_hex)
            expected = bytes.fromhex(digest_hex)
            actual = hashlib.scrypt(password.encode("utf-8"), salt=salt_bytes, n=16384, r=8, p=1)
            return hmac.compare_digest(actual, expected)
        except Exception:
            return False

    @staticmethod
    def _user_dict(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "id": int(row["id"]),
            "full_name": row["full_name"],
            "email": row["email"],
            "role": row["role"],
            "profile_id": row["profile_id"],
            "created_at": int(row["created_at"]),
        }

    def register(
        self,
        *,
        full_name: str,
        email: str,
        password: str,
        role: str = "patient",
    ) -> Dict[str, Any]:
        name_clean = str(full_name or "").strip()[:120]
        email_clean = str(email or "").strip().lower()[:160]
        role_clean = str(role or "patient").strip().lower()
        pw = str(password or "")

        if len(name_clean) < 2:
            raise ValueError("Full name must be at least 2 characters.")
        if not _is_valid_email(email_clean):
            raise ValueError("Enter a valid email address.")
        if len(pw) < 6:
            raise ValueError("Password must be at least 6 characters.")
        if role_clean not in ALLOWED_ROLES:
            raise ValueError(f"Role must be one of: {', '.join(ALLOWED_ROLES)}")

        pw_hash = self._hash_password(pw)
        profile_id = f"u_{secrets.token_hex(8)}"
        now_ts = int(time.time())

        with self._lock:
            conn = self._get_conn()
            with conn:
                conn.execute("DELETE FROM user_sessions WHERE expires_at <= ?", (now_ts,))
                existing = conn.execute(
                    "SELECT id FROM users WHERE email = ?", (email_clean,)
                ).fetchone()
                if existing is not None:
                    raise ValueError("An account with this email already exists.")
                cur = conn.execute(
                    """
                    INSERT INTO users (full_name, email, role, password_hash, profile_id, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (name_clean, email_clean, role_clean, pw_hash, profile_id, now_ts),
                )
                user_id = int(cur.lastrowid)
                token = secrets.token_urlsafe(32)
                conn.execute(
                    """
                    INSERT INTO user_sessions (token, user_id, created_at, expires_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (token, user_id, now_ts, now_ts + 30 * 86400),
                )
                row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return {"user": self._user_dict(row), "token": token}

    def login(self, *, email: str, password: str) -> Dict[str, Any]:
        email_clean = str(email or "").strip().lower()[:160]
        pw = str(password or "")
        if not email_clean or not pw:
            raise ValueError("Email and password are required.")

        now_ts = int(time.time())
        with self._lock:
            conn = self._get_conn()
            with conn:
                conn.execute("DELETE FROM user_sessions WHERE expires_at <= ?", (now_ts,))
                row = conn.execute(
                    "SELECT * FROM users WHERE email = ?", (email_clean,)
                ).fetchone()
                if row is None or not self._verify_password(pw, row["password_hash"]):
                    raise ValueError("Invalid email or password.")
                token = secrets.token_urlsafe(32)
                conn.execute(
                    """
                    INSERT INTO user_sessions (token, user_id, created_at, expires_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (token, int(row["id"]), now_ts, now_ts + 30 * 86400),
                )
                user = self._user_dict(row)
        return {"user": user, "token": token}

    def get_user_by_token(self, token: str) -> Optional[Dict[str, Any]]:
        tok = str(token or "").strip()
        if not tok:
            return None
        now_ts = int(time.time())
        with self._lock:
            conn = self._get_conn()
            row = conn.execute(
                """
                SELECT u.* FROM user_sessions s
                    JOIN users u ON u.id = s.user_id
                    WHERE s.token = ? AND s.expires_at > ?
                    """,
                    (tok, now_ts),
                ).fetchone()
        return self._user_dict(row) if row is not None else None

    def logout(self, token: str) -> bool:
        tok = str(token or "").strip()
        if not tok:
            return False
        with self._lock:
            conn = self._get_conn()
            with conn:
                cur = conn.execute("DELETE FROM user_sessions WHERE token = ?", (tok,))
                return cur.rowcount > 0

    def save_contact_message(
        self,
        *,
        name: str,
        email: str,
        topic: str = "general",
        message: str,
    ) -> Dict[str, Any]:
        name_clean = str(name or "").strip()[:120]
        email_clean = str(email or "").strip()[:160]
        topic_clean = str(topic or "general").strip()[:60]
        msg_clean = str(message or "").strip()[:2000]

        if len(name_clean) < 2:
            raise ValueError("Please enter your name.")
        if not _is_valid_email(email_clean.lower()):
            raise ValueError("Please enter a valid email address.")
        if len(msg_clean) < 10:
            raise ValueError("Message must be at least 10 characters.")

        now_ts = int(time.time())
        with self._lock:
            conn = self._get_conn()
            with conn:
                cur = conn.execute(
                    """
                    INSERT INTO contact_messages (name, email, topic, message, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (name_clean, email_clean, topic_clean, msg_clean, now_ts),
                )
                msg_id = int(cur.lastrowid)
        return {
            "id": msg_id,
            "name": name_clean,
            "email": email_clean,
            "topic": topic_clean,
            "created_at": now_ts,
        }
