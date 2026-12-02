"""Opt-in own-document Photoshop test with an injected postprocessing failure."""

import argparse
import json
from pathlib import Path
from PIL import Image, ImageDraw
from conversation_skills_mcp.runtime import Store, sha
from conversation_skills_mcp.models import Poster
from conversation_skills_mcp.photoshop import live_probe, probe
from conversation_skills_mcp.recovery import recover, inspect


def run(root):
    if probe()["status"] != "available":
        raise RuntimeError("Photoshop unavailable/pending; no native attempt")
    root.mkdir(parents=True, exist_ok=False)
    before = live_probe()
    asset = root / "test-tile.png"
    tile = Image.new("RGBA", (64, 64))
    ImageDraw.Draw(tile).ellipse((4, 4, 60, 60), fill="#00a8bc")
    tile.save(asset)
    store = Store(root / "workspace")
    aid = store.import_asset(str(asset))["asset_id"]
    job = store.prepare(
        Poster(
            title="WBB 0.9.2 recovery test",
            width=240,
            height=240,
            assets=[
                dict(id="tile", name="Test tile", asset_id=aid, x=80, y=80, width=80)
            ],
            texts=[
                dict(id="label", text="WBB 0.9.2", x=30, y=40, size=18, font="ArialMT")
            ],
        )
    )
    original = store.finalize

    def fail(_):
        raise RuntimeError(
            "Injected Python postprocessing failure after native completion"
        )

    store.finalize = fail
    try:
        store.render(job["job_id"])
    except RuntimeError as error:
        if "Injected Python" not in str(error):
            raise
    finally:
        store.finalize = original
    path = store.job(job["job_id"])
    e = inspect(store, job["job_id"])
    assert e["eligible"], e
    native = {
        str(f.relative_to(path / "output")): sha(f)
        for f in (path / "output").rglob("*")
        if f.is_file()
    }
    fixed = recover(store, job["job_id"])
    assert fixed["status"] == "completed"
    assert native == {n: sha(path / "output" / n) for n in native}
    after = live_probe()
    if before.get("running"):
        assert before["documents"] == after["documents"]
    report = dict(
        status="native-postprocess-recovery-verified",
        job_id=job["job_id"],
        before=before,
        after=after,
        eligibility=e,
        result=fixed,
        native_outputs_unchanged=True,
        native_relaunched=False,
        existing_documents_preserved=True,
        scope="Own test document; not a user visual approval or Illustrator recovery test",
    )
    (root / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(
        json.dumps(
            {
                "report": str(root / "report.json"),
                "job_id": job["job_id"],
                "status": report["status"],
            }
        )
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--workspace", type=Path, required=True)
    run(p.parse_args().workspace)
