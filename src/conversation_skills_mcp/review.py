"""Client visual observations bound to exact references, specification and outputs.

This records inspection, not an autonomous image judge or a similarity score.
"""

import hashlib
import json
import uuid
from datetime import datetime, timezone

from .models import VisualReview
from .runtime import Store, sha, write_json


def packet(store: Store, job_id: str):
    path = store.job(job_id)
    data = json.loads((path / "job.json").read_text())
    if data.get("kind") in ("vector", "lettering"):
        from .vector_runtime import VectorStore

        checked = VectorStore(store.root).verify_vector(job_id, include_review=False)
    else:
        checked = store.verify(job_id, include_review=False)
    if checked["status"] != "completed":
        raise ValueError(
            "Visual inspection requires completed, structurally verified output"
        )
    for asset, digest in data["input_hashes"].items():
        if sha(store.asset(asset)) != digest:
            raise ValueError("Reference/input changed after preparation")
    for name, digest in data.get("review_evidence", {}).items():
        file = path / name
        if not file.is_file() or sha(file) != digest:
            raise ValueError("Review evidence changed or missing")
    for source in data.get("review_evidence_sources", []):
        parent_file = store.job(source["job_id"]) / "output" / source["output"]
        if not parent_file.is_file() or sha(parent_file) != source["sha256"]:
            raise ValueError("Parent comparison source changed or missing")
    binding = {
        key: data.get(key)
        for key in (
            "job_id",
            "spec",
            "input_hashes",
            "outputs",
            "lettering",
            "reference_asset_ids",
            "parent_job_id",
            "repeat_map",
            "review_evidence",
        )
    }
    # Keep pre-0.5.1 review tokens valid when they have no parent comparison.
    if "review_evidence_sources" in data:
        binding["review_evidence_sources"] = data["review_evidence_sources"]
    if data.get("review_geometry_required"):
        binding["geometry_report"] = data.get("geometry_report")
    token = hashlib.sha256(
        json.dumps(binding, sort_keys=True, ensure_ascii=True).encode()
    ).hexdigest()
    references = data.get("reference_asset_ids", [])
    if not references and data["spec"].get("reference_asset_id"):
        references = [data["spec"]["reference_asset_id"]]
    return {
        "job_id": job_id,
        "token": token,
        "preview": checked["preview"],
        "expected_copy": {
            "lettering": data.get("lettering", {}).get("text"),
            "supporting_text": data["spec"].get("texts", []),
        },
        "references": [
            {"path": str(store.asset(a)), "sha256": data["input_hashes"][a]}
            for a in references
        ],
        "source_assets": [
            {"path": str(store.asset(a)), "sha256": digest}
            for a, digest in data["input_hashes"].items()
        ],
        "glyphs": data.get("lettering", {}).get("glyphs", []),
        "repeat_map": data.get("repeat_map", []),
        "geometry_report": data.get("geometry_report"),
        "evidence": [
            {"path": str(path / name), "sha256": digest}
            for name, digest in data.get("review_evidence", {}).items()
        ],
        "inspection": "Actually view the preview and reference images. Record concrete observations for every criterion. Any failed criterion blocks delivery. No measured similarity percentage is implied.",
        "criteria": sorted(VisualReview.model_fields.keys() - {"token", "reviewer"}),
    }


def status(store: Store, job_id: str):
    path = store.job(job_id)
    latest = path / "visual-review.json"
    if not latest.exists():
        return "not_reviewed"
    review = json.loads(latest.read_text())
    current = packet(store, job_id)
    if review["token"] != current["token"]:
        return "stale"
    return review["decision"]


def record(store: Store, job_id: str, review: VisualReview):
    current = packet(store, job_id)
    if review.token != current["token"]:
        raise ValueError("Review token is stale or belongs to another artifact")
    data = review.model_dump(mode="json")
    criteria = set(data) - {"token", "reviewer"}
    data.update(
        decision="passed" if all(data[k]["passed"] for k in criteria) else "rejected",
        job_id=job_id,
        recorded_at=datetime.now(timezone.utc).isoformat(),
        review_type="client/user observations; not an automatic style score",
    )
    path = store.job(job_id)
    write_json(path / ("visual-review-" + uuid.uuid4().hex + ".json"), data)
    write_json(path / "visual-review.json", data)
    return {
        "status": data["decision"],
        "job_id": job_id,
        "delivery_ready": data["decision"] == "passed",
    }


def require_pass(store: Store, job_id: str):
    data = json.loads((store.job(job_id) / "job.json").read_text())
    if data.get("review_required") and status(store, job_id) != "passed":
        raise ValueError(
            "Delivery blocked: inspect get_review_packet and record_visual_review with passing observations first"
        )
