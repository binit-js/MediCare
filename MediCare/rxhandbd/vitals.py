import atexit
import math
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import REPO_ROOT

DEFAULT_PATIENT_DB_PATH = REPO_ROOT / "data" / "patient_tools.sqlite"

ALLOWED_METRICS = ("bp", "glucose", "temp", "weight")


def _classify_vital(
    metric_type: str,
    value1: float,
    value2: Optional[float],
    unit: str,
    context: str,
) -> Dict[str, str]:
    """Return informational non-diagnostic range context and severity level."""
    if metric_type == "bp":
        sys_v = value1
        dia_v = value2 if value2 is not None else 0.0
        if sys_v >= 180 or dia_v >= 120:
            return {"label": "Crisis Range — Seek Urgent Care", "level": "urgent"}
        if sys_v >= 140 or dia_v >= 90:
            return {"label": "High (Stage 2 Range)", "level": "bad"}
        if sys_v >= 130 or dia_v >= 80:
            return {"label": "High (Stage 1 Range)", "level": "warn"}
        if sys_v >= 120 and dia_v < 80:
            return {"label": "Elevated", "level": "warn"}
        if sys_v < 90 or dia_v < 60:
            return {"label": "Low Range — Monitor Symptoms", "level": "warn"}
        return {"label": "Normal Range", "level": "ok"}

    if metric_type == "glucose":
        mgdl = value1 * 18.016 if unit == "mmol/L" else value1
        ctx = (context or "").lower()
        if mgdl < 70:
            return {"label": "Low (<70 mg/dL)", "level": "urgent"}
        if "fast" in ctx:
            if mgdl >= 126:
                return {"label": "High Fasting (≥126 mg/dL)", "level": "bad"}
            if mgdl >= 100:
                return {"label": "Borderline Fasting", "level": "warn"}
            return {"label": "Normal Fasting", "level": "ok"}
        if mgdl >= 200:
            return {"label": "High (≥200 mg/dL)", "level": "bad"}
        if mgdl >= 140:
            return {"label": "Elevated", "level": "warn"}
        return {"label": "Normal Range", "level": "ok"}

    if metric_type == "temp":
        deg_c = (value1 - 32.0) * (5.0 / 9.0) if unit == "°F" else value1
        if deg_c >= 39.4:
            return {"label": "High Fever — Consult Doctor", "level": "urgent"}
        if deg_c >= 38.0:
            return {"label": "Fever", "level": "warn"}
        if deg_c < 35.5:
            return {"label": "Low Temperature", "level": "warn"}
        return {"label": "Normal Range", "level": "ok"}

    return {"label": "Logged", "level": "neutral"}


