import time
from pathlib import Path

from app_state import AppStateStore
from search_request import SearchRequest
from search_worker import SearchWorker, safe_line


def test_api_keys_are_redacted():
    line = "https://youtube.googleapis.com/x?key=AIza" "Syabcdefghijklmnopqrstuvwxyz12345&alt=json"
    cleaned = safe_line(line)
    assert "AIza" not in cleaned
    assert "[API_KEY_HIDDEN]" in cleaned


def test_worker_runs_engine_hidden_and_tracks_progress(tmp_path: Path):
    engine = tmp_path / "main.py"
    engine.write_text(
        """
import time
print('Unique initial profile candidates: 3', flush=True)
for i, name in enumerate(['alpha','beta','gamma'], 1):
    print(f'[{i}/3] Inspecting YouTube: {name}', flush=True)
    time.sleep(0.03)
print('Profiles inspected: 3', flush=True)
print('Creators after cross-platform grouping: 3', flush=True)
print('Selected batch: 2', flush=True)
print('Finished.', flush=True)
""",
        encoding="utf-8",
    )
    (tmp_path / "seeds.csv").write_text("url,country,followers\n", encoding="utf-8")
    store = AppStateStore(tmp_path / "state.db")
    worker = SearchWorker(store, base_dir=tmp_path)
    request = SearchRequest.create(target=2, countries="UAE", platforms="YouTube", niches="Gaming", max_profiles=10)
    result = worker.start(request)
    assert result["ok"]
    job_id = result["job_id"]
    deadline = time.time() + 10
    while time.time() < deadline:
        job = store.get_job(job_id)
        if job.get("status") in {"completed", "failed", "cancelled"}:
            break
        time.sleep(0.05)
    job = store.get_job(job_id)
    assert job["status"] == "completed", job
    assert job["progress"] == 100
    assert job["profiles_count"] == 3
    assert job["creators_count"] == 3
    assert job["selected_count"] == 2


def test_only_one_job_can_run(tmp_path: Path):
    engine = tmp_path / "main.py"
    engine.write_text("import time; print('Unique initial profile candidates: 1', flush=True); time.sleep(1)", encoding="utf-8")
    (tmp_path / "seeds.csv").write_text("url,country,followers\n", encoding="utf-8")
    store = AppStateStore(tmp_path / "state.db")
    worker = SearchWorker(store, base_dir=tmp_path)
    req = SearchRequest.create(target=1, countries="Qatar", platforms="YouTube", niches="Lifestyle", max_profiles=5)
    first = worker.start(req)
    second = worker.start(req)
    assert first["ok"] is True
    assert second["ok"] is False
    worker.cancel(first["job_id"])
