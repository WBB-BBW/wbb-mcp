"""Opt-in own native PS fixture: stable-ID additions/removals and group-local order."""

import argparse, json
from pathlib import Path
from PIL import Image
from conversation_skills_mcp.runtime import Store, sha
from conversation_skills_mcp.models import Poster, PosterRevision
from conversation_skills_mcp.revisions import revise_poster
from conversation_skills_mcp.photoshop import probe, live_probe
from conversation_skills_mcp.poster_checks import read
from conversation_skills_mcp import identity, __version__


def run(root):
    if probe()["status"] != "available":
        raise RuntimeError("Photoshop unavailable/pending")
    root.mkdir(parents=True, exist_ok=False)
    before = live_probe()
    store = Store(root / "workspace")
    ids = []
    for name, color in [("red", "#dd3311"), ("blue", "#2255dd"), ("green", "#33aa55")]:
        path = root / (name + ".png")
        Image.new("RGBA", (80, 80), color).save(path)
        ids.append(store.import_asset(str(path))["asset_id"])

    def asset(id, aid, x, y, width):
        return dict(id=id, name=id, asset_id=aid, x=x, y=y, width=width)

    spec = Poster(
        title="lifecycle fixture",
        width=400,
        height=280,
        paper_noise=False,
        checks=dict(object_ids=["a"], effects=False),
        assets=[
            asset("a", ids[0], 50, 70, 110),
            asset("b", ids[1], 90, 100, 110),
            asset("stable", ids[2], 300, 100, 45),
        ],
        texts=[dict(id="old_text", text="OLD", x=25, y=35, size=20, font="ArialMT")],
    )
    parent = store.prepare(spec)
    rendered = store.render(parent["job_id"])
    p = store.job(parent["job_id"])
    hashes = {str(f): sha(f) for f in p.rglob("*") if f.is_file()}
    revision = PosterRevision(
        remove_asset_ids=["b"],
        add_assets=[asset("new_blue", ids[1], 90, 100, 110)],
        asset_order=["new_blue", "a", "stable"],
        remove_text_ids=["old_text"],
        add_texts=[
            dict(id="new_text", text="NEW", x=25, y=35, size=20, font="ArialMT")
        ],
        text_order=["new_text"],
        checks=dict(object_ids=["a", "new_blue", "new_text"], effects=False),
    )
    child = revise_poster(store, parent["job_id"], revision)
    result = store.render(child["job_id"])
    c = store.job(child["job_id"])
    old = Image.open(rendered["preview"]).convert("RGB")
    new = Image.open(result["preview"]).convert("RGB")
    assert old.getpixel((120, 130)) == (34, 85, 221)
    assert new.getpixel((120, 130)) == (221, 51, 17)
    assert (
        old.crop((280, 60, 380, 210)).tobytes()
        == new.crop((280, 60, 380, 210)).tobytes()
    )
    objects = {f.stem for f in (c / "output/objects").glob("*.png")}
    assert objects == {"a", "new_blue", "stable", "new_text"}
    assert read(store, child["job_id"])["status"] == "passed"
    assert hashes == {str(f): sha(f) for f in p.rglob("*") if f.is_file()}
    after = live_probe()
    if before.get("running"):
        assert before["documents"] == after["documents"]
    report = dict(
        generator_version=__version__,
        generator_build_id=identity.BUILD_ID,
        status="passed",
        parent=parent["job_id"],
        child=child["job_id"],
        parent_preserved=True,
        stable_region_pixel_equal=True,
        group_local_order_pixel_verified=True,
        old_objects_absent_from_exports=True,
        checks="passed",
        existing_documents_preserved=True,
        preview=result["preview"],
        native_executed=True,
        scope="Self-authored QA fixture, not a new customer design or capacity benchmark",
    )
    (root / "report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    run(p.parse_args().root)
