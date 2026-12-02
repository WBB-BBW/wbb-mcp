"""Revision previews are pure; constrained shape edits preserve unrelated geometry."""

import json
import subprocess
import pytest
from conversation_skills_mcp.vector_models import VectorScene
from conversation_skills_mcp.vector_runtime import VectorStore
from conversation_skills_mcp.vector_edit import VectorRevision, propose, revise
from conversation_skills_mcp.vector_plan import plan
from conversation_skills_mcp.runtime import sha, write_json


def scene():
    def shape(id, x, color):
        return dict(
            id=id,
            fill=color,
            paths=[
                dict(
                    points=[
                        dict(anchor=p)
                        for p in [
                            (x, 0),
                            (x + 5, 0),
                            (x + 10, 0),
                            (x + 10, 10),
                            (x, 10),
                        ]
                    ]
                )
            ],
        )

    return VectorScene(
        title="plan",
        width=100,
        height=100,
        objects=[
            dict(
                id="one",
                name="one",
                shapes=[
                    shape("selected", 0, "#ff0000"),
                    shape("untouched", 20, "#ff0000"),
                ],
            ),
            dict(id="two", name="two", shapes=[shape("other", 60, "#00ff00")]),
        ],
    )


def revision():
    return VectorRevision(
        objects=[
            dict(
                id="one",
                shape_ids=["selected"],
                simplify_straight=True,
                colors={"#ff0000": "#0000ff"},
            )
        ]
    )


def test_preview_changes_no_files_or_native_calls(tmp_path, monkeypatch):
    store = VectorStore(tmp_path)
    job = store.prepare_vector(scene())
    before = {
        str(p.relative_to(tmp_path)): sha(p) for p in tmp_path.rglob("*") if p.is_file()
    }

    def forbidden(*a, **k):
        raise AssertionError("Preview launched native process")

    monkeypatch.setattr(subprocess, "run", forbidden)
    a = plan(store, job["job_id"], revision())
    b = plan(store, job["job_id"], revision())
    assert a["plan_token"] == b["plan_token"] and not a["can_apply"]
    assert a["unchanged_object_ids"] == ["two"] and a["changes"][0][
        "unchanged_shape_ids"
    ] == ["untouched"]
    assert a["candidate_spec"]["objects"][0]["shapes"][0]["fill"] == "#0000ff"
    assert (
        len(a["candidate_spec"]["objects"][0]["shapes"][0]["paths"][0]["points"]) == 4
    )
    assert before == {
        str(p.relative_to(tmp_path)): sha(p) for p in tmp_path.rglob("*") if p.is_file()
    }
    assert (
        a["previews"]["before_svg"].startswith("<svg")
        and "#ed4b61" in a["previews"]["overlay_svg"]
    )


def test_shape_scope_and_future_revision_reject_without_parent_mutation():
    s = scene()
    old = s.model_dump()
    for ids in [["missing"], ["selected", "selected"]]:
        with pytest.raises(ValueError):
            propose(
                s,
                VectorRevision(
                    objects=[dict(id="one", shape_ids=ids, simplify_straight=True)]
                ),
            )
    assert old == s.model_dump()


def test_stale_plan_rejected_and_child_bound_to_reviewed_candidate(
    tmp_path, monkeypatch
):
    store = VectorStore(tmp_path)
    job = store.prepare_vector(scene())
    p = store.job(job["job_id"])
    d = json.loads((p / "job.json").read_text())
    d["status"] = "completed"
    write_json(p / "job.json", d)
    monkeypatch.setattr(store, "verify_vector", lambda *_: {"status": "completed"})
    proposal = plan(store, job["job_id"], revision())
    before = (p / "job.json").read_bytes()
    with pytest.raises(ValueError, match="plan changed"):
        revise(store, job["job_id"], revision(), "0" * 64)
    assert len(list((tmp_path / "jobs").iterdir())) == 1
    child = revise(store, job["job_id"], revision(), proposal["plan_token"])
    c = json.loads((store.job(child["job_id"]) / "job.json").read_text())
    assert c["spec"] == proposal["candidate_spec"] and c["revision_plan"][
        "parent_job_sha256"
    ] == sha(p / "job.json")
    assert c["review_required"] and (p / "job.json").read_bytes() == before
    d["spec"]["title"] = "changed parent"
    write_json(p / "job.json", d)
    with pytest.raises(ValueError, match="plan changed"):
        revise(store, job["job_id"], revision(), proposal["plan_token"])


def test_selected_merge_does_not_cross_unselected_shape():
    s = scene()
    v = s.model_dump()
    obj = v["objects"][0]
    third = json.loads(json.dumps(obj["shapes"][0]))
    third["id"] = "third"
    for p in third["paths"][0]["points"]:
        p["anchor"][0] += 10
    obj["shapes"].append(third)
    out = propose(
        VectorScene.model_validate(v),
        VectorRevision(
            objects=[
                dict(
                    id="one",
                    shape_ids=["selected", "third"],
                    merge_adjacent=True,
                    colors={"#ff0000": "#0000ff"},
                )
            ]
        ),
    )
    assert (
        len(out.objects[0].shapes) == 3 and out.objects[0].shapes[1].fill == "#ff0000"
    )
