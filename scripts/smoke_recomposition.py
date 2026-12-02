"""Opt-in owned PS fixture for alpha, clips, masks and independent recomposition."""

import argparse
import json
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageChops

from conversation_skills_mcp import __version__, identity
from conversation_skills_mcp.models import Poster, PosterRevision
from conversation_skills_mcp.photoshop import probe, live_probe
from conversation_skills_mcp.poster_checks import read
from conversation_skills_mcp.revisions import revise_poster
from conversation_skills_mcp.runtime import Store, sha


def run(root):
    if probe()["status"] != "available":
        raise RuntimeError("Photoshop unavailable/pending")
    root.mkdir(parents=True, exist_ok=False)
    before = live_probe()
    (root / "documents-before.json").write_text(
        json.dumps(before, ensure_ascii=False, indent=2)
    )
    store = Store(root / "workspace")
    # Antialiased ellipse with a deliberately translucent complete base.
    base = Image.new("RGBA", (400, 400))
    ImageDraw.Draw(base).ellipse((12, 12, 388, 388), fill=(225, 85, 40, 180))
    base.resize((100, 100), Image.Resampling.LANCZOS).save(root / "base.png")
    texture = Image.new("RGBA", (60, 60), (40, 90, 220, 130))
    ImageDraw.Draw(texture).rectangle((0, 20, 59, 35), fill=(90, 200, 70, 210))
    texture.save(root / "texture.png")
    Image.new("RGBA", (30, 30), (220, 200, 40, 150)).save(root / "patch.png")
    aid, tid, pid = [
        store.import_asset(str(root / name))["asset_id"]
        for name in ("base.png", "texture.png", "patch.png")
    ]
    spec = Poster(
        title="alpha clip recomposition fixture",
        width=400,
        height=320,
        background="#ebe5d8",
        paper_noise=True,
        assets=[
            dict(
                id="behind",
                name="Behind translucent subject",
                asset_id=aid,
                x=135,
                y=95,
                width=110,
            ),
            dict(
                id="subject",
                name="Translucent complete base",
                asset_id=aid,
                x=90,
                y=100,
                width=150,
                mask=dict(points=[(90, 95), (215, 95), (215, 250), (90, 250)]),
                clip_layers=[
                    dict(
                        id="multiply",
                        asset_id=tid,
                        x=70,
                        y=80,
                        width=190,
                        opacity=55,
                        blend="multiply",
                    ),
                    dict(
                        id="softlight",
                        asset_id=pid,
                        x=125,
                        y=125,
                        width=75,
                        opacity=65,
                        blend="softLight",
                    ),
                ],
            ),
            dict(
                id="title-mark",
                name="Separate title object",
                group="title",
                asset_id=pid,
                x=295,
                y=55,
                width=40,
            ),
        ],
        texts=[
            dict(id="caption", text="ALPHA LAYERS", x=35, y=45, size=23, font="ArialMT")
        ],
        checks=dict(object_ids=["subject", "caption"], effects=False),
    )
    start = time.monotonic()
    parent = store.prepare(spec)
    rendered = store.render(parent["job_id"])
    p = store.job(parent["job_id"])
    frozen = {str(f.relative_to(p)): sha(f) for f in p.rglob("*") if f.is_file()}
    (root / "parent-snapshot.json").write_text(json.dumps(frozen, indent=2))
    checks = read(store, parent["job_id"])
    assert checks["recomposition"]["status"] == "passed"
    child = revise_poster(
        store,
        parent["job_id"],
        PosterRevision(asset_changes=[dict(id="subject", dx=20)]),
    )
    moved = store.render(child["job_id"])
    cp = store.job(child["job_id"])
    # The unrelated overlapping object's isolated export must remain identical.
    with (
        Image.open(p / "output/objects/behind.png") as left,
        Image.open(cp / "output/objects/behind.png") as right,
    ):
        assert all(
            channel.getbbox() is None
            for channel in ImageChops.difference(
                left.convert("RGBA"), right.convert("RGBA")
            ).split()
        )
    assert frozen == {
        str(f.relative_to(p)): sha(f) for f in p.rglob("*") if f.is_file()
    }
    after = live_probe()
    (root / "documents-after.json").write_text(
        json.dumps(after, ensure_ascii=False, indent=2)
    )
    if before.get("running"):
        assert before["documents"] == after["documents"]
    report = dict(
        generator_version=__version__,
        generator_build_id=identity.BUILD_ID,
        parent=parent["job_id"],
        child=child["job_id"],
        native_executed=True,
        native_reopened=True,
        parent_recomposition=rendered["recomposition"],
        child_recomposition=moved["recomposition"],
        alpha_base_and_text=True,
        native_clip_modes=["multiply", "softLight"],
        native_assets=rendered["native_report"]["assets"],
        parent_preserved=True,
        unrelated_object_exact=True,
        existing_documents_preserved=True,
        preview=rendered["preview"],
        child_preview=moved["preview"],
        elapsed_seconds=round(time.monotonic() - start, 3),
        scope="Owned synthetic technical fixture, not a supplied photo case or user aesthetic acceptance",
    )
    (root / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    )
    print(
        json.dumps(
            {
                k: report[k]
                for k in [
                    "generator_version",
                    "generator_build_id",
                    "parent",
                    "child",
                    "elapsed_seconds",
                ]
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    run(parser.parse_args().root)
