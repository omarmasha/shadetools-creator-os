from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path
from urllib.parse import urlparse
from typing import Any

from dotenv import load_dotenv

from app_state import AppStateStore, BASE_DIR, EXCEL_PATH, OUTPUT_DIR
from country_utils import display_country_list, resolve_country, resolve_countries
from creator_repository import CreatorRepository
from search_request import SearchRequest, normalize_niches, normalize_platforms
from search_worker import SearchWorker, python_console_executable

APP_VERSION = "6.2.2"


def _open_path(path: Path) -> bool:
    path = Path(path)
    if not path.exists():
        return False
    try:
        if os.name == "nt":
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
        return True
    except OSError:
        return False


class DesktopAPI:
    """Python API exposed only to the local native pywebview window."""

    def __init__(self):
        load_dotenv(BASE_DIR / ".env")
        self._store = AppStateStore()
        self._repository = CreatorRepository()
        self._worker = SearchWorker(self._store)
        self._window = None
        self._maximized = False
        self._lock = threading.RLock()

    def _attach_window(self, window: Any) -> None:
        """Attach the native window without exposing it through the JS bridge."""
        self._window = window


    def healthcheck(self) -> dict[str, Any]:
        return {"ok": True, "version": APP_VERSION}

    def client_log(self, level: str, message: str, details: str = "") -> dict[str, Any]:
        safe_level = str(level or "info").strip().casefold()
        safe_message = str(message or "Frontend message")[:1000]
        safe_details = str(details or "")[:5000]
        logger = logging.getLogger("shadetools.frontend")
        log_method = getattr(logger, safe_level, logger.info) if safe_level in {"debug", "info", "warning", "error", "critical"} else logger.info
        log_method("%s%s", safe_message, f" | {safe_details}" if safe_details else "")
        return {"ok": True}

    def bootstrap(self) -> dict[str, Any]:
        try:
            counts = self._repository.counts()
            latest = self._store.latest_job()
            active = self._store.active_job()
            settings = self._store.all_settings()
            api_key = os.getenv("YOUTUBE_API_KEY", "").strip()
            return {
                "ok": True,
                "version": APP_VERSION,
                "counts": counts,
                "latest_job": latest,
                "active_job": active,
                "settings": settings,
                "youtube_key_configured": bool(api_key and api_key != "PASTE_YOUR_KEY_HERE"),
                "defaults": {
                    "target": 50,
                    "countries": "UAE, Qatar, KSA",
                    "platforms": ["YouTube", "Instagram", "TikTok", "Twitch"],
                    "niches": "Gaming, Technology, Lifestyle",
                    "tiktok_mode": "discovery",
                    "exclude_previous": True,
                },
            }
        except Exception as error:
            return {"ok": False, "error": f"{type(error).__name__}: {error}"}

    def validate_target(self, value: Any) -> dict[str, Any]:
        try:
            target = int(str(value).strip())
            if not 1 <= target <= 500:
                raise ValueError("Enter a number from 1 to 500.")
            return {"ok": True, "value": target, "display": f"{target} creators"}
        except (TypeError, ValueError):
            return {"ok": False, "error": "Enter a whole number from 1 to 500."}

    def validate_countries(self, value: Any) -> dict[str, Any]:
        try:
            specs = resolve_countries(str(value or ""))
            return {
                "ok": True,
                "inputs": [spec.raw_input or spec.name for spec in specs],
                "codes": [spec.code for spec in specs],
                "names": [spec.name for spec in specs],
                "display": display_country_list(specs),
            }
        except ValueError as error:
            return {"ok": False, "error": str(error)}

    def validate_platforms(self, value: Any) -> dict[str, Any]:
        try:
            raw = value
            if isinstance(value, str) and value.strip().casefold() in {"all", "default", "all platforms"}:
                raw = None
            platforms = normalize_platforms(raw)
            return {"ok": True, "value": list(platforms), "display": ", ".join(platforms)}
        except ValueError as error:
            return {"ok": False, "error": str(error)}

    def validate_niches(self, value: Any) -> dict[str, Any]:
        try:
            niches = normalize_niches(value)
            return {"ok": True, "value": list(niches), "display": ", ".join(niches)}
        except ValueError as error:
            return {"ok": False, "error": str(error)}

    def validate_speed(self, value: Any) -> dict[str, Any]:
        raw = str(value or "").strip().casefold()
        aliases = {
            "fast": "Fast", "fast mode": "Fast",
            "balanced": "Balanced", "balanced (recommended)": "Balanced", "recommended": "Balanced",
            "deep": "Deep", "deep verification": "Deep",
        }
        mode = aliases.get(raw)
        if not mode:
            return {"ok": False, "error": "Choose Fast, Balanced, or Deep."}
        return {"ok": True, "value": mode, "display": mode}

    def validate_request(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            request = self._request_from_payload(payload)
            if "YouTube" in request.platforms:
                key = os.getenv("YOUTUBE_API_KEY", "").strip()
                if not key or key == "PASTE_YOUR_KEY_HERE":
                    return {
                        "ok": False,
                        "error": "YouTube is selected, but the YouTube API key is missing from .env.",
                        "code": "youtube_key_missing",
                    }
            return {"ok": True, "request": self._request_to_dict(request)}
        except (TypeError, ValueError) as error:
            return {"ok": False, "error": str(error)}

    def start_search(self, payload: dict[str, Any]) -> dict[str, Any]:
        validation = self.validate_request(payload)
        if not validation.get("ok"):
            return validation
        try:
            request = self._request_from_payload(payload)
            result = self._worker.start(request)
            if result.get("ok"):
                self._store.set_setting("last_search", self._request_to_dict(request))
            return result
        except Exception as error:
            return {"ok": False, "error": f"{type(error).__name__}: {error}"}

    def get_job(self, job_id: str) -> dict[str, Any]:
        job = self._store.get_job(str(job_id))
        if not job:
            return {"ok": False, "error": "Search job not found."}
        job["logs"] = self._worker.read_log(str(job_id), max_lines=80)
        job["counts"] = self._repository.counts()
        return {"ok": True, "job": job}

    def latest_job(self) -> dict[str, Any]:
        job = self._store.latest_job()
        if not job:
            return {"ok": True, "job": {}}
        job["logs"] = self._worker.read_log(job["job_id"], max_lines=60)
        return {"ok": True, "job": job}

    def list_jobs(self, limit: int = 100) -> dict[str, Any]:
        return {"ok": True, "jobs": self._store.list_jobs(limit)}

    def cancel_search(self, job_id: str) -> dict[str, Any]:
        return self._worker.cancel(str(job_id))

    def reset_search_state(self) -> dict[str, Any]:
        return self._worker.reset()

    def dashboard_data(self) -> dict[str, Any]:
        return {
            "ok": True,
            "counts": self._repository.counts(),
            "recent": self._repository.recent_creators(8),
            "latest_job": self._store.latest_job(),
        }

    def list_creators(self, filters: dict[str, Any] | None = None) -> dict[str, Any]:
        filters = filters or {}
        try:
            records = self._repository.list_creators(
                status=str(filters.get("status") or ""),
                search=str(filters.get("search") or ""),
                country=str(filters.get("country") or ""),
                tier=str(filters.get("tier") or ""),
                platform=str(filters.get("platform") or ""),
                limit=int(filters.get("limit") or 250),
                offset=int(filters.get("offset") or 0),
            )
            return {
                "ok": True,
                "creators": records,
                "filters": self._repository.distinct_filters(),
            }
        except Exception as error:
            return {"ok": False, "error": f"{type(error).__name__}: {error}"}

    def get_creator(self, creator_key: str) -> dict[str, Any]:
        creator = self._repository.get_creator(str(creator_key))
        return {"ok": bool(creator), "creator": creator, "error": "Creator not found." if not creator else ""}

    def update_creator(self, creator_key: str, updates: dict[str, Any]) -> dict[str, Any]:
        updated = self._repository.update_creator(str(creator_key), updates or {})
        return {"ok": updated, "error": "Creator could not be updated." if not updated else ""}

    def verify_creator(self, creator_key: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Save an explicit operator verification for country and/or contact.

        This is intentionally separate from automatic evidence so the audit trail
        remains clear. It cannot bypass follower, activity, identity, or content
        requirements when deciding Outreach Ready status.
        """
        creator = self._repository.get_creator(str(creator_key))
        if not creator:
            return {"ok": False, "error": "Creator not found."}
        payload = payload or {}
        updates: dict[str, Any] = {}
        audit_notes: list[str] = []

        country_raw = str(payload.get("country") or "").strip()
        if country_raw:
            try:
                spec = resolve_country(country_raw)
            except ValueError as error:
                return {"ok": False, "error": str(error)}
            updates.update({
                "country_code": spec.code,
                "base_country": spec.name,
                "country_confidence": "Manually verified by ShadeTools operator",
                "country_basis": str(payload.get("country_basis") or "Operator checked official/public sources").strip(),
                "country_sources": max(2, int(creator.get("country_sources") or 0)),
            })
            audit_notes.append(f"Base country manually verified as {spec.name}")

        contact_type = str(payload.get("contact_type") or "").strip()
        contact_value = str(payload.get("contact") or "").strip()
        contact_url = str(payload.get("contact_url") or "").strip()
        if contact_type or contact_value:
            allowed_contact_types = {
                "Email", "WhatsApp", "Phone", "Contact form", "Instagram DM",
                "TikTok DM", "Twitch profile", "Telegram", "Management",
            }
            if not contact_type or not contact_value:
                return {"ok": False, "error": "Enter both a contact type and contact value."}
            if contact_type not in allowed_contact_types:
                return {"ok": False, "error": "Choose a supported contact type."}
            if contact_type == "Email":
                contact_value = contact_value.casefold()
                if not re.fullmatch(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", contact_value, re.I):
                    return {"ok": False, "error": "Enter a valid business email address."}
            if contact_type in {"Contact form", "Instagram DM", "TikTok DM", "Twitch profile", "Management"}:
                candidate_url = contact_url or contact_value
                parsed = urlparse(candidate_url)
                if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                    return {"ok": False, "error": f"{contact_type} requires a valid public URL."}
                contact_url = candidate_url
            if contact_url:
                parsed_source = urlparse(contact_url)
                if parsed_source.scheme not in {"http", "https"} or not parsed_source.hostname:
                    return {"ok": False, "error": "Contact source must be a valid public URL."}
            updates.update({
                "primary_contact_type": contact_type,
                "primary_contact": contact_value,
                "primary_contact_url": contact_url,
                "contact_verification": "Manually verified by ShadeTools operator",
                "contact_sources": max(1, int(creator.get("contact_sources") or 0)),
                "contact_ready": True,
            })
            if contact_type == "Email":
                updates.update({
                    "business_email": contact_value,
                    "email_verification": "Manually verified by ShadeTools operator",
                    "email_sources": max(1, int(creator.get("email_sources") or 0)),
                })
            audit_notes.append(f"{contact_type} manually verified")

        if not updates:
            return {"ok": False, "error": "Add a country or contact verification first."}

        merged = dict(creator)
        merged.update(updates)
        strict_other_checks = (
            merged.get("tier") in {"Low", "Mid", "High"}
            and int(merged.get("identity_confidence") or 0) >= 75
            and merged.get("content_status") == "Pass"
            and merged.get("activity_status") in {"Highly active", "Active", "Semi-active"}
        )
        country_ready = bool(merged.get("base_country")) and (
            str(merged.get("country_confidence") or "").startswith("Confirmed")
            or str(merged.get("country_confidence") or "").startswith("Manually verified")
        )
        if strict_other_checks and country_ready and bool(merged.get("contact_ready")):
            updates["record_status"] = "Outreach Ready"
            updates["review_notes"] = "Manual country/contact verification completed; all remaining strict checks passed."
        else:
            updates["record_status"] = "Needs Review" if merged.get("record_status") != "Rejected" else "Rejected"
            existing = str(creator.get("review_notes") or "").strip()
            updates["review_notes"] = "; ".join(filter(None, [existing, *audit_notes]))

        ok = self._repository.update_creator(str(creator_key), updates)
        return {"ok": ok, "creator": self._repository.get_creator(str(creator_key)) if ok else {}, "error": "Could not save verification." if not ok else ""}

    def save_setting(self, key: str, value: Any) -> dict[str, Any]:
        safe_keys = {"compact_mode", "animations", "default_tiktok_mode", "default_exclude_previous"}
        if key not in safe_keys:
            return {"ok": False, "error": "Unsupported setting."}
        self._store.set_setting(key, value)
        return {"ok": True}

    def open_excel(self) -> dict[str, Any]:
        return {"ok": _open_path(EXCEL_PATH), "error": "No Excel report exists yet." if not EXCEL_PATH.exists() else ""}

    def open_output_folder(self) -> dict[str, Any]:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        return {"ok": _open_path(OUTPUT_DIR)}

    def open_external(self, url: str) -> dict[str, Any]:
        url = str(url or "").strip()
        if not url.startswith(("https://", "http://")):
            return {"ok": False, "error": "Invalid link."}
        try:
            webbrowser.open(url, new=2)
            return {"ok": True}
        except Exception as error:
            return {"ok": False, "error": str(error)}

    def export_existing(self, target: int = 50) -> dict[str, Any]:
        try:
            target = max(1, min(int(target), 500))
            command = [
                python_console_executable(), str(BASE_DIR / "main.py"), "export",
                "--target", str(target), "--output-dir", str(OUTPUT_DIR),
            ]
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
            completed = subprocess.run(
                command,
                cwd=BASE_DIR,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=creationflags,
                timeout=180,
            )
            return {
                "ok": completed.returncode == 0,
                "message": completed.stdout[-2000:],
                "error": "Export failed." if completed.returncode else "",
            }
        except Exception as error:
            return {"ok": False, "error": f"{type(error).__name__}: {error}"}

    def window_minimize(self) -> dict[str, Any]:
        if self._window:
            self._window.minimize()
        return {"ok": True}

    def window_toggle_maximize(self) -> dict[str, Any]:
        if self._window:
            if self._maximized:
                self._window.restore()
            else:
                self._window.maximize()
            self._maximized = not self._maximized
        return {"ok": True, "maximized": self._maximized}

    def window_close(self) -> dict[str, Any]:
        with self._lock:
            active = self._store.active_job()
            # Search process is intentionally allowed to be cancelled cleanly before close.
            if active:
                self._worker.cancel(active["job_id"])
            if self._window:
                self._window.destroy()
        return {"ok": True}

    @staticmethod
    def _request_to_dict(request: SearchRequest) -> dict[str, Any]:
        return {
            "target": request.target,
            "countries": [spec.name for spec in request.countries],
            "country_inputs": list(request.country_inputs),
            "platforms": list(request.platforms),
            "niches": list(request.niches),
            "youtube_results": request.youtube_results,
            "web_results": request.web_results,
            "max_profiles": request.max_profiles,
            "evidence_budget": request.evidence_budget,
            "tiktok_mode": request.tiktok_mode,
            "exclude_previous": request.exclude_previous,
            "strict_email": request.strict_email,
            "strict_country": request.strict_country,
        }

    @staticmethod
    def _request_from_payload(payload: dict[str, Any]) -> SearchRequest:
        payload = payload or {}
        target = int(payload.get("target") or 50)
        # Scale breadth with the requested batch while staying inside API/runtime limits.
        youtube_results = int(payload.get("youtube_results") or max(5, min(30, (target + 3) // 4)))
        web_results = int(payload.get("web_results") if payload.get("web_results") is not None else 4)
        max_profiles = int(payload.get("max_profiles") or max(40, min(800, target * 4)))
        evidence_budget = int(payload.get("evidence_budget") if payload.get("evidence_budget") is not None else max(30, min(160, target * 2)))
        return SearchRequest.create(
            target=target,
            countries=payload.get("countries") or "UAE, Qatar, KSA",
            platforms=payload.get("platforms") or None,
            niches=payload.get("niches") or None,
            youtube_results=youtube_results,
            web_results=web_results,
            max_profiles=max_profiles,
            evidence_budget=evidence_budget,
            tiktok_mode=str(payload.get("tiktok_mode") or "discovery"),
            exclude_previous=bool(payload.get("exclude_previous", True)),
            strict_email=bool(payload.get("strict_email", True)),
            strict_country=bool(payload.get("strict_country", True)),
        )
