"""Offline radial-pattern curve-candidate regression; never launches Adobe or edits parent."""

import argparse
import json
from pathlib import Path
import pymupdf
from conversation_skills_mcp.vector_runtime import VectorStore
from conversation_skills_mcp.vector_models import VectorScene
from conversation_skills_mcp.vector_edit import VectorRevision
from conversation_skills_mcp.vector_plan import plan
from conversation_skills_mcp.runtime import sha


def run(workspace, job_id, evidence):
    store = VectorStore(workspace)
    parent = store.job(job_id)
    before = {str(p): sha(p) for p in parent.rglob("*") if p.is_file()}
    scene = VectorScene.model_validate(
        json.loads((parent / "job.json").read_text())["spec"]
    )
    obj = next(o for o in scene.objects if o.id == "flower_01")
    shape = next(s for s in obj.shapes if s.id == "complete-disk")
    contour = shape.paths[0].model_copy(deep=True)
    point = contour.points[0]
    old = point.right or point.anchor
    point.right = (old[0] + 0.15, old[1])
    proposal = plan(
        store,
        job_id,
        VectorRevision(
            objects=[
                dict(
                    id=obj.id,
                    shape_ids=[shape.id],
                    curve_changes=[
                        dict(
                            shape_id=shape.id,
                            contour_index=0,
                            contour=contour,
                            max_deviation_pt=0.2,
                            min_gap_pt=0.1,
                        )
                    ],
                )
            ]
        ),
    )
    assert before == {str(p): sha(p) for p in parent.rglob("*") if p.is_file()}
    assert len(proposal["unchanged_object_ids"]) == len(scene.objects) - 1
    assert proposal["texts_unchanged"] and proposal["canvas_unchanged"]
    evidence.mkdir(parents=True, exist_ok=False)
    (evidence / "plan.json").write_text(
        json.dumps(proposal, ensure_ascii=False, indent=2)
    )
    for key, svg in proposal["previews"].items():
        (evidence / (key + ".svg")).write_text(svg)
        with pymupdf.open(stream=svg.encode(), filetype="svg") as doc:
            doc[0].get_pixmap().save(evidence / (key + ".png"))
    result = dict(
        job_id=job_id,
        parent_files_preserved=True,
        unchanged_objects=len(proposal["unchanged_object_ids"]),
        unchanged_texts=len(scene.texts),
        curve_checks=proposal["curve_checks"],
        native_executed=False,
        visual_reference_approval=False,
    )
    (evidence / "report.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("workspace", type=Path)
    p.add_argument("job_id")
    p.add_argument("evidence", type=Path)
    a = p.parse_args()
    run(a.workspace, a.job_id, a.evidence)
