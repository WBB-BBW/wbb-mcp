"""Opt-in owned native Illustrator fixture for cubic crown union and a retained hole."""

import argparse
import json
import math
import time
from pathlib import Path
from PIL import Image
from conversation_skills_mcp import __version__, identity
from conversation_skills_mcp.vector_models import VectorScene
from conversation_skills_mcp.vector_edit import VectorRevision, revise
from conversation_skills_mcp.vector_plan import plan
from conversation_skills_mcp.vector_runtime import VectorStore
from conversation_skills_mcp.illustrator import live_probe
from conversation_skills_mcp.runtime import sha


def circle(id, x, y, r, color, role="base"):
    k = r * 0.5522847498307936
    return dict(
        id=id,
        fill=color,
        stroke="#201d1a",
        stroke_width=1.4,
        role=role,
        paths=[
            dict(
                points=[
                    dict(anchor=[x + r, y], left=[x + r, y - k], right=[x + r, y + k]),
                    dict(anchor=[x, y + r], left=[x + k, y + r], right=[x - k, y + r]),
                    dict(anchor=[x - r, y], left=[x - r, y + k], right=[x - r, y - k]),
                    dict(anchor=[x, y - r], left=[x - k, y - r], right=[x + k, y - r]),
                ]
            )
        ],
    )


def run(root):
    root.mkdir(parents=True, exist_ok=False)
    before = live_probe()
    if before["status"] != "available":
        raise RuntimeError("Illustrator unavailable/pending")
    (root / "documents-before.json").write_text(
        json.dumps(before, ensure_ascii=False, indent=2)
    )
    petals = [
        circle(
            "p" + str(i),
            70 + 10 * math.cos(i * 2 * math.pi / 5),
            80 + 10 * math.sin(i * 2 * math.pi / 5),
            14,
            "#ffdd22",
        )
        for i in range(5)
    ]
    ring = circle("ring", 160, 80, 20, "#4488cc")
    ring["paths"] += circle("hole", 160, 80, 7, "#4488cc")["paths"]
    scene = VectorScene(
        title="Cubic union own fixture",
        width=256,
        height=160,
        background="#ffffff",
        objects=[
            dict(
                id="flower",
                name="Flower",
                shapes=petals + [circle("center", 70, 80, 4, "#ee3333", "detail")],
            ),
            dict(
                id="ring",
                name="Retained hole",
                shapes=[ring, circle("piece", 179, 80, 7, "#4488cc")],
            ),
        ],
    )
    store = VectorStore(root / "workspace")
    start = time.monotonic()
    parent = store.prepare_vector(scene)
    a = store.render_vector(parent["job_id"])
    p = store.job(parent["job_id"])
    frozen = {str(f.relative_to(p)): sha(f) for f in p.rglob("*") if f.is_file()}
    (root / "parent-snapshot.json").write_text(json.dumps(frozen, indent=2))
    revision = VectorRevision(
        objects=[
            dict(
                id="flower",
                curve_unions=[
                    dict(
                        shape_ids=["p" + str(i) for i in range(5)],
                        result_id="crown",
                        stroke="#201d1a",
                    )
                ],
            ),
            dict(
                id="ring",
                curve_unions=[
                    dict(
                        shape_ids=["ring", "piece"],
                        result_id="united-ring",
                        stroke="#201d1a",
                    )
                ],
            ),
        ]
    )
    proposal = plan(store, parent["job_id"], revision)
    child = revise(store, parent["job_id"], revision, proposal["plan_token"])
    b = store.render_vector(child["job_id"])
    assert a["native_report"]["reopened"] and b["native_report"]["reopened"]
    assert b["native_report"]["path_count"] < a["native_report"]["path_count"]
    im = Image.open(b["preview"]).convert("RGB")
    assert im.getpixel((160, 80)) == (255, 255, 255), "Hole lost"
    assert im.getpixel((70, 80)) == (238, 51, 51), "Center lost"
    assert frozen == {
        str(f.relative_to(p)): sha(f) for f in p.rglob("*") if f.is_file()
    }
    after = live_probe()
    assert before.get("documents", []) == after.get("documents", [])
    (root / "documents-after.json").write_text(
        json.dumps(after, ensure_ascii=False, indent=2)
    )
    report = dict(
        generator_version=__version__,
        generator_build_id=identity.BUILD_ID,
        parent=parent["job_id"],
        child=child["job_id"],
        native_reopened=True,
        parent_preserved=True,
        existing_documents_preserved=True,
        hole_and_center_pixels_passed=True,
        union_checks=proposal["union_checks"],
        before_paths=a["native_report"]["path_count"],
        after_paths=b["native_report"]["path_count"],
        preview=b["preview"],
        parent_preview=a["preview"],
        elapsed_seconds=round(time.monotonic() - start, 3),
        scope="Owned technical fixture; not reference appearance approval",
    )
    (root / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    )
    print(
        json.dumps(
            {
                k: report[k]
                for k in [
                    "generator_build_id",
                    "parent",
                    "child",
                    "before_paths",
                    "after_paths",
                    "elapsed_seconds",
                ]
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    run(p.parse_args().root)
