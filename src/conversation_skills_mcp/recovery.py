"""Postprocessing recovery never relaunches Adobe or clears uncertain-run markers."""

import json
import fcntl
from PIL import Image
from .runtime import sha, write_json


def inspect(store, job_id):
    from .photoshop import _LOCK_DIR

    p = store.job(job_id)
    data = json.loads((p / "job.json").read_text())
    if data.get("kind", "poster") not in ("poster", "styled-lettering"):
        return dict(eligible=False, reason="Only Photoshop postprocessing is supported")
    if (p / "output/native-report.json").is_file() and not (
        p / "output/native-report.json"
    ).is_symlink():
        try:
            report = json.loads(
                (p / "output/native-report.json").read_text(encoding="utf-8-sig")
            )
            if not isinstance(report, dict):
                report = {}
        except (OSError, ValueError):
            report = {}
    else:
        report = {}
    receipt_path = p / "output/native-dispatch.json"
    receipt_bound = not data.get("current_run_id")
    if receipt_path.is_file() and not receipt_path.is_symlink():
        try:
            receipt = json.loads(receipt_path.read_text())
            receipt_bound = (
                receipt.get("parent_run_id") == data.get("current_run_id")
                and receipt.get("job_id") == job_id
                and receipt.get("report_sha256") == sha(p / "output/native-report.json")
                and bool(receipt.get("returned_at"))
            )
        except (OSError, ValueError):
            receipt_bound = False
    eligible = (
        receipt_bound
        and data["status"] == "failed"
        and report.get("status") == "success"
        and report.get("reopened") is True
        and not (_LOCK_DIR / "photoshop-uncertain.json").exists()
    )
    return dict(
        eligible=eligible,
        ownership_receipt_bound=receipt_bound,
        status=data["status"],
        native_verified=report.get("status") == "success"
        and report.get("reopened") is True,
        reason="Recover only complete native results after a postprocessing failure; running/uncertain jobs remain blocked",
    )


def recover(store, job_id):
    from .photoshop import _photoshop_lock

    p = store.job(job_id)
    with (p / "job.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("Job is still executing") from None
        with _photoshop_lock():
            if not inspect(store, job_id)["eligible"]:
                raise ValueError("Not eligible for postprocessing recovery")
            data = json.loads((p / "job.json").read_text())
            for aid, digest in data["input_hashes"].items():
                if sha(store.asset(aid)) != digest:
                    raise ValueError("Input changed")
            for file in (p / "output").rglob("*.png"):
                with Image.open(file) as im:
                    if im.size != (data["spec"]["width"], data["spec"]["height"]):
                        raise ValueError("Native PNG canvas mismatch")
            report = json.loads(
                (p / "output/native-report.json").read_text(encoding="utf-8-sig")
            )
            if [report.get("width"), report.get("height")] != [
                data["spec"]["width"],
                data["spec"]["height"],
            ]:
                raise ValueError("Native report canvas mismatch")
            from .execution import now
            from .identity import INSTANCE_ID
            from uuid import uuid4

            attempt = dict(
                recovery_id=uuid4().hex,
                instance_id=INSTANCE_ID,
                started_at=now(),
                native_run_id=data.get("current_run_id"),
                native_relaunched=False,
            )
            write_json(
                p / "postprocess-recovery.json", {**attempt, "status": "running"}
            )
            try:
                result = store.finalize(job_id)
            except Exception as error:
                data.update(status="failed", error=str(error))
                write_json(p / "job.json", data)
                write_json(
                    p / "postprocess-recovery.json",
                    {
                        **attempt,
                        "status": "failed",
                        "error": str(error),
                        "finished_at": now(),
                    },
                )
                raise
            write_json(
                p / "postprocess-recovery.json",
                dict(
                    **attempt,
                    status="completed",
                    finished_at=now(),
                    previous_status="failed",
                    result_status=result["status"],
                ),
            )
            return result
