import json
import pytest
from conversation_skills_mcp.curve_revision import (
    CurveChange,
    apply_changes,
    displacement,
)
from conversation_skills_mcp.vector_edit import propose, VectorRevision
from conversation_skills_mcp.vector_models import Shape, VectorScene
from conversation_skills_mcp.vector_plan import plan
from conversation_skills_mcp.vector_runtime import VectorStore
from conversation_skills_mcp.runtime import sha


def ring():
    def circle(r):
        k = r * 0.55228475
        return dict(
            points=[
                dict(
                    anchor=(50, 50 - r), left=(50 - k, 50 - r), right=(50 + k, 50 - r)
                ),
                dict(
                    anchor=(50 + r, 50), left=(50 + r, 50 - k), right=(50 + r, 50 + k)
                ),
                dict(
                    anchor=(50, 50 + r), left=(50 + k, 50 + r), right=(50 - k, 50 + r)
                ),
                dict(
                    anchor=(50 - r, 50), left=(50 - r, 50 + k), right=(50 - r, 50 - k)
                ),
            ]
        )

    return Shape(id="ring", fill="#2299aa", paths=[circle(35), circle(10)])


def change(shape, index=1, delta=0.2, limit=0.3):
    c = shape.paths[index].model_copy(deep=True)
    p = c.points[0]
    p.right = (p.right[0] + delta, p.right[1])
    return CurveChange(
        shape_id=shape.id, contour_index=index, contour=c, max_deviation_pt=limit
    )


def test_curved_hole_keeps_compound_and_certified_bound():
    s = ring()
    old = s.model_dump()
    result, report = apply_changes(s.model_dump(mode="json"), [change(s)])
    assert len(result["paths"]) == 2 and len(result["paths"][1]["points"]) == 4
    assert report["corresponding_curve_displacement_upper_bound_pt"] == pytest.approx(
        0.2
    )
    assert report["winding_and_containment_preserved"]
    assert report["after_boundary_gap_lower_estimate_pt"] > 20
    assert s.model_dump() == old
    # Every sampled corresponding point is below the proven control-point bound.
    a = s.paths[1].points[0]
    b = s.paths[1].points[1]
    c = change(s).contour.points[0]
    for i in range(101):
        t = i / 100
        weight = 3 * (1 - t) ** 2 * t
        assert weight * abs(c.right[0] - a.right[0]) <= 0.2 + 1e-12
    assert b.anchor == (60, 50)


def test_excess_handles_cannot_hide_behind_unchanged_anchors():
    s = ring()
    with pytest.raises(ValueError, match="displacement"):
        apply_changes(s.model_dump(mode="json"), [change(s, delta=2)])


def test_anchor_count_open_and_unknown_contours_reject():
    s = ring()
    c = change(s)
    c.contour.points.pop()
    with pytest.raises(ValueError, match="anchor count"):
        apply_changes(s.model_dump(mode="json"), [c])
    c = change(s)
    c.contour.closed = False
    with pytest.raises(ValueError, match="closed"):
        apply_changes(s.model_dump(mode="json"), [c])
    c = change(s)
    c.contour_index = 99
    with pytest.raises(ValueError, match="Unknown"):
        apply_changes(s.model_dump(mode="json"), [c])


def test_hole_cannot_escape_even_if_requested_bound_allows_motion():
    s = ring()
    c = change(s, limit=20)
    # Translate hole near the outer boundary, creating an intersection.
    c.contour = s.paths[1].model_copy(deep=True)
    for p in c.contour.points:
        for k in ("anchor", "left", "right"):
            v = getattr(p, k)
            setattr(p, k, (v[0] + 19, v[1] + 19))
    c.max_deviation_pt = 20  # displacement rejects before topology
    with pytest.raises(ValueError):
        apply_changes(s.model_dump(mode="json"), [c])
    c = change(s)
    c.min_gap_pt = 20
    c.contour = s.paths[1].model_copy(deep=True)
    for p in c.contour.points:
        for k in ("anchor", "left", "right"):
            v = getattr(p, k)
            setattr(p, k, (v[0] + 10, v[1]))
    c.max_deviation_pt = 11
    with pytest.raises(ValueError, match="gap"):
        apply_changes(s.model_dump(mode="json"), [c])


