"""Durable run ownership and dispatch guards; no liveness or automatic retry claims."""

import json
import os
import uuid
from datetime import datetime, timezone
from . import identity
from .runtime import write_json, sha


def now():
    return datetime.now(timezone.utc).isoformat()


def begin(path, data, operation="render"):
    if (
        data.get("job_schema_version", 1) > 2
        or data.get("export_contract_version", 1) > 3
    ):
        raise ValueError("Unsupported future job/export contract")
    run_id = uuid.uuid4().hex
    folder = path / "runs"
    folder.mkdir(exist_ok=True)
    value = dict(
        schema_version=1,
        job_id=path.name,
        run_id=run_id,
        instance_id=identity.INSTANCE_ID,
        build_id=identity.BUILD_ID,
        pid=os.getpid(),
        started_at=now(),
        operation=operation,
        output=str(path / "output"),
        phase="started",
        finished_at=None,
    )
    write_json(folder / (run_id + ".json"), value)
    data["current_run_id"] = run_id
    return value


def finish(path, run, phase, error=None):
    run.update(phase=phase, finished_at=now(), error=error)
    write_json(path / "runs" / (run["run_id"] + ".json"), run)


def inspect(path, data):
    run_id = data.get("current_run_id")
    run = None
    if run_id:
        if len(run_id) != 32 or any(c not in "0123456789abcdef" for c in run_id):
            raise ValueError("Invalid saved run identity")
        file = path / "runs" / (run_id + ".json")
        if file.is_symlink() or file.parent.is_symlink():
            raise ValueError("Invalid saved run record")
        if file.is_file():
            run = json.loads(file.read_text())
    classification = {
        "prepared": "not_started",
        "completed": "completed_pending_review",
        "uncertain": "native_result_uncertain",
        "failed": "failed",
    }.get(data["status"], "native_execution_unresolved")
    if data["status"] == "failed" and run and run["phase"] == "postprocessing_failed":
        classification = "native_complete_postprocessing_failed"
    if (
        data["status"] == "running"
        and run
        and run["instance_id"] != identity.INSTANCE_ID
    ):
        classification = "interrupted_or_foreign_instance"
    cancel = path / "client-cancellation.json"
    return dict(
        classification=classification,
        run=run,
        client_cancellation=json.loads(cancel.read_text())
        if cancel.is_file() and not cancel.is_symlink()
        else None,
        safe_to_relaunch=False,
        prepared_request_requires_native_preflight=data["status"] == "prepared",
        scope="Recorded ownership only; foreign instance, PID exit and lock release do not prove Adobe stopped",
    )


def dispatch(marker, output, output_key):
    """Must run under native lock immediately before dispatch. Survives service exit."""
    output = output.resolve()
    record = dict(
        schema_version=1,
        run_id=uuid.uuid4().hex,
        job_id=output.parent.name,
        instance_id=identity.INSTANCE_ID,
        started_at=now(),
        pid=os.getpid(),
        reason="native dispatch pending; no automatic retry",
        **{output_key: str(output)},
    )
    jobfile = output.parent / "job.json"
    if jobfile.is_file():
        record["parent_run_id"] = json.loads(jobfile.read_text()).get("current_run_id")
    # Also preserve a receipt in the job; a marker can outlive the service process.
    with marker.open("x") as f:
        json.dump(record, f)
        f.flush()
        os.fsync(f.fileno())
    write_json(output / "native-dispatch.json", record)
    return record


def acknowledge(marker, output, record):
    """Remove our own guard only after a bound native verification report returned."""
    report = output / "native-report.json"
    if report.is_symlink() or not report.is_file():
        return False
    data = json.loads(report.read_text(encoding="utf-8-sig"))
    if data.get("status") not in ("success", "error", "failed"):
        return False
    if json.loads(marker.read_text()).get("run_id") != record["run_id"]:
        raise ValueError("Native guard belongs to another run")
    write_json(
        output / "native-dispatch.json",
        {**record, "returned_at": now(), "report_sha256": sha(report)},
    )
    marker.unlink()
    return True


def postprocess_complete(path):
    report = path / "output/native-report.json"
    if report.is_symlink() or not report.is_file():
        return False
    try:
        data = json.loads(report.read_text(encoding="utf-8-sig"))
        return data.get("status") == "success" and data.get("reopened") is True
    except (OSError, ValueError):
        return False
