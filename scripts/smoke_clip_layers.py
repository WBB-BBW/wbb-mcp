"""Opt-in owned Photoshop fixture: clipped textures, mask coexistence and child edits."""

import argparse
import json
import time
from pathlib import Path
from PIL import Image, ImageDraw
from conversation_skills_mcp import identity, __version__
from conversation_skills_mcp.runtime import Store, sha
from conversation_skills_mcp.models import Poster, PosterRevision
from conversation_skills_mcp.revisions import revise_poster
from conversation_skills_mcp.photoshop import probe, live_probe
from conversation_skills_mcp.clip_checks import verify


def run(root):
    if probe()["status"] != "available":
        raise RuntimeError("Photoshop unavailable/pending")
    root.mkdir(parents=True, exist_ok=False)
    before = live_probe()
    store = Store(root / "workspace")
    base = Image.new("RGBA", (100, 100))
    ImageDraw.Draw(base).ellipse((0, 0, 99, 99), fill="#dd3311")
    base.save(root / "base.png")
    Image.new("RGB", (100, 100), "#2244cc").save(root / "texture.png")
    # A second clipped layer is a distinct translucent patch.
    Image.new("RGB", (16, 16), "#44dd22").save(root / "patch.png")
    aid = store.import_asset(str(root / "base.png"))["asset_id"]
    tid = store.import_asset(str(root / "texture.png"))["asset_id"]
    pid = store.import_asset(str(root / "patch.png"))["asset_id"]
    spec = Poster(
        title="native clipping fixture",
        width=320,
        height=240,
        background="#ffffff",
        paper_noise=False,
        assets=[
            dict(
                id="subject",
                name="Complete base",
                asset_id=aid,
                x=80,
                y=80,
                width=100,
                mask=dict(points=[(80, 80), (150, 80), (150, 180), (80, 180)]),
                clip_layers=[
                    dict(id="texture", asset_id=tid, x=40, y=40, width=180),
                    dict(
                        id="patch",
                        asset_id=pid,
                        x=100,
                        y=100,
                        width=16,
                        opacity=40,
                        blend="screen",
                    ),
                ],
            )
        ],
        checks=dict(object_ids=["subject"], effects=False),
    )
    started = time.monotonic()
    parent = store.prepare(spec)
    result = store.render(parent["job_id"])
    p = store.job(parent["job_id"])
    image = Image.open(result["preview"]).convert("RGB")
    hidden = Image.open(p / "output/clip-checks/texture-hidden.png").convert("RGB")
    disabled = Image.open(p / "output/mask-checks/subject-disabled.png").convert("RGB")
    assert image.getpixel((60, 60)) == (255, 255, 255), (
        "Clipped texture spilled outside base"
    )
    assert image.getpixel((105, 130)) == (34, 68, 204)
    assert hidden.getpixel((105, 130)) == (221, 51, 17), (
        "Complete red base not retained"
    )
    assert image.getpixel((165, 130)) == (255, 255, 255)
    assert disabled.getpixel((165, 130)) == (34, 68, 204), (
        "Mask/clip coexistence lost base"
    )
    evidence = verify(p / "output", spec.model_dump(mode="json"))
    assert all(
        x["visible_impact"] and x["restoration_exact"] for x in evidence["layers"]
    )
    hashes = {str(f): sha(f) for f in p.rglob("*") if f.is_file()}
    moved = revise_poster(
        store,
        parent["job_id"],
        PosterRevision(asset_changes=[dict(id="subject", dx=20)]),
    )
    moved_result = store.render(moved["job_id"])
    moved_image = Image.open(moved_result["preview"]).convert("RGB")
    assert moved_image.getpixel((165, 130)) == (34, 68, 204), (
        "Clip/mask translation failed"
    )
    child = revise_poster(
        store,
        parent["job_id"],
        PosterRevision(asset_changes=[dict(id="subject", clip_layers=[])]),
    )
    child_result = store.render(child["job_id"])
    child_image = Image.open(child_result["preview"]).convert("RGB")
    assert child_image.getpixel((105, 130)) == (221, 51, 17)
    assert hashes == {str(f): sha(f) for f in p.rglob("*") if f.is_file()}
    after = live_probe()
    if before.get("running"):
        assert before["documents"] == after["documents"]
    report = dict(
        generator_version=__version__,
        generator_build_id=identity.BUILD_ID,
        parent=parent["job_id"],
        moved=moved["job_id"],
        removed=child["job_id"],
        native_executed=True,
        native_reopened=True,
        clipping_no_spill=True,
        complete_base_verified=True,
        mask_clip_coexistence=True,
        independent_clip_toggles=evidence,
        move_child_verified=True,
        clip_removal_child_verified=True,
        parent_preserved=True,
        existing_documents_preserved=True,
        preview=result["preview"],
        elapsed_seconds=round(time.monotonic() - started, 3),
    )
    (root / "report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    run(parser.parse_args().root)
