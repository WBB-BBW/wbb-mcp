"""Optional user-facing delivery location; keep the job database in its original workspace."""

import os
import shutil
import uuid
from pathlib import Path

from .runtime import sha


def archive_path(job: Path, prefix: str) -> Path:
    configured = os.environ.get("CREATIVE_DELIVERY_ROOT")
    suffix = uuid.uuid4().hex[:12]
    folder = job
    if configured:
        folder = Path(configured).expanduser().resolve() / job.name / suffix
        folder.mkdir(parents=True, exist_ok=False)
    return folder / (prefix + suffix + ".zip")


def export_outputs(job: Path, outputs: dict, archive: Path) -> dict:
    if not os.environ.get("CREATIVE_DELIVERY_ROOT"):
        return {}
    exported = {}
    for relative, record in outputs.items():
        source = job / "output" / relative
        if source.is_symlink() or not source.resolve().is_relative_to(
            (job / "output").resolve()
        ):
            raise ValueError("Invalid delivery output path")
        digest = record["sha256"] if isinstance(record, dict) else record
        if sha(source) != digest:
            raise ValueError("Output changed before delivery export: " + relative)
        target = archive.parent / "output" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        if sha(target) != digest:
            raise ValueError("Delivery copy failed verification: " + relative)
        exported[relative] = str(target)
    return exported
