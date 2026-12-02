"""Opt-in own PS test: ordinary assets, live text, effects and local revision."""

import argparse
import json
from pathlib import Path
from PIL import Image, ImageDraw, ImageChops
from conversation_skills_mcp.runtime import Store, sha
from conversation_skills_mcp.models import Poster, PosterRevision
from conversation_skills_mcp.revisions import revise_poster
from conversation_skills_mcp.photoshop import probe, live_probe
from conversation_skills_mcp.poster_checks import read


def run(root):
    if probe()["status"] != "available":
        raise RuntimeError("Photoshop unavailable/pending")
    root.mkdir(parents=True, exist_ok=False)
    before = live_probe()
    store = Store(root / "workspace")
    fixture = root / "subject.png"
    im = Image.new("RGBA", (120, 120))
    ImageDraw.Draw(im).ellipse((8, 8, 112, 112), fill="#16869b")
    im.save(fixture)
    aid = store.import_asset(str(fixture))["asset_id"]
    spec = Poster(
        title="WBB ordinary poster checks",
        width=640,
        height=480,
        paper_noise=True,
        checks=dict(object_ids=["subject", "caption"]),
        assets=[
            dict(
                id="subject",
                name="Subject",
                asset_id=aid,
                x=90,
                y=145,
                width=175,
                inner_glow=dict(size=16, noise=10, opacity=75, color="#fff6c0"),
            ),
            dict(id="side", name="Side", asset_id=aid, x=405, y=150, width=100),
        ],
        texts=[
            dict(id="caption", text="LAYER CHECK", x=65, y=72, size=28, font="ArialMT")
        ],
    )
    parent = store.prepare(spec)
    result = store.render(parent["job_id"])
    p = store.job(parent["job_id"])
    before_job = (p / "job.json").read_bytes()
    before_psd = sha(p / "output/poster.psd")
    evidence = read(store, parent["job_id"])
    assert evidence["status"] == "passed"
    child = revise_poster(
        store,
        parent["job_id"],
        PosterRevision(asset_changes=[dict(id="subject", dx=24)]),
    )
    rendered = store.render(child["job_id"])
    full = Image.open(result["preview"]).convert("RGB")
    changed = Image.open(rendered["preview"]).convert("RGB")
    assert (
        ImageChops.difference(
            full.crop((380, 0, 640, 480)), changed.crop((380, 0, 640, 480))
        ).getbbox()
        is None
    )
    assert (
        ImageChops.difference(
            full.crop((0, 100, 350, 400)), changed.crop((0, 100, 350, 400))
        ).getbbox()
        is not None
    )
    assert (p / "job.json").read_bytes() == before_job and sha(
        p / "output/poster.psd"
    ) == before_psd
    after = live_probe()
    if before.get("running"):
        assert before["documents"] == after["documents"]
    report = dict(
        status="native-ordinary-poster-checks-passed",
        parent=parent["job_id"],
        child=child["job_id"],
        preview=result["preview"],
        child_preview=rendered["preview"],
        evidence=evidence,
        parent_preserved=True,
        unmodified_region_pixel_equal=True,
        existing_documents_preserved=True,
        scope="Self-authored QA assets, not a photo segmentation or aesthetic approval test",
    )
    (root / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(
        json.dumps(
            {k: report[k] for k in ("status", "parent", "child", "preview")},
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--workspace", type=Path, required=True)
    run(p.parse_args().workspace)
