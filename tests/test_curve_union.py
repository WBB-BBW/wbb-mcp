import copy
import math
import subprocess
import pytest
from conversation_skills_mcp.curve_union import CurveUnion, merge, polygon
from conversation_skills_mcp.vector_models import VectorScene, Shape
from conversation_skills_mcp.vector_edit import VectorRevision, propose
from conversation_skills_mcp.vector_plan import plan
from conversation_skills_mcp.vector_runtime import VectorStore
from conversation_skills_mcp.runtime import sha


def circle(id, x, y, r, color="#ffdd22"):
    k = r * 0.5522847498307936
    return Shape(
        id=id,
        fill=color,
        stroke="#201d1a",
        stroke_width=1.4,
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
    ).model_dump(mode="json")


def obj():
    return dict(
        id="flower",
        name="flower",
        shapes=[circle("p1", 30, 30, 12), circle("p2", 45, 30, 12)],
    )


def recipe(**kw):
    return CurveUnion(shape_ids=["p1", "p2"], result_id="crown", stroke="#201d1a", **kw)


def test_real_curve_union_retains_curves_and_removes_internal_edges():
    o = obj()
    original = copy.deepcopy(o)
    report = merge(o, recipe())
    assert len(o["shapes"]) == 1 and o["shapes"][0]["id"] == "crown"
    assert any(
        p.get("left") or p.get("right")
        for c in o["shapes"][0]["paths"]
        for p in c["points"]
    )
    assert report["numeric_boundary_delta_pt"] < 0.02 and report["holes"] == 0
    expected = polygon(original["shapes"][0]).union(polygon(original["shapes"][1]))
    assert abs(polygon(o["shapes"][0]).area - expected.area) < 0.1
    assert len(o["shapes"][0]["paths"]) == 1


def test_union_preserves_hole_and_handles_fill_only_cover():
    a = circle("p1", 30, 30, 20)
    a["paths"] += circle("hole", 30, 30, 7)["paths"]
    b = circle("p2", 49, 30, 7)
    b["stroke"] = None
    o = dict(shapes=[a, b])
    report = merge(o, recipe())
    assert report["holes"] == 1 and len(o["shapes"][0]["paths"]) == 2
    from shapely.geometry import Point

    assert not polygon(o["shapes"][0]).covers(Point(30, 30))


@pytest.mark.parametrize(
    "damage",
    [
        "color",
        "alpha",
        "stroke",
        "unknown",
        "duplicate",
        "disjoint",
        "interleaved",
        "collision",
        "gradient",
        "repeat",
        "self_intersection",
    ],
)
def test_unsafe_or_ambiguous_unions_fail_before_mutation(damage):
    o = obj()
    r = recipe()
    if damage == "color":
        o["shapes"][1]["fill"] = "#ff0000"
    if damage == "alpha":
        o["shapes"][1]["opacity"] = 50
    if damage == "stroke":
        o["shapes"][1]["stroke_width"] = 4
    if damage == "unknown":
        r.shape_ids = ["p1", "missing"]
    if damage == "duplicate":
        r.shape_ids = ["p1", "p1"]
    if damage == "disjoint":
        o["shapes"][1] = circle("p2", 80, 30, 10)
    if damage == "interleaved":
        o["shapes"].insert(1, circle("center", 35, 30, 2))
    if damage == "collision":
        o["shapes"].append(circle("crown", 35, 30, 2))
    if damage == "gradient":
        o["shapes"][1]["gradient"] = {"kind": "linear"}
    if damage == "repeat":
        o["shapes"][1]["radial_repeat"] = {"count": 5}
    if damage == "self_intersection":
        o["shapes"][0]["paths"] = [
            dict(
                closed=True,
                points=[dict(anchor=p) for p in [(0, 0), (10, 10), (0, 12), (12, 0)]],
            )
        ]
    before = copy.deepcopy(o)
    with pytest.raises(ValueError):
        merge(o, r)
    assert o == before


def test_flower_petals_and_center_remain_independently_editable(tmp_path, monkeypatch):
    petals = [
        circle(
            "p" + str(i),
            40 + 7 * math.cos(i * 2 * math.pi / 5),
            40 + 7 * math.sin(i * 2 * math.pi / 5),
            9,
        )
        for i in range(5)
    ]
    center = circle("center", 40, 40, 3, "#ee3333")
    center["role"] = "detail"
    scene = VectorScene(
        title="union",
        width=100,
        height=100,
        objects=[
            dict(id="flower", name="flower", shapes=petals + [center]),
            dict(id="unrelated", name="unrelated", shapes=[circle("a", 80, 80, 3)]),
        ],
    )
    rev = VectorRevision(
        objects=[
            dict(
                id="flower",
                curve_unions=[
                    dict(
                        shape_ids=[s["id"] for s in petals],
                        result_id="crown",
                        stroke="#201d1a",
                    )
                ],
            )
        ]
    )
    child = propose(scene, rev)
    assert len(child.objects[0].shapes) == 2
    assert child.objects[0].shapes[-1].model_dump(mode="json") == center
    assert child.objects[1] == scene.objects[1]
    store = VectorStore(tmp_path)
    job = store.prepare_vector(scene)
    before = {str(p): sha(p) for p in tmp_path.rglob("*") if p.is_file()}
    monkeypatch.setattr(
        subprocess, "run", lambda *a, **k: pytest.fail("Native launch during plan")
    )
    p = plan(store, job["job_id"], rev)
    assert p["union_checks"][0]["result_id"] == "crown" and p["texts_unchanged"]
    assert before == {str(p): sha(p) for p in tmp_path.rglob("*") if p.is_file()}
    assert p["candidate_sha256"] == plan(store, job["job_id"], rev)["candidate_sha256"]


def test_union_cannot_combine_other_edits_or_select_unrelated_shapes():
    s = VectorScene(title="union", width=100, height=100, objects=[obj()])
    for extra in [
        dict(merge_adjacent=True),
        dict(colors={"#ffdd22": "#ffffff"}),
        dict(shape_ids=["p1"]),
    ]:
        r = VectorRevision(
            objects=[dict(id="flower", curve_unions=[recipe().model_dump()], **extra)]
        )
        with pytest.raises(ValueError):
            propose(s, r)


def test_explicit_object_replacement_preserves_other_objects_and_text():
    s = VectorScene(
        title="repair",
        width=100,
        height=100,
        objects=[
            obj(),
            dict(id="other", name="other", shapes=[circle("o", 80, 80, 3)]),
        ],
    )
    replacement = [circle("new-base", 35, 30, 15)]
    r = VectorRevision(objects=[dict(id="flower", replacement_shapes=replacement)])
    changed = propose(s, r)
    assert changed.objects[0].shapes[0].id == "new-base"
    assert changed.objects[1] == s.objects[1] and changed.texts == s.texts
    for bad in [dict(shape_ids=["p1"]), dict(merge_adjacent=True)]:
        with pytest.raises(ValueError):
            propose(
                s,
                VectorRevision(
                    objects=[dict(id="flower", replacement_shapes=replacement, **bad)]
                ),
            )


def test_replacement_requires_unique_shape_ids_and_complete_base():
    s = VectorScene(title="repair", width=100, height=100, objects=[obj()])
    detail = circle("d", 30, 30, 4)
    detail["role"] = "detail"
    for shapes in [[detail], [circle("x", 30, 30, 4), circle("x", 40, 30, 4)]]:
        with pytest.raises(ValueError):
            propose(
                s,
                VectorRevision(objects=[dict(id="flower", replacement_shapes=shapes)]),
            )
