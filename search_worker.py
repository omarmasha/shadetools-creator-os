from __future__ import annotations

import ctypes
import json
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from app_state import AppStateStore, BASE_DIR, EXCEL_PATH, RUNTIME_DIR, utc_now
from search_request import SearchRequest

INSPECT_RE = re.compile(r"^\[(\d+)/(\d+)\]\s+(?:Inspecting|Reusing saved)\s+([^:]+):\s*(.*)$")
LINKED_RE = re.compile(r"^\[Linked\s+(\d+)/(\d+)\]\s+(?:Inspecting|Reusing saved)\s+([^:]+):\s*(.*)$")
EVIDENCE_RE = re.compile(r"^\[Evidence\s+(\d+)/(\d+)\]\s+Verifying country/contact:\s*(.*)$")
UNIQUE_RE = re.compile(r"Unique initial profile candidates:\s*(\d+)", re.I)
PROFILES_RE = re.compile(r"Profiles inspected:\s*(\d+)", re.I)
CREATORS_RE = re.compile(r"Creators after cross-platform grouping:\s*(\d+)", re.I)
SELECTED_RE = re.compile(r"Selected batch:\s*(\d+)", re.I)
API_KEY_RE = re.compile(r"AIza[0-9A-Za-z_-]{20,}")
QUERY_KEY_RE = re.compile(r"([?&](?:key|api_key)=)[^&\s]+", re.I)




class _IO_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_uint64),
        ("WriteOperationCount", ctypes.c_uint64),
        ("OtherOperationCount", ctypes.c_uint64),
        ("ReadTransferCount", ctypes.c_uint64),
        ("WriteTransferCount", ctypes.c_uint64),
        ("OtherTransferCount", ctypes.c_uint64),
    ]


class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", ctypes.c_uint32),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", ctypes.c_uint32),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", ctypes.c_uint32),
        ("SchedulingClass", ctypes.c_uint32),
    ]


class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
        ("IoInfo", _IO_COUNTERS),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class WindowsKillOnCloseJob:
    """Attach a child process to a Windows Job Object.

    If the desktop process closes or crashes, Windows terminates the search
    subprocess instead of leaving an invisible orphan that keeps writing to the
    database.
    """

    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
    JobObjectExtendedLimitInformation = 9

    def __init__(self, process: subprocess.Popen[str]):
        self.handle = None
        if os.name != "nt":
            return
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateJobObjectW.restype = ctypes.c_void_p
        kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
        kernel32.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
        kernel32.SetInformationJobObject.restype = ctypes.c_bool
        kernel32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        kernel32.AssignProcessToJobObject.restype = ctypes.c_bool
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_bool
        handle = kernel32.CreateJobObjectW(None, None)
        if not handle:
            return
        info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = self.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        ok = kernel32.SetInformationJobObject(
            handle,
            self.JobObjectExtendedLimitInformation,
            ctypes.byref(info),
            ctypes.sizeof(info),
        )
        if not ok or not kernel32.AssignProcessToJobObject(handle, ctypes.c_void_p(int(process._handle))):
            kernel32.CloseHandle(handle)
            return
        self.handle = handle

    def close(self) -> None:
        if self.handle and os.name == "nt":
            ctypes.windll.kernel32.CloseHandle(self.handle)
            self.handle = None


def safe_line(text: str) -> str:
    text = API_KEY_RE.sub("[API_KEY_HIDDEN]", text)
    return QUERY_KEY_RE.sub(r"\1[API_KEY_HIDDEN]", text)


def python_console_executable() -> str:
    """Return python.exe even when the desktop app runs with pythonw.exe."""
    executable = Path(sys.executable)
    if executable.name.casefold() == "pythonw.exe":
        sibling = executable.with_name("python.exe")
        if sibling.exists():
            return str(sibling)
    return str(executable)


