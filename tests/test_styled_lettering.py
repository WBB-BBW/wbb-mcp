import json
from pathlib import Path
import zipfile

import pytest
from PIL import Image, ImageDraw
from pydantic import ValidationError

from conversation_skills_mcp.lettering import LetteringStore
from conversation_skills_mcp.models import (
    StyledLettering,
    LetteringRevision,
    VisualReview,
)
from conversation_skills_mcp.review import packet, record
from conversation_skills_mcp.runtime import sha, write_json


def fixture(tmp_path):
    store = LetteringStore(tmp_path / "store")
    source = tmp_path / "glyph.png"
    image = Image.new("RGBA", (40, 60))
    ImageDraw.Draw(image).rounded_rectangle((3, 3, 36, 56), 10, fill="#1234bb")
    image.save(source)
    asset = store.import_asset(str(source))["asset_id"]
    reference = tmp_path / "reference.png"
    image.resize((200, 200)).save(reference)
    ref = store.import_asset(str(reference))["asset_id"]
    spec = StyledLettering(
        reference_asset_ids=[ref, ref],
        text="PP",
        width=200,
        height=120,
        glyphs=[
            dict(id="p1", character="P", asset_id=asset, x=10, y=10, width=40),
            dict(id="p2", character="P", asset_id=asset, x=80, y=10, width=40),
        ],
    )
    return store, spec


def complete_fixture(store, job):
    """Storage/review test evidence only; this fixture never claims native rendering."""
    path = store.job(job["job_id"])
    out = path / "output"
    out.mkdir()
    (out / "poster.psd").write_bytes(b"8BPS-unit-test-fixture")
    Image.new("RGBA", (200, 120), "white").save(out / "poster.png")
    data = json.loads((path / "job.json").read_text())
    for asset in data["spec"]["assets"] + data["spec"].get("texts", []):
        folder = out / "objects"
        folder.mkdir(exist_ok=True)
        Image.new("RGBA", (200, 120), "blue").save(folder / (asset["id"] + ".png"))
    for index, glyph in enumerate(data.get("lettering", {}).get("glyphs", [])):
        folder = out / "glyphs"
        folder.mkdir(exist_ok=True)
        sample = Image.new("RGBA", (200, 120))
        ImageDraw.Draw(sample).rectangle(
            (10 + index * 60, 10, 40 + index * 60, 70), fill="blue"
        )
        sample.save(folder / (glyph["id"] + ".png"))
    write_json(out / "native-report.json", {"test_fixture": True})
    write_json(path / "native-result.json", {"test_fixture": True})
    data = json.loads((path / "job.json").read_text())
    data.update(
        status="completed",
        # This synthetic storage/review fixture represents the old native export
        # contract. New recomposition gates have their own coherent PNG fixtures.
        export_contract_version=2,
        outputs={
            str(p.relative_to(out)): {"sha256": sha(p), "bytes": p.stat().st_size}
            for p in out.rglob("*")
            if p.is_file()
        },
    )
    write_json(path / "job.json", data)


def review_for(p, passed=True):
    return VisualReview.model_validate(
        {
            "token": p["token"],
            "reviewer": "client-visual-inspection",
            **{
                key: {
                    "passed": passed,
                    "observation": "Unit test observation; not a real visual endorsement",
                }
                for key in p["criteria"]
            },
        }
    )


def test_exact_text_repeats_and_bounded_material_inputs(tmp_path):
    store, spec = fixture(tmp_path)
    value = spec.model_dump()
    value["glyphs"][1]["id"] = "p1"
    with pytest.raises(ValidationError, match="unique"):
        StyledLettering.model_validate(value)
    value = spec.model_dump()
    value["text"] = "PQ"
    with pytest.raises(ValidationError, match="exact text"):
        StyledLettering.model_validate(value)
    for field, val in [("hue", 181), ("arbitrary_script", "app.quit()")]:
        value = spec.model_dump()
        value["glyphs"][0]["material"][field] = val
        with pytest.raises(ValidationError):
            StyledLettering.model_validate(value)
    value = spec.model_dump()
    value["glyphs"][0]["x"] = 190
    with pytest.raises(ValueError, match="clipped"):
        store.prepare_styled(StyledLettering.model_validate(value))


