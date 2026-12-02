from pathlib import Path
import pytest
from test_styled_lettering import fixture, complete_fixture, review_for
from conversation_skills_mcp.evidence import build
from conversation_skills_mcp.models import ReviewEvidence
from conversation_skills_mcp.review import packet, record
from conversation_skills_mcp.runtime import sha


def test_new_evidence_invalidates_old_review_and_binds_boards(tmp_path, monkeypatch):
    monkeypatch.setenv("CREATIVE_DELIVERY_ROOT", str(tmp_path / "delivery"))
    store, spec = fixture(tmp_path)
    job = store.prepare_styled(spec)
    complete_fixture(store, job)
    old = packet(store, job["job_id"])
    record(store, job["job_id"], review_for(old))
    reference = job["references"][0]["asset_id"]
    source = store.asset(reference)
    digest = sha(source)
    r = build(
        store,
        job["job_id"],
        ReviewEvidence(
            reference_asset_id=reference,
            regions=[
                dict(
                    label="母版",
                    reference_box=[0, 0, 100, 100],
                    output_box=[0, 0, 80, 80],
                )
            ],
        ),
    )
    assert sha(source) == digest
    assert any(name.endswith("region-01.png") for name in r["files"])
    p = packet(store, job["job_id"])
    assert p["token"] != old["token"] and p["evidence"]
    with pytest.raises(ValueError, match="stale"):
        record(store, job["job_id"], review_for(old))
    record(store, job["job_id"], review_for(p))
    import zipfile

    with zipfile.ZipFile(store.package(job["job_id"])["path"]) as archive:
        assert all(name in archive.namelist() for name in r["files"])
    board = Path(p["evidence"][0]["path"])
    board.write_bytes(board.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="evidence changed"):
        store.package(job["job_id"])


def test_evidence_rejects_unfrozen_reference_and_bad_crop(tmp_path):
    store, spec = fixture(tmp_path)
    job = store.prepare_styled(spec)
    complete_fixture(store, job)
    with pytest.raises(ValueError, match="frozen"):
        build(
            store, job["job_id"], ReviewEvidence(reference_asset_id="a" * 24 + ".png")
        )
    with pytest.raises(ValueError, match="outside"):
        build(
            store,
            job["job_id"],
            ReviewEvidence(
                reference_asset_id=job["references"][0]["asset_id"],
                regions=[
                    dict(
                        label="bad",
                        reference_box=[0, 0, 5000, 5000],
                        output_box=[0, 0, 20, 20],
                    )
                ],
            ),
        )
    assert not (store.job(job["job_id"]) / "evidence").exists()


def test_revision_difference_binds_parent_and_does_not_stretch_canvas(tmp_path):
    from PIL import Image
    from conversation_skills_mcp.models import LetteringRevision
    from conversation_skills_mcp.runtime import write_json
    import json

    store, spec = fixture(tmp_path)
    parent = store.prepare_styled(spec)
    complete_fixture(store, parent)
    child = store.revise(
        parent["job_id"], LetteringRevision(changes=[dict(id="p2", hue=10)])
    )
    complete_fixture(store, child)
    path = store.job(child["job_id"])
    file = path / "output/poster.png"
    Image.new("RGB", (200, 120), "red").save(file)
    data = json.loads((path / "job.json").read_text())
    data["outputs"]["poster.png"] = {"sha256": sha(file), "bytes": file.stat().st_size}
    write_json(path / "job.json", data)
    ref = child["references"][0]["asset_id"]
    result = build(store, child["job_id"], ReviewEvidence(reference_asset_id=ref))
    assert result["parent_comparison"]["changed_pixels"] == 24000
    assert any(n.endswith("revision-difference.png") for n in result["files"])
    packet(store, child["job_id"])
    oldfile = store.job(parent["job_id"]) / "output/poster.png"
    oldfile.write_bytes(oldfile.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="Parent comparison source changed"):
        packet(store, child["job_id"])
