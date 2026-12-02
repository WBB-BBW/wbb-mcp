import json
import pytest
from PIL import Image
from conversation_skills_mcp.models import Poster, PosterRevision
from conversation_skills_mcp.runtime import sha
from conversation_skills_mcp.clip_checks import verify, paths
from conversation_skills_mcp.revisions import revise_poster
from test_poster_object_lifecycle import parent, asset


def clip(aid, id="texture"):
    return dict(id=id, asset_id=aid, x=0, y=0, width=100)


def spec():
    aid = "a" * 24 + ".png"
    return dict(
        title="clips",
        width=200,
        height=120,
        assets=[{**asset(aid, "a"), "clip_layers": [clip(aid)]}],
    )


def test_clip_contract_ids_capacity_and_base():
    assert Poster.model_validate(spec()).assets[0].clip_layers
    for update in [
        dict(material={}),
        dict(name="_wbb_clip_texture"),
        dict(clip_layers=[clip("a" * 24 + ".png", str(i)) for i in range(4)]),
    ]:
        d = spec()
        d["assets"][0].update(update)
        with pytest.raises(ValueError):
            Poster.model_validate(d)
    for id in ["a", "texture"]:
        d = spec()
        d["assets"].append(asset("a" * 24 + ".png", id))
        with pytest.raises(ValueError, match="unique"):
            Poster.model_validate(d)
    d = spec()
    d["checks"] = dict(object_ids=["texture"])
    with pytest.raises(ValueError, match="Unknown poster check"):
        Poster.model_validate(d)
    d = spec()
    d["assets"] += [asset("a" * 24 + ".png", "x" + str(i)) for i in range(78)]
    assert len(Poster.model_validate(d).assets) == 79
    d["assets"].append(asset("a" * 24 + ".png", "extra"))
    with pytest.raises(ValueError, match="together exceed 80"):
        Poster.model_validate(d)


def clipped_parent(tmp_path):
    store, old, aid = parent(tmp_path)
    p = store.job(old["job_id"])
    d = json.loads((p / "job.json").read_text())
    d["spec"]["assets"][0]["clip_layers"] = [clip(aid)]
    folder = p / "output/clip-checks"
    folder.mkdir()
    for mode in ["enabled", "hidden", "restored"]:
        Image.new("RGB", (200, 120), "red").save(folder / ("texture-" + mode + ".png"))
    verify(p / "output", d["spec"], write=True)
    for f in folder.iterdir():
        d["outputs"][str(f.relative_to(p / "output"))] = dict(
            sha256=sha(f), bytes=f.stat().st_size
        )
    (p / "job.json").write_text(json.dumps(d))
    return store, old, aid


def test_clip_revision_translation_removal_and_id_ownership(tmp_path):
    store, old, aid = clipped_parent(tmp_path)
    path = store.job(old["job_id"]) / "job.json"
    before = path.read_bytes()
    child = revise_poster(
        store, old["job_id"], PosterRevision(asset_changes=[dict(id="a", dx=5, dy=3)])
    )
    d = json.loads((store.job(child["job_id"]) / "job.json").read_text())
    assert d["spec"]["assets"][0]["clip_layers"][0]["x"] == 5
    assert "clip_layers" not in d["requested_revision"]["asset_changes"][0]
    for value in [None, []]:
        child = revise_poster(
            store,
            old["job_id"],
            PosterRevision(asset_changes=[dict(id="a", clip_layers=value, scale=1.2)]),
        )
        assert not json.loads((store.job(child["job_id"]) / "job.json").read_text())[
            "spec"
        ]["assets"][0]["clip_layers"]
    with pytest.raises(ValueError, match="replacement clip"):
        revise_poster(
            store,
            old["job_id"],
            PosterRevision(asset_changes=[dict(id="a", scale=1.2)]),
        )
    for owner, reused in [("a", "b"), ("b", "texture")]:
        with pytest.raises(ValueError, match="reuse"):
            revise_poster(
                store,
                old["job_id"],
                PosterRevision(
                    remove_asset_ids=["a"] if owner == "b" else [],
                    asset_changes=[dict(id=owner, clip_layers=[clip(aid, reused)])],
                ),
            )
    child = revise_poster(
        store,
        old["job_id"],
        PosterRevision(
            asset_changes=[dict(id="a", clip_layers=[{**clip(aid), "opacity": 30}])]
        ),
    )
    assert child["parent_job_id"] == old["job_id"]
    assert path.read_bytes() == before


def test_clip_inputs_frozen_and_invalid_source_rejected_before_job(tmp_path):
    store, old, aid = parent(tmp_path)
    source = tmp_path / "texture.png"
    Image.new("RGBA", (10, 10), "blue").save(source)
    tid = store.import_asset(str(source))["asset_id"]
    d = spec()
    d["assets"][0].update(asset_id=aid, clip_layers=[clip(tid)])
    job = store.prepare(Poster.model_validate(d))
    saved = json.loads((store.job(job["job_id"]) / "job.json").read_text())
    assert set(saved["input_hashes"]) == {aid, tid}
    Image.new("RGBA", (10, 10), "green").save(store.asset(tid))
    with pytest.raises(ValueError, match="Input changed"):
        store.render(job["job_id"])
    Image.new("RGBA", (10, 10)).save(source)
    tid = store.import_asset(str(source))["asset_id"]
    d["assets"][0]["clip_layers"] = [clip(tid)]
    count = len(list((store.root / "jobs").iterdir()))
    with pytest.raises(ValueError, match="transparent"):
        store.prepare(Poster.model_validate(d))
    assert count == len(list((store.root / "jobs").iterdir()))


def test_clip_evidence_manifest_and_exact_restore(tmp_path):
    store, old, aid = clipped_parent(tmp_path)
    p = store.job(old["job_id"])
    d = json.loads((p / "job.json").read_text())
    assert len(paths(d["spec"])) == 4
    assert not verify(p / "output", d["spec"])["layers"][0]["visible_impact"]
    Image.new("RGB", (200, 120), "blue").save(
        p / "output/clip-checks/texture-hidden.png"
    )
    assert verify(p / "output", d["spec"])["layers"][0]["visible_impact"]
    Image.new("RGB", (200, 120), "blue").save(
        p / "output/clip-checks/texture-restored.png"
    )
    with pytest.raises(ValueError, match="restoration"):
        verify(p / "output", d["spec"])
    Image.new("RGB", (20, 12), "red").save(
        p / "output/clip-checks/texture-restored.png"
    )
    with pytest.raises(ValueError, match="dimensions"):
        verify(p / "output", d["spec"])
    # Manifest omission must fail before reading modified image evidence.
    d["outputs"] = {
        k: v for k, v in d["outputs"].items() if not k.startswith("clip-checks/")
    }
    (p / "job.json").write_text(json.dumps(d))
    with pytest.raises(ValueError, match="not bound"):
        store.verify(old["job_id"])
