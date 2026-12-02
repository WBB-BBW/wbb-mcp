import math
import pytest
from conversation_skills_mcp.vector_models import Contour
from conversation_skills_mcp.curve_refit import RefitSpan, refit, at, restricted
from conversation_skills_mcp.curve_revision import CurveChange, apply_changes
from conversation_skills_mcp.curve_quality import segment


def line_span():
    points = []
    for i in range(4):
        x = i * 5
        points.append(
            dict(
                anchor=(x, 0),
                left=(x - 5 / 3, 0) if i > 0 else None,
                right=(x + 5 / 3, 0) if i < 3 else None,
            )
        )
    points.extend([dict(anchor=(15, 10)), dict(anchor=(0, 10))])
    return Contour(points=points)


def test_multisegment_refit_reduces_anchors_and_preserves_external_geometry():
    c = line_span()
    before = c.model_dump()
    out, bound, r = refit(c, RefitSpan(start_node=0, end_node=3))
    assert len(out.points) == 4 and bound < 1e-12
    assert (
        out.points[0].anchor == c.points[0].anchor
        and out.points[1].anchor == c.points[3].anchor
    )
    assert out.points[2:] == c.points[4:]
    assert (
        out.points[0].left == c.points[0].left
        and out.points[1].right == c.points[3].right
    )
    assert r["parameter_knots"] == pytest.approx([0, 1 / 3, 2 / 3, 1])
    assert c.model_dump() == before


def test_full_piece_bound_covers_points_not_used_for_fit():
    c = line_span()
    for k in ("anchor", "left", "right"):
        p = getattr(c.points[1], k)
        setattr(c.points[1], k, (p[0], p[1] + 1))
    out, bound, r = refit(c, RefitSpan(start_node=0, end_node=3))
    assert bound >= 1
    fitted = segment(out.points[0], out.points[1])
    for i in range(3):
        original = segment(c.points[i], c.points[i + 1])
        lo, hi = r["parameter_knots"][i : i + 2]
        for j in range(102):
            t = j / 101
            assert (
                math.dist(at(original, t), at(fitted, lo + (hi - lo) * t))
                <= bound + 1e-10
            )
    assert r["endpoint_tangent_directions_preserved"]


def test_bound_rejects_fit_without_mutating_original_shape():
    c = line_span()
    for key in ("anchor", "left", "right"):
        xy = getattr(c.points[1], key)
        setattr(c.points[1], key, (xy[0], xy[1] + 1))
    shape = dict(id="s", fill="#00aaff", paths=[c.model_dump(mode="json")])
    before = str(shape)
    with pytest.raises(ValueError, match="displacement"):
        apply_changes(
            shape,
            [
                CurveChange(
                    shape_id="s",
                    contour_index=0,
                    refit_span=dict(start_node=0, end_node=3),
                    max_deviation_pt=0.01,
                )
            ],
        )
    assert str(shape) == before


def test_refit_rejects_sharp_protected_unknown_and_open_spans():
    c = line_span()
    with pytest.raises(ValueError, match="protected"):
        refit(c, RefitSpan(start_node=0, end_node=3, protected_nodes=[1]))
    with pytest.raises(ValueError, match="Unknown"):
        refit(c, RefitSpan(start_node=0, end_node=3, protected_nodes=[99]))
    c.points[1].right = (5, 2)
    with pytest.raises(ValueError, match="sharp"):
        refit(c, RefitSpan(start_node=0, end_node=3))
    c = line_span()
    c.closed = False
    with pytest.raises(ValueError):
        refit(c, RefitSpan(start_node=0, end_node=3))
    for args in [
        dict(start_node=2, end_node=3),
        dict(start_node=3, end_node=2),
        dict(start_node=0, end_node=40),
        dict(start_node=0, end_node=3, protected_nodes=[-1]),
    ]:
        with pytest.raises(ValueError):
            RefitSpan(**args)


def test_piece_restriction_is_de_casteljau_subcurve():
    controls = ((0, 0), (3, 8), (7, -4), (10, 0))
    c = restricted(controls, 0.2, 0.8)
    for i in range(101):
        t = i / 100
        assert at(c, t) == pytest.approx(at(controls, 0.2 + 0.6 * t))


def test_refit_mode_reuses_closed_shape_topology_checks():
    c = line_span()
    shape = dict(id="s", fill="#00aaff", paths=[c.model_dump(mode="json")])
    out, r = apply_changes(
        shape,
        [
            CurveChange(
                shape_id="s",
                contour_index=0,
                refit_span=dict(start_node=0, end_node=3),
                max_deviation_pt=0.001,
            )
        ],
    )
    assert len(out["paths"][0]["points"]) == 4
    assert r["winding_and_containment_preserved"] and len(r["refit_checks"]) == 1
    with pytest.raises(ValueError):
        CurveChange(
            shape_id="s",
            contour_index=0,
            refit_span=dict(start_node=0, end_node=3),
            smooth_nodes=[1],
            max_deviation_pt=1,
        )


def test_disjoint_and_shared_endpoint_spans_keep_original_indexing():
    from conversation_skills_mcp.curve_refit import refit_many

    c = line_span()
    points = []
    for i in range(7):
        x = i * 5
        points.append(
            dict(
                anchor=(x, 0),
                left=(x - 5 / 3, 0) if i else None,
                right=(x + 5 / 3, 0) if i < 6 else None,
            )
        )
    points.extend([dict(anchor=(30, 10)), dict(anchor=(0, 10))])
    c = Contour(points=points)
    requests = [
        RefitSpan(start_node=3, end_node=6),
        RefitSpan(start_node=0, end_node=3),
    ]
    old = c.model_dump()
    out, bound, r = refit_many(c, requests)
    assert len(out.points) == 5 and bound < 1e-12 and c.model_dump() == old
    assert out.points[1].anchor == (15, 0) and out.points[2].anchor == (30, 0)
    assert len(r["spans"]) == 2
    with pytest.raises(ValueError, match="overlap"):
        refit_many(
            c,
            [RefitSpan(start_node=0, end_node=4), RefitSpan(start_node=3, end_node=6)],
        )
    with pytest.raises(ValueError, match="protected"):
        refit_many(
            c,
            [
                RefitSpan(start_node=0, end_node=3),
                RefitSpan(start_node=3, end_node=6, protected_nodes=[2]),
            ],
        )
