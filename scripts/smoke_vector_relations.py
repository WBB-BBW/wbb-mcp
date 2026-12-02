"""Offline regression: cumulative foot edits and explicit cross-shape fill checks."""

import argparse
import json
from pathlib import Path
import pymupdf
from PIL import Image, ImageDraw
from conversation_skills_mcp import identity, __version__
from conversation_skills_mcp.runtime import sha
from conversation_skills_mcp.vector_models import VectorScene
from conversation_skills_mcp.vector_edit import VectorRevision, propose
from conversation_skills_mcp.vector_plan import svg
from conversation_skills_mcp.curve_revision import CurveChange, apply_changes
from conversation_skills_mcp.vector_relationships import Relationship, inspect


def run(parent, output, reference, refit_mode=False):
    hashes = {str(p): sha(p) for p in parent.rglob("*") if p.is_file()}
    scene = VectorScene.model_validate(
        json.loads((parent / "job.json").read_text())["spec"]
    )
    change = CurveChange(
        shape_id="complete-body",
        contour_index=0,
        max_deviation_pt=8,
        steps=[
            dict(remove_node=9, split_fraction=0.36394038762152353),
            dict(remove_node=8, split_fraction=0.3933375638115572),
            dict(remove_node=6, split_fraction=0.4907349487178519),
        ],
    )
    if refit_mode:
        change = CurveChange(
            shape_id="complete-body",
            contour_index=0,
            max_deviation_pt=8,
            refit_spans=[
                dict(start_node=a, end_node=b)
                for a, b in [(0, 10), (25, 27), (31, 34), (46, 51), (58, 64), (88, 95)]
            ],
        )
    revision = VectorRevision(
        objects=[
            dict(
                id="reclining-character",
                shape_ids=["complete-body"],
                curve_changes=[change],
            )
        ]
    )
    candidate = propose(scene, revision)
    body = next(o for o in scene.objects if o.id == "reclining-character").shapes[0]
    _, curve = apply_changes(body.model_dump(mode="json"), [change])
    checks = [
        Relationship(
            a=dict(object_id="music_note_pink", shape_id="complete-base"),
            b=dict(object_id="music_note_pink", shape_id="green-rim"),
            kind="border",
            minimum_gap_pt=1,
        ),
        Relationship(
            a=dict(object_id="paint-brush", shape_id="handle"),
            b=dict(object_id="painting-palette", shape_id="white-palette"),
            kind="occludes",
        ),
        Relationship(
            a=dict(object_id="chair-front-arm", shape_id="front-arm"),
            b=dict(object_id="reclining-character", shape_id="complete-body"),
            kind="occludes",
        ),
    ]
    relations = inspect(candidate, checks)
    for a, b in zip(scene.objects, candidate.objects):
        if a.id != "reclining-character":
            assert a == b
        else:
            assert a.shapes[1:] == b.shapes[1:]
    assert scene.texts == candidate.texts
    output.mkdir(parents=True, exist_ok=False)
    imgs = []
    for name, value in [("before", scene), ("after", candidate)]:
        text = svg(value)
        (output / (name + ".svg")).write_text(text)
        with pymupdf.open(stream=text.encode(), filetype="svg") as doc:
            doc[0].get_pixmap().save(output / (name + ".png"))
        imgs.append(Image.open(output / (name + ".png")).convert("RGB"))
    ref = Image.open(reference).convert("RGB")
    assert ref.size == (scene.width, scene.height)
    board = Image.new("RGB", (1320, 440), "#eeeeee")
    draw = ImageDraw.Draw(board)
    for i, (label, img) in enumerate(
        zip(["REFERENCE", "BEFORE", "AFTER - EXPERIMENT"], [ref, *imgs])
    ):
        draw.text((i * 440 + 8, 8), label, fill="black")
        crop = img.crop((470, 410, 900, 755))
        board.paste(crop, (i * 440 + 5, 35))
    board.save(output / "comparison.png")
    assert hashes == {str(p): sha(p) for p in parent.rglob("*") if p.is_file()}
    result = dict(
        generator_version=__version__,
        generator_build_id=identity.BUILD_ID,
        source_job=parent.name,
        source_sha256=hashes[str(parent / "job.json")],
        source_scope="Structural source; not a hash-bound match to user screenshot",
        original_files_preserved=True,
        unchanged_objects=36,
        texts_unchanged=True,
        curve_check=curve,
        relationships=relations,
        native_executed=False,
        overall_reference_approval=False,
    )
    (output / "report.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2)
    )
    (output / "revision.json").write_text(revision.model_dump_json(indent=2))
    print(
        json.dumps(
            dict(
                displacement_bound=curve[
                    "corresponding_curve_displacement_upper_bound_pt"
                ],
                relation_notes=[x["notes"] for x in relations["checks"]],
                original_files_preserved=True,
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("parent", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("reference", type=Path)
    p.add_argument("--refit", action="store_true")
    a = p.parse_args()
    run(a.parent, a.output, a.reference, a.refit)
