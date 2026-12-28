from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "output"
RUNTIME_DIR = BASE_DIR / "runtime"
APP_DB_PATH = OUTPUT_DIR / "desktop_state_v4.db"
CREATOR_DB_PATH = OUTPUT_DIR / "shadetools_creators.db"
EXCEL_PATH = OUTPUT_DIR / "shadetools_creator_leads_v2.xlsx"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class AppStateStore:
    """Thread-safe desktop state storage.

    Creator/profile data remains in ``shadetools_creators.db``. Desktop state is
    stored separately, which prevents stale UI locks from older app versions.
    """

    TERMINAL_STATUSES = {"completed", "failed", "cancelled", "interrupted"}
    ACTIVE_STATUSES = {"queued", "running", "stopping"}

    def __init__(self, path: Path = APP_DB_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._create_schema()
        self.mark_interrupted_jobs()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=30000")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _create_schema(self) -> None:
        with self._lock, self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS search_jobs (
                    job_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    started_at TEXT DEFAULT '',
                    completed_at TEXT DEFAULT '',
                    request_json TEXT NOT NULL,
                    current INTEGER DEFAULT 0,
                    total INTEGER DEFAULT 0,
                    progress REAL DEFAULT 0,
                    message TEXT DEFAULT '',
                    log_file TEXT DEFAULT '',
                    output_excel TEXT DEFAULT '',
                    exit_code INTEGER,
                    selected_count INTEGER DEFAULT 0,
                    profiles_count INTEGER DEFAULT 0,
                    creators_count INTEGER DEFAULT 0,
                    error_text TEXT DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_search_jobs_created_at
                ON search_jobs(created_at DESC);

                CREATE TABLE IF NOT EXISTS settings (
                    setting_key TEXT PRIMARY KEY,
                    setting_value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )

    def mark_interrupted_jobs(self) -> None:
        """Remove stale running locks left by a closed or crashed app."""
        with self._lock, self.connect() as conn:
            conn.execute(
                """
                UPDATE search_jobs
                SET status='interrupted', completed_at=?, progress=0,
                    message='Previous desktop session ended before this search finished.',
                    error_text=CASE
                        WHEN error_text='' THEN 'Desktop app restarted or closed.'
                        ELSE error_text
                    END
                WHERE status IN ('queued', 'running', 'stopping')
                """,
                (utc_now(),),
            )

    def create_job(self, job_id: str, request: dict[str, Any], log_file: str) -> None:
        with self._lock, self.connect() as conn:
            conn.execute(
                """
                INSERT INTO search_jobs(job_id, status, created_at, request_json, message, log_file)
                VALUES(?, 'queued', ?, ?, 'Preparing search engine…', ?)
                """,
                (job_id, utc_now(), json.dumps(request, ensure_ascii=False), log_file),
            )

    def update_job(self, job_id: str, **updates: Any) -> None:
        if not updates:
            return
        allowed = {
            "status", "started_at", "completed_at", "current", "total", "progress",
            "message", "output_excel", "exit_code", "selected_count", "profiles_count",
            "creators_count", "error_text",
        }
        filtered = {key: value for key, value in updates.items() if key in allowed}
        if not filtered:
            return
        assignments = ", ".join(f"{key}=?" for key in filtered)
        params = list(filtered.values()) + [job_id]
        with self._lock, self.connect() as conn:
            conn.execute(f"UPDATE search_jobs SET {assignments} WHERE job_id=?", params)

    def get_job(self, job_id: str) -> dict[str, Any]:
        with self._lock, self.connect() as conn:
            row = conn.execute("SELECT * FROM search_jobs WHERE job_id=?", (job_id,)).fetchone()
        return self._decode_job(row) if row else {}

    def active_job(self) -> dict[str, Any]:
        placeholders = ",".join("?" for _ in self.ACTIVE_STATUSES)
        with self._lock, self.connect() as conn:
            row = conn.execute(
                f"SELECT * FROM search_jobs WHERE status IN ({placeholders}) ORDER BY created_at DESC LIMIT 1",
                tuple(self.ACTIVE_STATUSES),
            ).fetchone()
        return self._decode_job(row) if row else {}

    def latest_job(self) -> dict[str, Any]:
        with self._lock, self.connect() as conn:
            row = conn.execute("SELECT * FROM search_jobs ORDER BY created_at DESC LIMIT 1").fetchone()
        return self._decode_job(row) if row else {}

    def list_jobs(self, limit: int = 100) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 500))
        with self._lock, self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM search_jobs ORDER BY created_at DESC LIMIT ?", (safe_limit,)
            ).fetchall()
        return [self._decode_job(row) for row in rows]

    @staticmethod
    def _decode_job(row: sqlite3.Row) -> dict[str, Any]:
        data = dict(row)
        try:
            data["request"] = json.loads(data.pop("request_json"))
        except (json.JSONDecodeError, TypeError):
            data["request"] = {}
            data.pop("request_json", None)
        return data

    def set_setting(self, key: str, value: Any) -> None:
        encoded = json.dumps(value, ensure_ascii=False)
        with self._lock, self.connect() as conn:
            conn.execute(
                """
                INSERT INTO settings(setting_key, setting_value, updated_at)
                VALUES(?,?,?)
                ON CONFLICT(setting_key) DO UPDATE SET
                    setting_value=excluded.setting_value,
                    updated_at=excluded.updated_at
                """,
                (key, encoded, utc_now()),
            )

    def get_setting(self, key: str, default: Any = None) -> Any:
        with self._lock, self.connect() as conn:
            row = conn.execute("SELECT setting_value FROM settings WHERE setting_key=?", (key,)).fetchone()
        if not row:
            return default
        try:
            return json.loads(row[0])
        except json.JSONDecodeError:
            return default

    def all_settings(self) -> dict[str, Any]:
        with self._lock, self.connect() as conn:
            rows = conn.execute("SELECT setting_key, setting_value FROM settings").fetchall()
        settings: dict[str, Any] = {}
        for row in rows:
            try:
                settings[row[0]] = json.loads(row[1])
            except json.JSONDecodeError:
                continue
        return settings

    def reset_active_jobs(self, reason: str = "Reset by user") -> int:
        """Clear only active desktop jobs. Creator data is never deleted."""
        with self._lock, self.connect() as conn:
            cursor = conn.execute(
                """
                UPDATE search_jobs
                SET status='interrupted', completed_at=?, progress=0,
                    message=?, error_text=?
                WHERE status IN ('queued', 'running', 'stopping')
                """,
                (utc_now(), reason, reason),
            )
            return int(cursor.rowcount)

    def clear_runtime_history(self) -> None:
        with self._lock, self.connect() as conn:
            conn.execute("DELETE FROM search_jobs")
