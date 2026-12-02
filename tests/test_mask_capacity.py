import pytest
from PIL import Image
from conversation_skills_mcp.models import Poster, PolygonMask
from conversation_skills_mcp.mask_checks import verify
from conversation_skills_mcp.revisions import revise_poster
from conversation_skills_mcp.models import PosterRevision
from test_poster_object_lifecycle import parent, asset


def spec():
    return dict(
        title="mask",
        width=100,
        height=100,
        assets=[
            dict(
                id="a",
                name="a",
                asset_id="a" * 24 + ".png",
                x=10,
                y=10,
                width=50,
                mask=dict(points=[(10, 10), (35, 10), (35, 60), (10, 60)]),
            )
        ],
    )


def test_mask_polygon_and_material_bounds():
    assert Poster.model_validate(spec()).assets[0].mask
    for points in [
        [(0, 0), (2, 2), (0, 2), (2, 0)],
        [(0, 0), (1, 0), (2, 0)],
        [(-1, 0), (2, 0), (2, 3)],
    ]:
        with pytest.raises(ValueError):
            PolygonMask(points=points)
    p = spec()
    p["assets"][0]["mask"]["points"][1] = (101, 10)
    with pytest.raises(ValueError, match="canvas"):
        Poster.model_validate(p)
    p = spec()
    p["assets"][0]["material"] = {}
    with pytest.raises(ValueError):
        Poster.model_validate(p)


def test_eighty_assets_and_eighty_one_rejected():
    p = spec()
    p["assets"][0]["mask"] = None
    p["assets"] = [{**p["assets"][0], "id": "a" + str(i)} for i in range(80)]
    assert len(Poster.model_validate(p).assets) == 80
    p["assets"].append({**p["assets"][0], "id": "extra"})
    with pytest.raises(ValueError):
        Poster.model_validate(p)


def test_mask_revision_is_child_only(tmp_path):
    store, old, aid = parent(tmp_path)
    path = store.job(old["job_id"]) / "job.json"
    before = path.read_bytes()
    mask = dict(points=[(0, 0), (25, 0), (25, 50), (0, 50)])
    child = revise_poster(
        store, old["job_id"], PosterRevision(asset_changes=[dict(id="a", mask=mask)])
    )
    import json

    d = json.loads((store.job(child["job_id"]) / "job.json").read_text())
    assert d["spec"]["assets"][0]["mask"]["points"] == [
        [0, 0],
        [25, 0],
        [25, 50],
        [0, 50],
    ]
    assert path.read_bytes() == before
    with pytest.raises(ValueError):
        revise_poster(
            store,
            old["job_id"],
            PosterRevision(add_assets=[asset(aid, "x" + str(i)) for i in range(79)]),
        )


def test_mask_evidence_requires_exact_restoration_and_dimensions(tmp_path):
    folder = tmp_path / "mask-checks"
    folder.mkdir()
    for mode, color in [("enabled", "red"), ("disabled", "blue"), ("restored", "red")]:
        Image.new("RGB", (100, 100), color).save(folder / ("a-" + mode + ".png"))
    assert verify(tmp_path, spec())["objects"][0]["visible_impact"]
    Image.new("RGB", (100, 100), "green").save(folder / "a-restored.png")
    with pytest.raises(ValueError, match="restoration"):
        verify(tmp_path, spec())
    Image.new("RGB", (10, 10), "red").save(folder / "a-restored.png")
    with pytest.raises(ValueError, match="dimensions"):
        verify(tmp_path, spec())


def test_masked_translation_and_explicit_removal_contract(tmp_path):
    import json
    from conversation_skills_mcp.runtime import sha

    store, old, aid = parent(tmp_path)
    p = store.job(old["job_id"])
    path = p / "job.json"
    d = json.loads(path.read_text())
    d["spec"]["assets"][0]["mask"] = dict(points=[[0, 0], [25, 0], [25, 50], [0, 50]])
    folder = p / "output/mask-checks"
    folder.mkdir()
    for mode in ["enabled", "disabled", "restored"]:
        Image.new("RGB", (200, 120), "red").save(folder / ("a-" + mode + ".png"))
    verify(p / "output", d["spec"], write=True)
    for f in folder.iterdir():
        d["outputs"][str(f.relative_to(p / "output"))] = dict(
            sha256=sha(f), bytes=f.stat().st_size
        )
    path.write_text(json.dumps(d))
    moved = revise_poster(
        store, old["job_id"], PosterRevision(asset_changes=[dict(id="a", dx=5, dy=4)])
    )
    child = json.loads((store.job(moved["job_id"]) / "job.json").read_text())
    assert child["spec"]["assets"][0]["mask"]["points"][0] == [5, 4]
    assert "mask" not in child["requested_revision"]["asset_changes"][0]
    with pytest.raises(ValueError, match="replacement mask"):
        revise_poster(
            store,
            old["job_id"],
            PosterRevision(asset_changes=[dict(id="a", scale=1.2)]),
        )
    removed = revise_poster(
        store,
        old["job_id"],
        PosterRevision(asset_changes=[dict(id="a", mask=None, scale=1.2)]),
    )
    assert (
        json.loads((store.job(removed["job_id"]) / "job.json").read_text())["spec"][
            "assets"
        ][0]["mask"]
        is None
    )
