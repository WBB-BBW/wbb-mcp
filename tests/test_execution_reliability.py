"""Fault injection only; these tests never start Adobe."""

import asyncio
import fcntl
import json
import subprocess
import sys
import threading
import pytest
from conversation_skills_mcp.execution import (
    begin,
    finish,
    inspect,
    dispatch,
    acknowledge,
)
from conversation_skills_mcp.runtime import write_json, sha
from test_styled_lettering import fixture, complete_fixture


def test_process_exit_leaves_guard_and_saved_run_blocks_relaunch(tmp_path):
    store, spec = fixture(tmp_path)
    job = store.prepare_styled(spec)
    p = store.job(job["job_id"])
    marker = tmp_path / "pending.json"
    code = """import json,os,sys
from pathlib import Path
from conversation_skills_mcp.execution import begin,dispatch
from conversation_skills_mcp.runtime import write_json
p=Path(sys.argv[1]);d=json.loads((p/'job.json').read_text());begin(p,d);d['status']='running';write_json(p/'job.json',d)
(p/'output').mkdir();dispatch(Path(sys.argv[2]),p/'output','output_dir');os._exit(17)
"""
    result = subprocess.run(
        [sys.executable, "-c", code, str(p), str(marker)], capture_output=True
    )
    assert result.returncode == 17, result.stderr
    saved = json.loads((p / "job.json").read_text())
    state = inspect(p, saved)
    assert state["classification"] == "interrupted_or_foreign_instance"
    assert not state["safe_to_relaunch"] and state["run"]["finished_at"] is None
    assert marker.is_file()
    with pytest.raises(FileExistsError):
        dispatch(marker, p / "output", "output_dir")
    with pytest.raises(ValueError, match="attempted"):
        store.render(job["job_id"])


def test_receipt_cannot_acknowledge_other_run_or_missing_report(tmp_path):
    out = tmp_path / "output"
    out.mkdir()
    marker = tmp_path / "guard"
    receipt = dispatch(marker, out, "output_dir")
    before = marker.read_bytes()
    assert not acknowledge(marker, out, receipt) and marker.read_bytes() == before
    write_json(out / "native-report.json", {"status": "success", "reopened": True})
    with pytest.raises(ValueError, match="another run"):
        acknowledge(marker, out, {**receipt, "run_id": "different"})
    assert acknowledge(marker, out, receipt) and not marker.exists()
    saved = json.loads((out / "native-dispatch.json").read_text())
    assert saved["report_sha256"] == sha(out / "native-report.json")


def test_two_processes_cannot_acquire_same_native_lock(tmp_path, monkeypatch):
    import conversation_skills_mcp.photoshop as ps

    monkeypatch.setattr(ps, "_LOCK_DIR", tmp_path)
    code = """import sys
from pathlib import Path
import conversation_skills_mcp.photoshop as p
p._LOCK_DIR=Path(sys.argv[1])
try:
 with p._photoshop_lock():sys.exit(10)
except RuntimeError:sys.exit(20)
"""
    with ps._photoshop_lock():
        r = subprocess.run([sys.executable, "-c", code, str(tmp_path)])
        assert r.returncode == 20
    assert subprocess.run([sys.executable, "-c", code, str(tmp_path)]).returncode == 10


