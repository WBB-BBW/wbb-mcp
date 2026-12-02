"""Bounded read-only evidence; file completion never proves native execution stopped."""

import hashlib
import json
from pathlib import Path
from . import identity
from .runtime import sha


def read_record(path):
    try:
        if (
            path.is_symlink()
            or not path.is_file()
            or path.stat().st_size > 2 * 1024 * 1024
        ):
            return {"state": "missing_or_invalid"}
        raw = path.read_bytes()
        data = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(data, dict):
            return {"state": "invalid_record_type"}
        return {
            "state": "read",
            "sha256": hashlib.sha256(raw).hexdigest(),
            "data": data,
        }
    except (OSError, ValueError):
        return {"state": "unreadable"}


def _summary(record, fields):
    if "data" not in record:
        return record
    return {
        **record,
        "data": {
            k: (v[:2048] if isinstance(v, str) else v)
            for k in fields
            if isinstance((v := record["data"].get(k)), (str, int, float, bool))
            or (k in record["data"] and v is None)
        },
    }


def inspect_illustrator(store, state):
    marker = state / "illustrator-uncertain.json"
    original = read_record(marker)
    result = dict(
        marker_path=str(marker),
        marker=_summary(
            original,
            (
                "schema_version",
                "run_id",
                "job_id",
                "instance_id",
                "started_at",
                "pid",
                "reason",
                "output",
                "parent_run_id",
            ),
        ),
        native_execution="unknown",
        safe_to_retry=False,
        marker_cleared=False,
        classification="missing_or_invalid_marker",
        snapshot_consistent=False,
    )
    data = original.get("data", {})
    if not isinstance(data.get("output"), str):
        return result
    output = Path(data["output"])
    jobs = store.root / "jobs"
    if (
        output.name != "output"
        or output.parent.parent != jobs
        or len(output.parent.name) != 32
        or any(c not in "0123456789abcdef" for c in output.parent.name)
        or any(p.is_symlink() for p in (jobs, output.parent, output))
    ):
        return {
            **result,
            "ownership": "unverified_output_path",
            "classification": "foreign_output_path",
        }
    job = read_record(output.parent / "job.json")
    receipt = read_record(output / "native-dispatch.json")
    report = read_record(output / "native-report.json")
    j, r, n = (v.get("data", {}) for v in (job, receipt, report))
    missing = [
        k
        for k in ("job_id", "instance_id", "run_id", "started_at", "parent_run_id")
        if not data.get(k)
    ]
    conflicts = []
    if data.get("job_id") and data["job_id"] != output.parent.name:
        conflicts.append("marker_job_id")
    if j.get("job_id") != output.parent.name:
        conflicts.append("job_identity")
    if data.get("parent_run_id") and j.get("current_run_id") != data["parent_run_id"]:
        conflicts.append("job_current_run")
    for key in (
        "job_id",
        "run_id",
        "instance_id",
        "started_at",
        "parent_run_id",
        "output",
    ):
        if data.get(key) is not None and r.get(key) != data[key]:
            conflicts.append("receipt_" + key)
    result.update(
        ownership="configured_workspace",
        job_id=output.parent.name,
        instance_relation="same_instance"
        if data.get("instance_id") == identity.INSTANCE_ID
        else "other_or_unknown_instance",
        job=_summary(job, ("job_id", "kind", "status", "current_run_id", "error")),
        native_dispatch=_summary(
            receipt,
            (
                "run_id",
                "parent_run_id",
                "instance_id",
                "job_id",
                "output",
                "started_at",
                "returned_at",
                "report_sha256",
            ),
        ),
        native_report=_summary(
            report,
            (
                "status",
                "stage",
                "reopened",
                "illustrator_version",
                "width",
                "height",
                "semantic_groups",
                "path_count",
                "raster_items",
                "placed_items",
            ),
        ),
        missing_identity=missing,
        identity_conflicts=conflicts,
    )
    artifacts = {}
    for name in ("artwork.ai", "artwork.pdf", "artwork.svg"):
        p = output / name
        try:
            if p.is_file() and not p.is_symlink():
                artifacts[name] = {"bytes": p.stat().st_size, "sha256": sha(p)}
        except OSError:
            artifacts[name] = {"state": "unreadable"}
    result["artifacts"] = artifacts
    # A second observation prevents a changed marker/job/receipt/report being presented as one run.
    stable = all(
        read_record(p) == before
        for p, before in (
            (marker, original),
            (output.parent / "job.json", job),
            (output / "native-dispatch.json", receipt),
            (output / "native-report.json", report),
        )
    )
    result["snapshot_consistent"] = stable
    complete_files = all(
        artifacts.get(k, {}).get("bytes", 0) > 0 for k in ("artwork.ai", "artwork.pdf")
    )
    if not stable:
        classification = "evidence_changed_during_read"
    elif conflicts:
        classification = "identity_conflict"
    elif missing or receipt["state"] != "read":
        classification = "legacy_or_incomplete_identity"
    elif n.get("status") == "success" and n.get("reopened") is True and complete_files:
        classification = "late_native_success_candidate"
    elif n.get("status") in ("error", "failed"):
        classification = "native_error_reported"
    elif n:
        classification = "partial_native_evidence"
    else:
        classification = "awaiting_native_evidence"
    result.update(
        classification=classification,
        next_action={
            "late_native_success_candidate": "Inspect Adobe terminal state and validate artifact contents; no automatic acknowledgement or relaunch",
            "identity_conflict": "Inspect conflicting run ownership before any recovery",
            "evidence_changed_during_read": "Read evidence again; do not act on this snapshot",
        }.get(
            classification,
            "Inspect native application and run evidence; do not relaunch",
        ),
        scope="Read-only file evidence; candidate is not recovered/completed, PID or report is not proof Adobe stopped",
    )
    return result
