from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from app_state import CREATOR_DB_PATH, EXCEL_PATH


class CreatorRepository:
    def __init__(self, path: Path = CREATOR_DB_PATH):
        self.path = Path(path)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=30000")
        return conn

    def exists(self) -> bool:
        return self.path.exists()

    def counts(self) -> dict[str, int]:
        result = {
            "creators": 0,
            "outreach_ready": 0,
            "needs_review": 0,
            "rejected": 0,
            "low_tier": 0,
            "mid_tier": 0,
            "high_tier": 0,
            "selected_total": 0,
            "runs": 0,
            "duplicates_blocked": 0,
            "country_verified": 0,
            "contact_ready": 0,
            "missing_country": 0,
            "missing_contact": 0,
        }
        if not self.path.exists():
            return result
        try:
            with self._connect() as conn:
                tables = {
                    row[0]
                    for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                }
                if "creators" in tables:
                    creator_rows = conn.execute("SELECT * FROM creators").fetchall()
                    result["creators"] = len(creator_rows)
                    for row in creator_rows:
                        raw = dict(row)
                        try:
                            data = json.loads(raw.get("data_json") or "{}")
                        except json.JSONDecodeError:
                            data = {}
                        status = raw.get("record_status") or data.get("record_status") or ""
                        tier = raw.get("tier") or data.get("tier") or ""
                        if status == "Outreach Ready":
                            result["outreach_ready"] += 1
                        elif status == "Needs Review":
                            result["needs_review"] += 1
                        elif status == "Rejected":
                            result["rejected"] += 1
                        if tier == "Low":
                            result["low_tier"] += 1
                        elif tier == "Mid":
                            result["mid_tier"] += 1
                        elif tier == "High":
                            result["high_tier"] += 1
                        confidence = str(data.get("country_confidence") or "")
                        verified_country = confidence.startswith(("Confirmed", "Manually verified")) and bool(data.get("base_country"))
                        ready_contact = bool(data.get("contact_ready")) and bool(data.get("primary_contact"))
                        result["country_verified"] += int(verified_country)
                        result["contact_ready"] += int(ready_contact)
                        result["missing_country"] += int(not verified_country)
                        result["missing_contact"] += int(not ready_contact)
                if "selections" in tables:
                    result["selected_total"] = conn.execute(
                        "SELECT COUNT(DISTINCT creator_key) FROM selections"
                    ).fetchone()[0]
                if "runs" in tables:
                    result["runs"] = conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
                if "selected_fingerprints" in tables:
                    result["duplicates_blocked"] = conn.execute("SELECT COUNT(*) FROM selected_fingerprints").fetchone()[0]
        except sqlite3.Error:
            return result
        return result

    def list_creators(
        self,
        status: str = "",
        search: str = "",
        country: str = "",
        tier: str = "",
        platform: str = "",
        limit: int = 250,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        safe_limit = max(1, min(int(limit), 1000))
        safe_offset = max(0, int(offset))
        clauses: list[str] = []
        params: list[Any] = []
        if status:
            clauses.append("record_status=?")
            params.append(status)
        if tier:
            clauses.append("tier=?")
            params.append(tier)
        if platform:
            clauses.append("primary_platform=?")
            params.append(platform)
        if country:
            clauses.append("country_code=?")
            params.append(country.upper())
        if search:
            clauses.append("(LOWER(creator_name) LIKE ? OR LOWER(business_email) LIKE ? OR LOWER(data_json) LIKE ?)")
            needle = f"%{search.casefold()}%"
            params.extend([needle, needle, needle])
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        query = (
            "SELECT * FROM creators" + where +
            " ORDER BY CASE record_status WHEN 'Outreach Ready' THEN 0 WHEN 'Needs Review' THEN 1 ELSE 2 END, "
            "primary_followers DESC, checked_at DESC LIMIT ? OFFSET ?"
        )
        params.extend([safe_limit, safe_offset])
        try:
            with self._connect() as conn:
                rows = conn.execute(query, params).fetchall()
        except sqlite3.Error:
            return []
        return [self._row_to_creator(row) for row in rows]

    def recent_creators(self, limit: int = 8) -> list[dict[str, Any]]:
        return self.list_creators(limit=limit)

    @staticmethod
    def _row_to_creator(row: sqlite3.Row) -> dict[str, Any]:
        raw = dict(row)
        try:
            data = json.loads(raw.get("data_json") or "{}")
        except json.JSONDecodeError:
            data = {}
        for field in (
            "creator_key", "creator_name", "country_code", "tier", "primary_platform",
            "primary_followers", "business_email", "record_status", "availability_confirmed",
            "collaboration_status", "outreach_status", "assigned_to", "last_contact_date",
            "next_action", "notes", "checked_at",
        ):
            if field in raw:
                data[field] = raw[field]
        return data

    def get_creator(self, creator_key: str) -> dict[str, Any]:
        if not self.path.exists():
            return {}
        try:
            with self._connect() as conn:
                row = conn.execute("SELECT * FROM creators WHERE creator_key=?", (creator_key,)).fetchone()
        except sqlite3.Error:
            return {}
        return self._row_to_creator(row) if row else {}

    def update_creator(self, creator_key: str, updates: dict[str, Any]) -> bool:
        """Update workflow fields and approved manual verification overrides.

        Creator evidence remains in data_json. Manual overrides are explicit and
        never silently replace the public evidence audit trail.
        """
        if not self.path.exists():
            return False
        workflow_fields = {
            "availability_confirmed", "collaboration_status", "outreach_status", "assigned_to",
            "last_contact_date", "next_action", "notes",
        }
        data_fields = {
            "base_country", "country_code", "country_confidence", "country_basis", "country_sources",
            "primary_contact_type", "primary_contact", "primary_contact_url",
            "contact_verification", "contact_sources", "contact_ready",
            "business_email", "email_verification", "email_sources",
            "record_status", "review_notes",
        }
        safe_updates = {key: value for key, value in (updates or {}).items() if key in workflow_fields | data_fields}
        if not safe_updates:
            return False
        try:
            with self._connect() as conn:
                row = conn.execute("SELECT * FROM creators WHERE creator_key=?", (creator_key,)).fetchone()
                if not row:
                    return False
                raw = dict(row)
                try:
                    data = json.loads(raw.get("data_json") or "{}")
                except json.JSONDecodeError:
                    data = {}
                data.update({key: value for key, value in safe_updates.items() if key in data_fields})

                assignments = ["data_json=?"]
                params: list[Any] = [json.dumps(data, ensure_ascii=False)]
                for key in workflow_fields:
                    if key in safe_updates:
                        assignments.append(f"{key}=?")
                        params.append(str(safe_updates[key] or ""))
                # Keep indexed/searchable columns synchronized with manual overrides.
                for key in ("country_code", "record_status", "business_email"):
                    if key in safe_updates:
                        assignments.append(f"{key}=?")
                        params.append(str(safe_updates[key] or ""))
                params.append(creator_key)
                cursor = conn.execute(
                    f"UPDATE creators SET {', '.join(assignments)} WHERE creator_key=?", params
                )
                conn.commit()
                return cursor.rowcount > 0
        except sqlite3.Error:
            return False

    def distinct_filters(self) -> dict[str, list[str]]:
        result = {"countries": [], "tiers": [], "platforms": [], "statuses": []}
        if not self.path.exists():
            return result
        try:
            with self._connect() as conn:
                result["countries"] = [r[0] for r in conn.execute(
                    "SELECT DISTINCT country_code FROM creators WHERE country_code<>'' ORDER BY country_code"
                ).fetchall()]
                result["tiers"] = [r[0] for r in conn.execute(
                    "SELECT DISTINCT tier FROM creators WHERE tier<>'' ORDER BY tier"
                ).fetchall()]
                result["platforms"] = [r[0] for r in conn.execute(
                    "SELECT DISTINCT primary_platform FROM creators WHERE primary_platform<>'' ORDER BY primary_platform"
                ).fetchall()]
                result["statuses"] = [r[0] for r in conn.execute(
                    "SELECT DISTINCT record_status FROM creators WHERE record_status<>'' ORDER BY record_status"
                ).fetchall()]
        except sqlite3.Error:
            pass
        return result

    @property
    def excel_exists(self) -> bool:
        return EXCEL_PATH.exists()