def test_self_intersection_and_winding_change_reject():
    s = Shape(
        id="ring",
        fill="#2299aa",
        paths=[
            dict(points=[dict(anchor=p) for p in [(0, 0), (10, 0), (10, 10), (0, 10)]])
        ],
    )
    c = CurveChange(
        shape_id="ring",
        contour_index=0,
        contour=s.paths[0].model_copy(deep=True),
        max_deviation_pt=20,
    )
    c.contour.points.reverse()
    with pytest.raises(ValueError, match="winding"):
        apply_changes(s.model_dump(mode="json"), [c])
    c.contour.points = [s.paths[0].points[i] for i in [0, 2, 1, 3]]
    with pytest.raises(ValueError):
        apply_changes(s.model_dump(mode="json"), [c])


def test_hole_cannot_become_disjoint_without_touching_boundaries():
    s = ring()
    for contour in s.paths:
        for point in contour.points:
            for key in ("anchor", "left", "right"):
                xy = getattr(point, key)
                setattr(point, key, (xy[0] / 10, xy[1] / 10))
    c = change(s, delta=0, limit=10)
    for point in c.contour.points:
        for key in ("anchor", "left", "right"):
            xy = getattr(point, key)
            setattr(point, key, (xy[0] + 6, xy[1]))
    with pytest.raises(ValueError, match="containment"):
        apply_changes(s.model_dump(mode="json"), [c])


def test_duplicate_mixed_and_unselected_edits_reject():
    s = ring()
    c = change(s)
    with pytest.raises(ValueError, match="Duplicate"):
        apply_changes(s.model_dump(mode="json"), [c, c])
    scene = VectorScene(
        title="ring",
        width=100,
        height=100,
        objects=[dict(id="o", name="o", shapes=[s])],
    )
    with pytest.raises(ValueError, match="cannot combine"):
        propose(
            scene,
            VectorRevision(
                objects=[dict(id="o", curve_changes=[c], simplify_straight=True)]
            ),
        )
    bad = c.model_copy(update={"shape_id": "unknown"})
    with pytest.raises(ValueError, match="selected"):
        propose(scene, VectorRevision(objects=[dict(id="o", curve_changes=[bad])]))
    repeated = s.model_dump(mode="json")
    repeated["radial_repeat"] = dict(center=(50, 50), count=8)
    with pytest.raises(ValueError, match="expansion"):
        apply_changes(repeated, [c])


def test_preview_binding_preserves_native_input_and_parents(tmp_path, monkeypatch):
    s = ring()
    scene = VectorScene(
        title="ring",
        width=100,
        height=100,
        objects=[dict(id="o", name="o", shapes=[s])],
    )
    store = VectorStore(tmp_path)
    j = store.prepare_vector(scene)
    before = {str(p): sha(p) for p in tmp_path.rglob("*") if p.is_file()}
    import subprocess

    monkeypatch.setattr(
        subprocess, "run", lambda *a, **k: pytest.fail("Native execution")
    )
    revision = VectorRevision(objects=[dict(id="o", curve_changes=[change(s)])])
    result = plan(store, j["job_id"], revision)
    assert len(result["curve_checks"]) == 1
    assert result["curve_checks"][0]["winding_and_containment_preserved"]
    assert before == {str(p): sha(p) for p in tmp_path.rglob("*") if p.is_file()}
    assert (
        json.loads(json.dumps(result))["candidate_spec"]["objects"][0]["shapes"][0][
            "paths"
        ][1]["points"][0]["right"][0]
        > 55.5
    )
    assert displacement(s.paths[1], change(s).contour) <= 0.3