def test_review_blocks_delivery_and_binds_exact_references_and_outputs(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("CREATIVE_DELIVERY_ROOT", str(tmp_path / "WBB"))
    store, spec = fixture(tmp_path)
    job = store.prepare_styled(spec)
    complete_fixture(store, job)
    assert len(job["references"]) == 2
    assert not store.verify(job["job_id"])["delivery_ready"]
    with pytest.raises(ValueError, match="blocked"):
        store.package(job["job_id"])
    p = packet(store, job["job_id"])
    assert record(store, job["job_id"], review_for(p, False))["status"] == "rejected"
    with pytest.raises(ValueError, match="blocked"):
        store.package(job["job_id"])
    record(store, job["job_id"], review_for(p))
    assert store.verify(job["job_id"])["delivery_ready"]
    archive = store.package(job["job_id"])
    assert Path(archive["path"]).is_relative_to(tmp_path / "WBB")
    assert Path(archive["exported_outputs"]["poster.psd"]).is_file()
    with zipfile.ZipFile(archive["path"]) as z:
        assert "visual-review.json" in z.namelist()
        assert z.testzip() is None
    # Even a valid output replaced after inspection invalidates the binding.
    path = store.job(job["job_id"])
    Image.new("RGBA", (200, 120), "red").save(path / "output/poster.png")
    with pytest.raises(ValueError, match="changed"):
        store.package(job["job_id"])


def test_revision_changes_only_addressed_repeat_and_requires_fresh_review(tmp_path):
    store, spec = fixture(tmp_path)
    parent = store.prepare_styled(spec)
    complete_fixture(store, parent)
    p = packet(store, parent["job_id"])
    record(store, parent["job_id"], review_for(p))
    old = (store.job(parent["job_id"]) / "job.json").read_bytes()
    revision = LetteringRevision(changes=[dict(id="p2", dx=5, scale=0.8, hue=42)])
    child = store.revise(parent["job_id"], revision)
    data = json.loads((store.job(child["job_id"]) / "job.json").read_text())
    assert data["lettering"]["glyphs"][0] == spec.model_dump(mode="json")["glyphs"][0]
    second = data["lettering"]["glyphs"][1]
    assert (second["x"], second["width"], second["material"]["hue"]) == (85, 32, 42)
    assert data["parent_job_id"] == parent["job_id"]
    assert (store.job(parent["job_id"]) / "job.json").read_bytes() == old
    complete_fixture(store, child)
    assert not store.verify(child["job_id"])["delivery_ready"]
    with pytest.raises(ValueError, match="stale"):
        record(store, child["job_id"], review_for(p))
    with pytest.raises(ValueError, match="Unknown"):
        store.revise(
            parent["job_id"], LetteringRevision(changes=[dict(id="missing", hue=3)])
        )
    with pytest.raises(ValueError, match="no changes"):
        store.revise(parent["job_id"], LetteringRevision(changes=[dict(id="p1")]))


def test_opaque_or_empty_glyphs_are_rejected(tmp_path):
    store, spec = fixture(tmp_path)
    p = tmp_path / "opaque.png"
    for color in ["white", (0, 0, 0, 0)]:
        Image.new("RGBA", (40, 60), color).save(p)
        value = spec.model_dump()
        value["glyphs"][0]["asset_id"] = store.import_asset(str(p))["asset_id"]
        with pytest.raises(ValueError, match="isolated"):
            store.prepare_styled(StyledLettering.model_validate(value))


def test_changed_reference_invalidates_review_and_string_verdict_is_rejected(tmp_path):
    store, spec = fixture(tmp_path)
    job = store.prepare_styled(spec)
    complete_fixture(store, job)
    p = packet(store, job["job_id"])
    bad = review_for(p).model_dump()
    bad["spelling"]["passed"] = "true"
    with pytest.raises(ValidationError):
        VisualReview.model_validate(bad)
    record(store, job["job_id"], review_for(p))
    Image.new("RGB", (12, 12), "black").save(
        store.asset(job["references"][0]["asset_id"])
    )
    with pytest.raises(ValueError, match="changed"):
        store.package(job["job_id"])


def test_vector_delivery_also_requires_review_without_recursive_verification(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("CREATIVE_DELIVERY_ROOT", str(tmp_path / "WBB"))
    from conversation_skills_mcp.vector_runtime import VectorStore

    store = VectorStore(tmp_path / "vector")
    path = store.root / "jobs" / ("f" * 32)
    out = path / "output"
    out.mkdir(parents=True)
    for name in ["artwork.ai", "artwork.pdf"]:
        (out / name).write_text("storage fixture")
    for name in ["preview.png", "pdf-preview.png"]:
        Image.new("RGB", (100, 100), "white").save(out / name)
    write_json(
        out / "native-report.json",
        dict(raster_items=0, placed_items=0, reopened=True, pdf=dict(raster_images=0)),
    )
    job_id = path.name
    write_json(
        path / "job.json",
        dict(
            job_id=job_id,
            kind="vector",
            status="completed",
            review_required=True,
            spec={},
            input_hashes={},
            outputs={p.name: sha(p) for p in out.iterdir()},
        ),
    )
    with pytest.raises(ValueError, match="blocked"):
        store.package_vector(job_id)
    record(store, job_id, review_for(packet(store, job_id)))
    assert store.verify_vector(job_id)["delivery_ready"]
    delivery = store.package_vector(job_id)
    assert delivery["status"] == "packaged"
    assert Path(delivery["path"]).is_relative_to(tmp_path / "WBB")
    assert Path(delivery["exported_outputs"]["artwork.ai"]).is_file()