class VitalsStore:
    """Thread-safe SQLite store for patient vitals logs (BP, glucose, temperature, weight)."""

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
                    CREATE TABLE IF NOT EXISTS vitals_logs (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        profile_id TEXT NOT NULL DEFAULT 'default',
                        metric_type TEXT NOT NULL,
                        value1 REAL NOT NULL,
                        value2 REAL,
                        pulse INTEGER,
                        unit TEXT NOT NULL,
                        context TEXT NOT NULL DEFAULT '',
                        notes TEXT NOT NULL DEFAULT '',
                        recorded_at TEXT NOT NULL,
                        created_at INTEGER NOT NULL
                    )
                    """
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_vitals_profile_metric "
                    "ON vitals_logs(profile_id, metric_type, recorded_at DESC)"
                )

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
        status = _classify_vital(
            row["metric_type"],
            float(row["value1"]),
            float(row["value2"]) if row["value2"] is not None else None,
            row["unit"],
            row["context"],
        )
        return {
            "id": int(row["id"]),
            "profile_id": row["profile_id"],
            "metric_type": row["metric_type"],
            "value1": float(row["value1"]),
            "value2": float(row["value2"]) if row["value2"] is not None else None,
            "pulse": int(row["pulse"]) if row["pulse"] is not None else None,
            "unit": row["unit"],
            "context": row["context"],
            "notes": row["notes"],
            "recorded_at": row["recorded_at"],
            "status": status,
        }

    def add_entry(
        self,
        *,
        profile_id: str = "default",
        metric_type: str,
        value1: float,
        value2: Optional[float] = None,
        pulse: Optional[int] = None,
        unit: str = "",
        context: str = "",
        notes: str = "",
        recorded_at: str = "",
    ) -> Dict[str, Any]:
        mtype = str(metric_type or "").strip().lower()
        if mtype not in ALLOWED_METRICS:
            raise ValueError(f"metric_type must be one of: {', '.join(ALLOWED_METRICS)}")

        pid = (str(profile_id or "default").strip()[:64]) or "default"
        v1 = float(value1)
        if not math.isfinite(v1):
            raise ValueError("Reading value must be finite.")
        v2 = float(value2) if value2 is not None and str(value2).strip() != "" else None
        if v2 is not None and not math.isfinite(v2):
            raise ValueError("Secondary reading value must be finite.")
        p_val = int(pulse) if pulse is not None and str(pulse).strip() != "" else None

        if mtype == "bp":
            if not (40 <= v1 <= 300) or v2 is None or not (20 <= v2 <= 200):
                raise ValueError("Blood pressure requires valid Systolic (40–300) and Diastolic (20–200).")
            if v2 >= v1:
                raise ValueError("Diastolic BP should be lower than Systolic BP.")
            if p_val is not None and not (25 <= p_val <= 250):
                raise ValueError("Pulse must be between 25 and 250 bpm.")
            unit_clean = "mmHg"
        elif mtype == "glucose":
            unit_clean = "mmol/L" if str(unit).strip() == "mmol/L" else "mg/dL"
            if unit_clean == "mg/dL" and not (20 <= v1 <= 900):
                raise ValueError("Blood glucose (mg/dL) must be between 20 and 900.")
            if unit_clean == "mmol/L" and not (1.0 <= v1 <= 50.0):
                raise ValueError("Blood glucose (mmol/L) must be between 1.0 and 50.0.")
        elif mtype == "temp":
            unit_clean = "°C" if str(unit).strip() == "°C" else "°F"
            if unit_clean == "°F" and not (90.0 <= v1 <= 112.0):
                raise ValueError("Temperature (°F) must be between 90.0 and 112.0.")
            if unit_clean == "°C" and not (32.0 <= v1 <= 44.5):
                raise ValueError("Temperature (°C) must be between 32.0 and 44.5.")
        else:  # weight
            unit_clean = "kg"
            if not (2.0 <= v1 <= 400.0):
                raise ValueError("Weight (kg) must be between 2 and 400.")

        rec_at = str(recorded_at or "").strip()
        if not rec_at:
            rec_at = time.strftime("%Y-%m-%dT%H:%M")

        ctx_clean = str(context or "").strip()[:60]
        notes_clean = str(notes or "").strip()[:240]
        now_ts = int(time.time())

        with self._lock:
            conn = self._get_conn()
            with conn:
                cur = conn.execute(
                    """
                    INSERT INTO vitals_logs
                        (profile_id, metric_type, value1, value2, pulse, unit, context, notes, recorded_at, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (pid, mtype, v1, v2, p_val, unit_clean, ctx_clean, notes_clean, rec_at, now_ts),
                )
                row_id = cur.lastrowid
                row = conn.execute("SELECT * FROM vitals_logs WHERE id = ?", (row_id,)).fetchone()
        return self._row_to_dict(row)

    def list_entries(
        self,
        *,
        profile_id: str = "default",
        metric_type: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        pid = (str(profile_id or "default").strip()[:64]) or "default"
        lim = max(1, min(500, int(limit)))
        sql = "SELECT * FROM vitals_logs WHERE profile_id = ?"
        params: List[Any] = [pid]
        if metric_type:
            mtype = str(metric_type).strip().lower()
            if mtype not in ALLOWED_METRICS:
                raise ValueError(f"metric_type must be one of: {', '.join(ALLOWED_METRICS)}")
            sql += " AND metric_type = ?"
            params.append(mtype)
        sql += " ORDER BY recorded_at DESC, id DESC LIMIT ?"
        params.append(lim)

        with self._lock:
            conn = self._get_conn()
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def delete_entry(self, entry_id: int, *, profile_id: str = "default") -> bool:
        pid = (str(profile_id or "default").strip()[:64]) or "default"
        with self._lock:
            conn = self._get_conn()
            with conn:
                cur = conn.execute(
                    "DELETE FROM vitals_logs WHERE id = ? AND profile_id = ?",
                    (int(entry_id), pid),
                )
                return cur.rowcount > 0
