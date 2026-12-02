import math
import pytest
from conversation_skills_mcp.vector_models import Contour, VectorScene
from conversation_skills_mcp.curve_quality import join, smooth, inspect
from conversation_skills_mcp.curve_revision import CurveChange, apply_changes
from conversation_skills_mcp.cubic_merge import split, remove


def curved():
    return Contour(
        points=[
            dict(anchor=(0, 0)),
            dict(anchor=(10, 0), left=(9, 0), right=(10, 1)),
            dict(anchor=(10, 10)),
            dict(anchor=(0, 10)),
        ]
    )


def subdivided():
    left, right = split(((0, 0), (0, -4), (10, -4), (10, 0)), 0.4)
    return Contour(
        points=[
            dict(anchor=left[0], right=left[1]),
            dict(anchor=left[3], left=left[2], right=right[1]),
            dict(anchor=right[3], left=right[2]),
            dict(anchor=(10, 10)),
            dict(anchor=(0, 10)),
        ]
    )


def test_join_handles_and_explicit_smoothing_preserve_other_nodes():
    c = curved()
    before = c.model_dump()
    assert join(c, 1)["tangent_angle_deg"] == pytest.approx(90)
    out = smooth(c, [1])
    assert join(out, 1)["tangent_angle_deg"] < 1e-5
    for i in (0, 2, 3):
        assert out.points[i] == c.points[i]
    for i in range(4):
        assert out.points[i].anchor == c.points[i].anchor
    assert math.dist(out.points[1].left, out.points[1].anchor) == pytest.approx(1)
    assert c.model_dump() == before


def test_corner_intent_is_not_inferred_and_bad_indices_reject():
    c = curved()
    for ids in [[0], [10], [-1], [1, 1]]:
        with pytest.raises(ValueError):
            smooth(c, ids)
    c.closed = False
    with pytest.raises(ValueError):
        smooth(c, [1])
    c = curved()
    c.points[1].right = (9, 0)
    with pytest.raises(ValueError, match="cusp"):
        smooth(c, [1])
    for payload in [
        dict(),
        dict(contour=curved(), smooth_nodes=[1]),
        dict(smooth_nodes=[-1]),
        dict(remove_node=1, contour=curved()),
    ]:
        with pytest.raises(ValueError):
            CurveChange(shape_id="s", contour_index=0, max_deviation_pt=2, **payload)


def test_diagnostic_reports_candidates_instead_of_auto_corner_errors():
    c = curved()
    s = VectorScene(
        title="quality",
        width=100,
        height=100,
        objects=[
            dict(id="o", name="o", shapes=[dict(id="s", fill="#ff0000", paths=[c])])
        ],
    )
    before = s.model_dump()
    r = inspect(s, max_findings=1)
    assert r["counts"]["tangent_break_candidate"] >= 1 and r["truncated"]
    assert len(r["findings"]) == 1 and r["findings"][0]["object_id"] == "o"
    assert s.model_dump() == before
    line = Contour(
        points=[dict(anchor=(0, 0)), dict(anchor=(10, 0)), dict(anchor=(20, 0))],
        closed=False,
    )
    assert join(line, 0) is None
    j = join(line, 1)
    assert j["tangent_angle_deg"] == 0 and j["curvature_in_per_pt"] is None


def test_explicit_node_smoothing_is_bounded_and_keeps_compound_checks():
    c = curved()
    shape = dict(id="s", fill="#ff0000", paths=[c.model_dump(mode="json")])
    with pytest.raises(ValueError, match="displacement"):
        apply_changes(
            shape,
            [
                CurveChange(
                    shape_id="s",
                    contour_index=0,
                    smooth_nodes=[1],
                    max_deviation_pt=0.01,
                )
            ],
        )
    _, r = apply_changes(
        shape,
        [
            CurveChange(
                shape_id="s", contour_index=0, smooth_nodes=[1], max_deviation_pt=1
            )
        ],
    )
    assert r["join_checks"][0]["after"]["tangent_angle_deg"] < 1e-5
    assert r["winding_and_containment_preserved"]


def test_exact_subdivision_can_be_removed_with_near_zero_bound():
    c = subdivided()
    out, bound, r = remove(c, 1, 0.4)
    assert len(out.points) == 4 and bound < 1e-12
    assert out.points[0].right == pytest.approx((0, -4))
    assert out.points[1].left == pytest.approx((10, -4))
    shape = dict(id="s", fill="#ff0000", paths=[c.model_dump(mode="json")])
    _, report = apply_changes(
        shape,
        [
            CurveChange(
                shape_id="s",
                contour_index=0,
                remove_node=1,
                split_fraction=0.4,
                max_deviation_pt=0.001,
            )
        ],
    )
    assert report["merge_checks"][0]["anchors_after"] == 4
    assert r["anchors_before"] == 5


def test_merge_bound_covers_both_segments_and_rejects_tight_limit():
    c = subdivided()
    c.points[1].anchor = (c.points[1].anchor[0] + 0.3, c.points[1].anchor[1] + 0.2)
    out, bound, _ = remove(c, 1, 0.4)
    assert bound > 0.1

    def at(controls, t):
        return tuple(
            sum(
                v[k] * w
                for v, w in zip(
                    controls,
                    [(1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t * t, t**3],
                )
            )
            for k in (0, 1)
        )

    from conversation_skills_mcp.curve_quality import segment

    merged = segment(out.points[0], out.points[1])
    for i in range(101):
        u = i / 100
        for old, t in [
            (segment(c.points[0], c.points[1]), 0.4 * u),
            (segment(c.points[1], c.points[2]), 0.4 + 0.6 * u),
        ]:
            assert math.dist(at(old, u), at(merged, t)) <= bound + 1e-12
    shape = dict(id="s", fill="#ff0000", paths=[c.model_dump(mode="json")])
    with pytest.raises(ValueError, match="displacement"):
        apply_changes(
            shape,
            [
                CurveChange(
                    shape_id="s",
                    contour_index=0,
                    remove_node=1,
                    split_fraction=0.4,
                    max_deviation_pt=bound / 2,
                )
            ],
        )
    for i in [0, 99]:
        with pytest.raises(ValueError):
            remove(c, i, 0.4)
    for t in [0, 1, float("nan")]:
        with pytest.raises(ValueError):
            remove(c, 1, t)


def test_endpoint_curvature_matches_known_parabola():
    from conversation_skills_mcp.curve_quality import curvature

    controls = ((0, 0), (1 / 3, 0), (2 / 3, 1 / 3), (1, 1))
    assert curvature(controls, False) == pytest.approx(2)
    assert curvature(controls, True) == pytest.approx(2 / (5**1.5))
