from pathlib import Path

from app_state import AppStateStore


def test_stale_active_jobs_are_reset_on_restart(tmp_path: Path):
    path = tmp_path / "state.db"
    store = AppStateStore(path)
    store.create_job("job1", {"target": 50}, str(tmp_path / "job.log"))
    store.update_job("job1", status="running")
    assert store.active_job()["job_id"] == "job1"

    restarted = AppStateStore(path)
    assert restarted.active_job() == {}
    assert restarted.get_job("job1")["status"] == "interrupted"


def test_reset_does_not_delete_history(tmp_path: Path):
    store = AppStateStore(tmp_path / "state.db")
    store.create_job("job2", {"target": 10}, str(tmp_path / "job.log"))
    store.update_job("job2", status="running")
    assert store.reset_active_jobs() == 1
    assert store.get_job("job2")["status"] == "interrupted"
    assert len(store.list_jobs()) == 1