class SearchWorker:
    def __init__(
        self,
        store: AppStateStore,
        base_dir: Path = BASE_DIR,
        process_factory: Callable[..., subprocess.Popen[str]] = subprocess.Popen,
    ):
        self.store = store
        self.base_dir = Path(base_dir)
        self.process_factory = process_factory
        self._lock = threading.RLock()
        self._processes: dict[str, subprocess.Popen[str]] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._initial_total: dict[str, int] = {}

    def build_command(self, request: SearchRequest) -> list[str]:
        countries = ",".join(spec.raw_input or spec.name for spec in request.countries)
        platforms = ",".join(request.platforms)
        niches = ",".join(request.niches)
        command = [
            python_console_executable(),
            str(self.base_dir / "main.py"),
            "run",
            "--target", str(request.target),
            "--countries", countries,
            "--platforms", platforms,
            "--niches", niches,
            "--youtube-results", str(request.youtube_results),
            "--web-results", str(request.web_results),
            "--max-profiles", str(request.max_profiles),
            "--evidence-budget", str(request.evidence_budget),
            "--tiktok-mode", request.tiktok_mode,
            "--seeds", str(self.base_dir / "seeds.csv"),
            "--output-dir", str(self.base_dir / "output"),
        ]
        if not request.exclude_previous:
            command.append("--allow-repeat")
        return command

    def start(self, request: SearchRequest) -> dict[str, Any]:
        with self._lock:
            active = self.store.active_job()
            if active:
                return {
                    "ok": False,
                    "error": "A search is already running.",
                    "active_job": active,
                }
            job_id = f"{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}"
            runtime_dir = self.base_dir / "runtime"
            runtime_dir.mkdir(parents=True, exist_ok=True)
            log_path = runtime_dir / f"{job_id}.log"
            request_dict = {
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
            self.store.create_job(job_id, request_dict, str(log_path))
            thread = threading.Thread(
                target=self._run,
                args=(job_id, request, log_path),
                name=f"ShadeToolsSearch-{job_id}",
                daemon=True,
            )
            self._threads[job_id] = thread
            thread.start()
            return {"ok": True, "job_id": job_id, "job": self.store.get_job(job_id)}

    def _run(self, job_id: str, request: SearchRequest, log_path: Path) -> None:
        command = self.build_command(request)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        self.store.update_job(
            job_id,
            status="running",
            started_at=utc_now(),
            message="Starting creator search…",
            progress=0,
        )
        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        creationflags = 0
        if os.name == "nt":
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        windows_job = None
        try:
            process = self.process_factory(
                command,
                cwd=self.base_dir,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=env,
                creationflags=creationflags,
            )
            windows_job = WindowsKillOnCloseJob(process)
            with self._lock:
                self._processes[job_id] = process

            with log_path.open("w", encoding="utf-8") as log:
                log.write("ShadeTools Creator OS search log\n")
                log.write(json.dumps({"request": self.store.get_job(job_id).get("request", {})}, ensure_ascii=False) + "\n\n")
                if process.stdout is not None:
                    for raw in iter(process.stdout.readline, ""):
                        line = safe_line(raw.rstrip("\r\n"))
                        if not line:
                            continue
                        log.write(line + "\n")
                        log.flush()
                        self._parse_progress(job_id, line)
                exit_code = process.wait()

            current = self.store.get_job(job_id)
            if current.get("status") in {"stopping", "cancelled"}:
                self.store.update_job(
                    job_id,
                    status="cancelled",
                    completed_at=utc_now(),
                    message="Search cancelled. Saved creator data was kept.",
                    exit_code=exit_code,
                )
            elif exit_code == 0:
                self.store.update_job(
                    job_id,
                    status="completed",
                    completed_at=utc_now(),
                    progress=100,
                    message="Search finished successfully.",
                    output_excel=str(self.base_dir / "output" / "shadetools_creator_leads_v2.xlsx"),
                    exit_code=0,
                )
            else:
                tail = self.read_log(job_id, max_lines=30)
                self.store.update_job(
                    job_id,
                    status="failed",
                    completed_at=utc_now(),
                    message="Search stopped because the engine reported an error.",
                    error_text="\n".join(tail[-12:]),
                    exit_code=exit_code,
                )
        except Exception as error:
            self.store.update_job(
                job_id,
                status="failed",
                completed_at=utc_now(),
                message="Search could not start.",
                error_text=f"{type(error).__name__}: {safe_line(str(error))}",
                exit_code=-1,
            )
        finally:
            if windows_job is not None:
                windows_job.close()
            with self._lock:
                self._processes.pop(job_id, None)
                self._threads.pop(job_id, None)
                self._initial_total.pop(job_id, None)

    def _parse_progress(self, job_id: str, line: str) -> None:
        unique = UNIQUE_RE.search(line)
        if unique:
            total = max(1, int(unique.group(1)))
            self._initial_total[job_id] = total
            self.store.update_job(job_id, total=total, current=0, progress=2, message=f"Found {total} profile candidates.")
            return

        inspect = INSPECT_RE.search(line)
        if inspect:
            current, total = int(inspect.group(1)), int(inspect.group(2))
            platform, username = inspect.group(3).strip(), inspect.group(4).strip()
            progress = min(88, max(3, (current / max(total, 1)) * 82))
            self.store.update_job(
                job_id,
                current=current,
                total=total,
                progress=round(progress, 1),
                message=f"Checking {platform}: {username}",
            )
            return

        linked = LINKED_RE.search(line)
        if linked:
            current, total = int(linked.group(1)), int(linked.group(2))
            initial = self._initial_total.get(job_id, 0)
            combined_current = initial + current
            combined_total = initial + total
            platform, username = linked.group(3).strip(), linked.group(4).strip()
            progress = min(94, 84 + (current / max(total, 1)) * 10)
            self.store.update_job(
                job_id,
                current=combined_current,
                total=combined_total,
                progress=round(progress, 1),
                message=f"Cross-checking linked {platform}: {username}",
            )
            return

        evidence = EVIDENCE_RE.search(line)
        if evidence:
            current, total = int(evidence.group(1)), int(evidence.group(2))
            name = evidence.group(3).strip()
            progress = min(96, 94 + (current / max(total, 1)) * 2)
            self.store.update_job(
                job_id, progress=round(progress, 1),
                message=f"Verifying base country and contact: {name}",
            )
            return

        profiles = PROFILES_RE.search(line)
        if profiles:
            self.store.update_job(job_id, profiles_count=int(profiles.group(1)), progress=95, message="Grouping profiles into creators…")
            return
        creators = CREATORS_RE.search(line)
        if creators:
            self.store.update_job(job_id, creators_count=int(creators.group(1)), progress=97, message="Scoring and verifying creators…")
            return
        selected = SELECTED_RE.search(line)
        if selected:
            self.store.update_job(job_id, selected_count=int(selected.group(1)), progress=99, message="Writing the final Excel report…")
            return
        if line.startswith("YouTube search") or line.startswith("Web search"):
            self.store.update_job(job_id, message=line)
        elif "Reusing saved" in line:
            self.store.update_job(job_id, message=line)
        elif line == "Finished.":
            self.store.update_job(job_id, progress=99, message="Finalizing results…")

    def cancel(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            process = self._processes.get(job_id)
        job = self.store.get_job(job_id)
        if not job:
            return {"ok": False, "error": "Search job not found."}
        if job.get("status") not in AppStateStore.ACTIVE_STATUSES:
            return {"ok": False, "error": "This search is not running."}
        self.store.update_job(job_id, status="stopping", message="Stopping search safely…")
        if process is not None:
            try:
                process.terminate()
                process.wait(timeout=5)
            except Exception:
                try:
                    process.kill()
                except Exception:
                    pass
        self.store.update_job(
            job_id,
            status="cancelled",
            completed_at=utc_now(),
            message="Search cancelled. Saved creator records were kept.",
        )
        return {"ok": True}

    def reset(self) -> dict[str, Any]:
        with self._lock:
            job_ids = list(self._processes)
        for job_id in job_ids:
            self.cancel(job_id)
        changed = self.store.reset_active_jobs("Search state reset. Creator data was kept.")
        return {"ok": True, "jobs_reset": changed}

    def read_log(self, job_id: str, max_lines: int = 120) -> list[str]:
        job = self.store.get_job(job_id)
        path = Path(job.get("log_file") or "")
        if not path.is_file():
            return []
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return []
        return [safe_line(line) for line in lines[-max(1, min(max_lines, 500)):]]
