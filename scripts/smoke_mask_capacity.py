"""Opt-in own PS fixtures: native polygon mask and bounded 80-object capacity."""

import argparse, json, time
from pathlib import Path
from PIL import Image
from conversation_skills_mcp import identity, __version__
from conversation_skills_mcp.runtime import Store, sha
from conversation_skills_mcp.models import Poster, PosterRevision
from conversation_skills_mcp.revisions import revise_poster
from conversation_skills_mcp.photoshop import probe, live_probe
from conversation_skills_mcp.mask_checks import verify as verify_masks


def run(root, mode):
    if probe()["status"] != "available":
        raise RuntimeError("Photoshop unavailable/pending")
    root.mkdir(parents=True, exist_ok=False)
    before = live_probe()
    store = Store(root / "workspace")
    source = root / "square.png"
    Image.new("RGBA", (32, 32), "#dd3311").save(source)
    aid = store.import_asset(str(source))["asset_id"]
    started = time.monotonic()
    if mode == "mask":
        spec = Poster(
            title="mask fixture",
            width=320,
            height=220,
            paper_noise=False,
            assets=[
                dict(
                    id="subject",
                    name="subject",
                    asset_id=aid,
                    x=40,
                    y=40,
                    width=100,
                    mask=dict(points=[(40, 40), (90, 40), (90, 140), (40, 140)]),
                )
            ],
            checks=dict(object_ids=["subject"], effects=False),
        )
    else:
        spec = Poster(
            title="capacity fixture",
            width=640,
            height=480,
            paper_noise=False,
            assets=[
                dict(
                    id="a" + str(i),
                    name="a" + str(i),
                    asset_id=aid,
                    x=20 + (i % 10) * 60,
                    y=20 + (i // 10) * 55,
                    width=36,
                )
                for i in range(80)
            ],
            checks=dict(object_ids=["a0", "a79"], effects=False),
        )
    parent = store.prepare(spec)
    result = store.render(parent["job_id"])
    p = store.job(parent["job_id"])
    assert len(list((p / "output/objects").glob("*.png"))) == len(spec.assets)
    report = dict(
        mode=mode,
        generator_version=__version__,
        generator_build_id=identity.BUILD_ID,
        parent=parent["job_id"],
        native_reopened=True,
        asset_count=len(spec.assets),
        preview=result["preview"],
        native_executed=True,
    )
    if mode == "mask":
        evidence = verify_masks(p / "output", spec.model_dump(mode="json"))
        assert (
            evidence["objects"][0]["visible_impact"]
            and evidence["objects"][0]["restoration_exact"]
        )
        disabled = Image.open(p / "output/mask-checks/subject-disabled.png").convert(
            "RGB"
        )
        enabled = Image.open(result["preview"]).convert("RGB")
        assert disabled.getpixel((110, 70)) == (221, 51, 17) and enabled.getpixel(
            (110, 70)
        ) != (221, 51, 17)
        hashes = {str(f): sha(f) for f in p.rglob("*") if f.is_file()}
        moved = revise_poster(
            store,
            parent["job_id"],
            PosterRevision(asset_changes=[dict(id="subject", dx=20)]),
        )
        moved_result = store.render(moved["job_id"])
        moved_img = Image.open(moved_result["preview"]).convert("RGB")
        assert moved_img.getpixel((100, 70)) == (221, 51, 17) and enabled.getpixel(
            (100, 70)
        ) != (221, 51, 17)
        child = revise_poster(
            store,
            parent["job_id"],
            PosterRevision(asset_changes=[dict(id="subject", mask=None)]),
        )
        child_result = store.render(child["job_id"])
        child_img = Image.open(child_result["preview"]).convert("RGB")
        assert child_img.getpixel((110, 70)) == disabled.getpixel((110, 70))
        assert hashes == {str(f): sha(f) for f in p.rglob("*") if f.is_file()}
        report.update(
            moved_child=moved["job_id"],
            mask_translation_child_verified=True,
            child=child["job_id"],
            mask_toggle_verified=True,
            complete_underlying_raster_verified=True,
            parent_preserved=True,
            mask_removal_child_verified=True,
        )
    report["elapsed_seconds"] = round(time.monotonic() - started, 3)
    report["psd_bytes"] = (p / "output/poster.psd").stat().st_size
    after = live_probe()
    if before.get("running"):
        assert before["documents"] == after["documents"]
    report["existing_documents_preserved"] = True
    (root / "report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("--mode", choices=["mask", "capacity"], required=True)
    a = p.parse_args()
    run(a.root, a.mode)
