import atexit
import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from .vitals import DEFAULT_PATIENT_DB_PATH

ALLOWED_BLOOD_GROUPS = ("Unknown", "A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-")
ALLOWED_RECORD_TYPES = ("prescription", "lab_report", "vaccination", "discharge", "other")


class VaultStore:
    """Thread-safe SQLite store for patient emergency profile and personal medical records."""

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
                    CREATE TABLE IF NOT EXISTS patient_profiles (
                        profile_id TEXT PRIMARY KEY,
                        full_name TEXT NOT NULL DEFAULT '',
                        age_or_dob TEXT NOT NULL DEFAULT '',
                        blood_group TEXT NOT NULL DEFAULT 'Unknown',
                        allergies TEXT NOT NULL DEFAULT '',
                        chronic_conditions TEXT NOT NULL DEFAULT '',
                        current_medications TEXT NOT NULL DEFAULT '',
                        emergency_contact_name TEXT NOT NULL DEFAULT '',
                        emergency_contact_phone TEXT NOT NULL DEFAULT '',
                        notes TEXT NOT NULL DEFAULT '',
                        updated_at INTEGER NOT NULL
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS vault_records (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        profile_id TEXT NOT NULL DEFAULT 'default',
                        record_type TEXT NOT NULL,
                        title TEXT NOT NULL,
                        facility_or_doctor TEXT NOT NULL DEFAULT '',
                        record_date TEXT NOT NULL DEFAULT '',
                        summary TEXT NOT NULL DEFAULT '',
                        details_json TEXT NOT NULL DEFAULT '{}',
                        created_at INTEGER NOT NULL
                    )
                    """
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_vault_profile_date "
                    "ON vault_records(profile_id, record_date DESC, id DESC)"
                )

    @staticmethod
    def _clean_pid(profile_id: str) -> str:
        return (str(profile_id or "default").strip()[:64]) or "default"

    def get_profile(self, profile_id: str = "default") -> Dict[str, Any]:
        pid = self._clean_pid(profile_id)
        with self._lock:
            conn = self._get_conn()
            row = conn.execute(
                "SELECT * FROM patient_profiles WHERE profile_id = ?", (pid,)
                ).fetchone()
        if row is None:
            return {
                "profile_id": pid,
                "full_name": "",
                "age_or_dob": "",
                "blood_group": "Unknown",
                "allergies": "",
                "chronic_conditions": "",
                "current_medications": "",
                "emergency_contact_name": "",
                "emergency_contact_phone": "",
                "notes": "",
                "updated_at": None,
            }
        return dict(row)

    def save_profile(self, profile_id: str = "default", **fields: Any) -> Dict[str, Any]:
        pid = self._clean_pid(profile_id)
        bg = str(fields.get("blood_group") or "Unknown").strip()
        if bg not in ALLOWED_BLOOD_GROUPS:
            raise ValueError(f"blood_group must be one of: {', '.join(ALLOWED_BLOOD_GROUPS)}")

        clean = {
            "full_name": str(fields.get("full_name") or "").strip()[:120],
            "age_or_dob": str(fields.get("age_or_dob") or "").strip()[:60],
            "blood_group": bg,
            "allergies": str(fields.get("allergies") or "").strip()[:400],
            "chronic_conditions": str(fields.get("chronic_conditions") or "").strip()[:400],
            "current_medications": str(fields.get("current_medications") or "").strip()[:500],
            "emergency_contact_name": str(fields.get("emergency_contact_name") or "").strip()[:120],
            "emergency_contact_phone": str(fields.get("emergency_contact_phone") or "").strip()[:40],
            "notes": str(fields.get("notes") or "").strip()[:400],
            "updated_at": int(time.time()),
        }

        with self._lock:
            conn = self._get_conn()
            with conn:
                conn.execute(
                    """
                    INSERT INTO patient_profiles (
                        profile_id, full_name, age_or_dob, blood_group, allergies,
                        chronic_conditions, current_medications, emergency_contact_name,
                        emergency_contact_phone, notes, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(profile_id) DO UPDATE SET
                        full_name = excluded.full_name,
                        age_or_dob = excluded.age_or_dob,
                        blood_group = excluded.blood_group,
                        allergies = excluded.allergies,
                        chronic_conditions = excluded.chronic_conditions,
                        current_medications = excluded.current_medications,
                        emergency_contact_name = excluded.emergency_contact_name,
                        emergency_contact_phone = excluded.emergency_contact_phone,
                        notes = excluded.notes,
                        updated_at = excluded.updated_at
                    """,
                    (
                        pid,
                        clean["full_name"],
                        clean["age_or_dob"],
                        clean["blood_group"],
                        clean["allergies"],
                        clean["chronic_conditions"],
                        clean["current_medications"],
                        clean["emergency_contact_name"],
                        clean["emergency_contact_phone"],
                        clean["notes"],
                        clean["updated_at"],
                    ),
                )
        return self.get_profile(pid)

    @staticmethod
    def _record_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
        try:
            details = json.loads(row["details_json"] or "{}")
        except Exception:
            details = {}
        return {
            "id": int(row["id"]),
            "profile_id": row["profile_id"],
            "record_type": row["record_type"],
            "title": row["title"],
            "facility_or_doctor": row["facility_or_doctor"],
            "record_date": row["record_date"],
            "summary": row["summary"],
            "details": details,
            "created_at": int(row["created_at"]),
        }

    def add_record(
        self,
        *,
        profile_id: str = "default",
        record_type: str,
        title: str,
        facility_or_doctor: str = "",
        record_date: str = "",
        summary: str = "",
        details: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        pid = self._clean_pid(profile_id)
        rtype = str(record_type or "other").strip().lower()
        if rtype not in ALLOWED_RECORD_TYPES:
            raise ValueError(f"record_type must be one of: {', '.join(ALLOWED_RECORD_TYPES)}")
        clean_title = str(title or "").strip()[:160]
        if not clean_title:
            raise ValueError("Record title is required.")

        rdate = str(record_date or "").strip()[:32] or time.strftime("%Y-%m-%d")
        fac = str(facility_or_doctor or "").strip()[:160]
        summ = str(summary or "").strip()[:1500]
        details_str = json.dumps(details or {}, ensure_ascii=False)[:8000]
        now_ts = int(time.time())

        with self._lock:
            conn = self._get_conn()
            with conn:
                cur = conn.execute(
                    """
                    INSERT INTO vault_records
                        (profile_id, record_type, title, facility_or_doctor, record_date, summary, details_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (pid, rtype, clean_title, fac, rdate, summ, details_str, now_ts),
                )
                row = conn.execute(
                    "SELECT * FROM vault_records WHERE id = ?", (cur.lastrowid,)
                ).fetchone()
        return self._record_to_dict(row)

    def list_records(
        self,
        *,
        profile_id: str = "default",
        record_type: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        pid = self._clean_pid(profile_id)
        lim = max(1, min(300, int(limit)))
        sql = "SELECT * FROM vault_records WHERE profile_id = ?"
        params: List[Any] = [pid]
        if record_type:
            rtype = str(record_type).strip().lower()
            if rtype not in ALLOWED_RECORD_TYPES:
                raise ValueError(f"record_type must be one of: {', '.join(ALLOWED_RECORD_TYPES)}")
            sql += " AND record_type = ?"
            params.append(rtype)
        sql += " ORDER BY record_date DESC, id DESC LIMIT ?"
        params.append(lim)

        with self._lock:
            conn = self._get_conn()
            rows = conn.execute(sql, params).fetchall()
        return [self._record_to_dict(r) for r in rows]

    def delete_record(self, record_id: int, *, profile_id: str = "default") -> bool:
        pid = self._clean_pid(profile_id)
        with self._lock:
            conn = self._get_conn()
            with conn:
                cur = conn.execute(
                    "DELETE FROM vault_records WHERE id = ? AND profile_id = ?",
                    (int(record_id), pid),
                )
                return cur.rowcount > 0