def test_duplicate_job_lock_blocks_recovery_before_native_lock(tmp_path, monkeypatch):
    from conversation_skills_mcp.recovery import recover
    import conversation_skills_mcp.photoshop as ps

    store, spec = fixture(tmp_path)
    job = store.prepare_styled(spec)
    p = store.job(job["job_id"])

    def forbidden():
        raise AssertionError("Native lock acquired before busy job lock")

    monkeypatch.setattr(ps, "_photoshop_lock", forbidden)
    with (p / "job.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(ValueError, match="executing"):
            recover(store, job["job_id"])


def test_notify_failure_and_cancellation_do_not_stop_worker(tmp_path):
    from conversation_skills_mcp.progress import execute

    store, spec = fixture(tmp_path)
    job = store.prepare_styled(spec)
    p = store.job(job["job_id"])
    started = threading.Event()
    release = threading.Event()
    done = threading.Event()

    class Context:
        async def report_progress(self, **kwargs):
            raise RuntimeError("disconnected transport")

    def operation(_):
        started.set()
        release.wait(3)
        done.set()
        return {"status": "completed"}

    async def run():
        task = asyncio.create_task(execute(store, job["job_id"], operation, Context()))
        await asyncio.to_thread(started.wait, 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not done.is_set()
        assert (
            json.loads((p / "client-cancellation.json").read_text())["native_stopped"]
            is False
        )
        release.set()
        assert await asyncio.to_thread(done.wait, 2)

    asyncio.run(run())


def test_postprocess_failed_run_requires_matching_receipt(tmp_path, monkeypatch):
    import conversation_skills_mcp.photoshop as ps
    from conversation_skills_mcp.recovery import inspect as eligibility

    monkeypatch.setattr(ps, "_LOCK_DIR", tmp_path / "locks")
    store, spec = fixture(tmp_path)
    job = store.prepare_styled(spec)
    p = store.job(job["job_id"])
    complete_fixture(store, job)
    data = json.loads((p / "job.json").read_text())
    run = begin(p, data)
    data["status"] = "failed"
    write_json(p / "job.json", data)
    write_json(p / "output/native-report.json", {"status": "success", "reopened": True})
    finish(p, run, "postprocessing_failed")
    assert inspect(p, data)["classification"] == "native_complete_postprocessing_failed"
    assert not eligibility(store, job["job_id"])["eligible"]
    receipt = dict(
        parent_run_id=run["run_id"],
        job_id=job["job_id"],
        returned_at="test",
        report_sha256=sha(p / "output/native-report.json"),
    )
    write_json(p / "output/native-dispatch.json", receipt)
    assert eligibility(store, job["job_id"])["eligible"]
    (p / "output/native-report.json").write_text(
        '{"status":"success","reopened":true,"changed":true}'
    )
    assert not eligibility(store, job["job_id"])["eligible"]


def test_refresh_migration_preserves_parent_and_rejects_future_schema(tmp_path):
    from conversation_skills_mcp.refresh import prepare

    store, spec = fixture(tmp_path)
    job = store.prepare_styled(spec)
    p = store.job(job["job_id"])
    complete_fixture(store, job)
    before = {str(f.relative_to(p)): sha(f) for f in p.rglob("*") if f.is_file()}
    child = prepare(store, job["job_id"])
    c = json.loads((store.job(child["job_id"]) / "job.json").read_text())
    assert c["migration"]["parent_job_sha256"] == before["job.json"]
    assert c["migration"]["review_inherited"] is False and c["status"] == "prepared"
    assert before == {
        str(f.relative_to(p)): sha(f) for f in p.rglob("*") if f.is_file()
    }
    data = json.loads((p / "job.json").read_text())
    data["job_schema_version"] = 999
    write_json(p / "job.json", data)
    with pytest.raises(ValueError, match="future"):
        prepare(store, job["job_id"])


def test_timeout_guard_preserves_identity_and_stops_second_dispatch(
    tmp_path, monkeypatch
):
    import conversation_skills_mcp.photoshop as ps

    monkeypatch.setattr(ps, "_LOCK_DIR", tmp_path / "locks")
    monkeypatch.setattr(ps, "probe", lambda: {"status": "available"})
    calls = []

    def timeout(*args):
        calls.append(True)
        raise subprocess.TimeoutExpired("fault injection", 1)

    monkeypatch.setattr(ps, "_run_script_file", timeout)
    store, spec = fixture(tmp_path)
    job = store.prepare_styled(spec)
    with pytest.raises(RuntimeError):
        store.render(job["job_id"])
    saved = json.loads((store.job(job["job_id"]) / "job.json").read_text())
    assert saved["status"] == "uncertain"
    marker = json.loads((tmp_path / "locks/photoshop-uncertain.json").read_text())
    assert marker["instance_id"] and marker["parent_run_id"] == saved["current_run_id"]
    second = store.prepare_styled(spec)
    with pytest.raises(RuntimeError):
        store.render(second["job_id"])
    assert len(calls) == 1


def test_notification_error_is_nonfatal(tmp_path):
    from conversation_skills_mcp.progress import execute

    store, spec = fixture(tmp_path)
    job = store.prepare_styled(spec)
    p = store.job(job["job_id"])
    (p / "output").mkdir()
    write_json(p / "output/native-progress.json", dict(stage="test", at_ms=1))
    release = threading.Event()
    notified = threading.Event()

    class Context:
        async def report_progress(self, **kwargs):
            notified.set()
            release.set()
            raise RuntimeError("notification disconnected")

    def operation(_):
        assert release.wait(2)
        return {"status": "completed"}

    result = asyncio.run(execute(store, job["job_id"], operation, Context()))
    assert notified.is_set() and result["status"] == "completed"
