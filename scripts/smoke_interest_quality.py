"""Offline interest-poster experiments: do not mutate or resume uncertain native job."""

import argparse
import json
from pathlib import Path
import pymupdf
from PIL import Image, ImageDraw
from conversation_skills_mcp.vector_models import VectorScene
from conversation_skills_mcp.vector_edit import VectorRevision, propose
from conversation_skills_mcp.vector_plan import svg
from conversation_skills_mcp.curve_quality import inspect
from conversation_skills_mcp.curve_revision import apply_changes
from conversation_skills_mcp.runtime import sha
from conversation_skills_mcp import identity, __version__


def run(parent, evidence, reference):
    old_hashes = {str(p): sha(p) for p in parent.rglob("*") if p.is_file()}
    scene = VectorScene.model_validate(
        json.loads((parent / "job.json").read_text())["spec"]
    )
    # Explicit reviewed locations: note inner bend; body lower outline; brush bristle upper transition.
    edits = VectorRevision(
        objects=[
            dict(
                id="music_note_pink",
                shape_ids=["complete-base", "green-rim", "face"],
                curve_changes=[
                    dict(
                        shape_id=k,
                        contour_index=0,
                        smooth_nodes=[7],
                        max_deviation_pt=5,
                    )
                    for k in ["complete-base", "green-rim", "face"]
                ],
            ),
            dict(
                id="reclining-character",
                shape_ids=["complete-body"],
                curve_changes=[
                    dict(
                        shape_id="complete-body",
                        contour_index=0,
                        remove_node=9,
                        split_fraction=0.36394038762152353,
                        max_deviation_pt=2,
                    )
                ],
            ),
            dict(
                id="paint-brush",
                shape_ids=["bristles"],
                curve_changes=[
                    dict(
                        shape_id="bristles",
                        contour_index=0,
                        smooth_nodes=[1],
                        max_deviation_pt=1.5,
                    )
                ],
            ),
        ]
    )
    candidate = propose(scene, edits)
    reports = []
    for edit in edits.objects:
        obj = next(o for o in scene.objects if o.id == edit.id)
        for shape in obj.shapes:
            group = [c for c in edit.curve_changes if c.shape_id == shape.id]
            if group:
                _, r = apply_changes(shape.model_dump(mode="json"), group)
                reports.append(dict(object_id=obj.id, **r))
    changed = {e.id for e in edits.objects}
    assert all(
        a == b for a, b in zip(scene.objects, candidate.objects) if a.id not in changed
    )
    for a, b in zip(scene.objects, candidate.objects):
        selected = next(
            (set(e.shape_ids) for e in edits.objects if e.id == a.id), set()
        )
        for x, y in zip(a.shapes, b.shapes):
            if x.id not in selected:
                assert x == y
    assert scene.texts == candidate.texts
    evidence.mkdir(parents=True, exist_ok=False)
    images = []
    for name, value in [("before", scene), ("after", candidate)]:
        text = svg(value)
        (evidence / (name + ".svg")).write_text(text)
        with pymupdf.open(stream=text.encode(), filetype="svg") as doc:
            doc[0].get_pixmap(alpha=False).save(evidence / (name + ".png"))
        images.append(Image.open(evidence / (name + ".png")).convert("RGB"))
    ref = Image.open(reference).convert("RGB")
    assert ref.size == (scene.width, scene.height)
    rois = [(65, 680, 290, 875), (470, 410, 900, 755), (30, 965, 245, 1100)]
    board = Image.new("RGB", (1500, 1250), "#eeeeee")
    draw = ImageDraw.Draw(board)
    for column, title in enumerate(
        ["REFERENCE", "BEFORE (local SVG)", "AFTER (experiment)"]
    ):
        draw.text((column * 500 + 15, 12), title, fill="black")
    for row, roi in enumerate(rois):
        for col, img in enumerate([ref, *images]):
            crop = img.crop(roi)
            crop.thumbnail((480, 380))
            board.paste(crop, (col * 500 + 10, 45 + row * 400))
    board.save(evidence / "comparison.png")
    result = dict(
        generator_version=__version__,
        generator_build_id=identity.BUILD_ID,
        source_job_id=parent.name,
        source_job_sha256=old_hashes[str(parent / "job.json")],
        source_scope="Structural reference, not a hash-bound match to user screenshot",
        unmodified_objects=len(scene.objects) - len(changed),
        texts_preserved=True,
        original_files_preserved=True,
        native_executed=False,
        reference_approval=False,
        curve_checks=reports,
        quality_before=inspect(scene),
        quality_after=inspect(candidate),
    )
    assert old_hashes == {str(p): sha(p) for p in parent.rglob("*") if p.is_file()}
    (evidence / "report.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2)
    )
    (evidence / "revision.json").write_text(edits.model_dump_json(indent=2))
    print(
        json.dumps(
            {
                k: result[k]
                for k in [
                    "unmodified_objects",
                    "texts_preserved",
                    "original_files_preserved",
                    "native_executed",
                ]
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("parent", type=Path)
    p.add_argument("evidence", type=Path)
    p.add_argument("reference", type=Path)
    a = p.parse_args()
    run(a.parent, a.evidence, a.reference)
