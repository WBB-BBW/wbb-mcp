"""Create a traceable new Photoshop source version for current export contracts."""

import json
from .models import Poster, StyledLettering
from .runtime import sha, write_json
from .lettering import LetteringStore


def prepare(store, job_id):
    data = json.loads((store.job(job_id) / "job.json").read_text())
    if (
        data.get("job_schema_version", 1) > 2
        or data.get("export_contract_version", 1) > 3
    ):
        raise ValueError(
            "Unsupported future job/export contract; use its matching runtime"
        )
    parent_bytes = (store.job(job_id) / "job.json").read_bytes()
    parent_hash = sha(store.job(job_id) / "job.json")
    if (
        data.get("kind", "poster") not in ("poster", "styled-lettering")
        or store.verify(job_id)["status"] != "completed"
    ):
        raise ValueError("Only completed Photoshop sources can be refreshed")
    for aid, digest in data["input_hashes"].items():
        if sha(store.asset(aid)) != digest:
            raise ValueError("Parent input changed")
    if data.get("kind") == "styled-lettering":
        value = data["lettering"]
        value["style"] = "custom"
        value["reference_asset_ids"] = data["reference_asset_ids"]
        result = LetteringStore(store.root).prepare_styled(
            StyledLettering.model_validate(value)
        )
    else:
        result = store.prepare(Poster.model_validate(data["spec"]))
    path = store.job(result["job_id"])
    child = json.loads((path / "job.json").read_text())
    child.update(
        parent_job_id=job_id,
        revision=dict(kind="refresh_native_exports", layout_changes=False),
        job_schema_version=2,
        migration=dict(
            from_job_schema=data.get("job_schema_version", 1),
            to_job_schema=2,
            from_export_contract=data.get("export_contract_version", 1),
            to_export_contract=3,
            parent_job_sha256=parent_hash,
            review_inherited=False,
        ),
    )
    write_json(path / "job.json", child)
    if (store.job(job_id) / "job.json").read_bytes() != parent_bytes:
        raise ValueError("Parent changed during migration; child requires inspection")
    return dict(
        **result,
        parent_job_id=job_id,
        notice="New rendering/review required. Legacy random textures cannot be reconstructed exactly; a fixed-seed baseline begins with this version.",
    )
