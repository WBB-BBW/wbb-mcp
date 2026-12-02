import pytest
from conversation_skills_mcp.vector_relationships import Relationship, inspect
from conversation_skills_mcp.vector_models import VectorScene, Contour
from conversation_skills_mcp.curve_revision import CurveChange, apply_changes


def rectangle(id, x, y, w, h, **kw):
    return dict(
        id=id,
        fill="#00aaff",
        paths=[
            dict(
                points=[
                    dict(anchor=p)
                    for p in [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
                ]
            )
        ],
        **kw,
    )


def scene():
    return VectorScene(
        title="relations",
        width=100,
        height=100,
        objects=[
            dict(
                id="o",
                name="o",
                shapes=[
                    rectangle("outer", 0, 0, 50, 50),
                    rectangle("inner", 10, 10, 30, 30),
                ],
            )
        ],
    )


def check(kind="border", **kw):
    return Relationship(
        a=dict(object_id="o", shape_id="outer"),
        b=dict(object_id="o", shape_id="inner"),
        kind=kind,
        **kw,
    )


def test_nested_border_checks_minimum_and_sampled_maximum():
    s = scene()
    before = s.model_dump()
    r = inspect(s, [check(minimum_gap_pt=9, maximum_sample_gap_pt=11)])["checks"][0]
    assert r["passed_numeric"] and r["minimum_boundary_gap_estimate_pt"] == 10
    assert r["sampled_gap_max_pt"] == pytest.approx(10)
    assert not inspect(s, [check(minimum_gap_pt=10)])["checks"][0][
        "passed_numeric"
    ]  # uncertainty margin
    assert s.model_dump() == before


def test_occlusion_reports_order_not_actual_visibility():
    s = scene()
    r = check(kind="occludes")
    r.a, r.b = r.b, r.a
    out = inspect(s, [r])["checks"][0]
    assert out["passed_numeric"] and out["a_later_in_draw_order"]
    assert out["intersection_fraction_of_b"] == pytest.approx(0.36)
    assert not inspect(s, [check(kind="occludes")])["checks"][0]["passed_numeric"]


def test_coincident_stroke_stack_warns_instead_of_claiming_border_width():
    s = scene()
    s.objects[0].shapes[1] = s.objects[0].shapes[0].model_copy(deep=True)
    s.objects[0].shapes[1].id = "inner"
    s.objects[0].shapes[1].stroke = "#000000"
    r = inspect(s, [check()])["checks"][0]
    assert "coincident_fill_boundaries_check_stroke_stack" in r["notes"]
    assert "stroke_not_measured" in r["notes"]
    assert not inspect(s, [check(minimum_gap_pt=1)])["checks"][0]["passed_numeric"]


def test_relations_use_even_odd_holes_and_reject_unknown_or_unexpanded():
    s = scene()
    s.objects[0].shapes[0].paths.append(
        s.objects[0].shapes[1].paths[0].model_copy(deep=True)
    )
    assert not inspect(s, [check("contains")])["checks"][0]["passed_numeric"]
    r = check()
    r.a.shape_id = "unknown"
    with pytest.raises(ValueError):
        inspect(scene(), [r])
    s = scene()
    s.objects[0].shapes[0].radial_repeat = {"bad": "invalid"}
    with pytest.raises(ValueError):
        inspect(s, [check()])
    with pytest.raises(ValueError):
        Relationship(
            a=dict(object_id="o", shape_id="s"),
            b=dict(object_id="o", shape_id="s"),
            kind="border",
        )


def shape():
    c = Contour(
        points=[
            dict(anchor=(0, 0)),
            dict(anchor=(10, 0), left=(9, 0), right=(10, 1)),
            dict(anchor=(10, 10), left=(10, 9), right=(9, 10)),
            dict(anchor=(0, 10)),
        ]
    )
    return dict(id="s", fill="#00aaff", paths=[c.model_dump(mode="json")])


def test_sequence_budget_accumulates_instead_of_resetting_each_step():
    s = shape()
    before = str(s)
    payload = dict(
        shape_id="s",
        contour_index=0,
        steps=[dict(smooth_nodes=[1]), dict(smooth_nodes=[2])],
    )
    with pytest.raises(ValueError, match="Cumulative"):
        apply_changes(s, [CurveChange(max_deviation_pt=1, **payload)])
    _, r = apply_changes(s, [CurveChange(max_deviation_pt=2, **payload)])
    seq = r["sequence_checks"][0]
    assert seq["cumulative_bound_pt"] == pytest.approx(
        sum(x["displacement_bound_pt"] for x in seq["steps"])
    )
    assert seq["cumulative_bound_pt"] > 1
    assert str(s) == before


def test_sequences_validate_modes_step_indices_and_every_intermediate():
    for steps in [
        [],
        [dict()],
        [dict(smooth_nodes=[-1])],
        [dict(remove_node=1, smooth_nodes=[2])],
    ]:
        with pytest.raises(ValueError):
            CurveChange(shape_id="s", contour_index=0, steps=steps, max_deviation_pt=2)
    with pytest.raises(ValueError, match="Unknown"):
        apply_changes(
            shape(),
            [
                CurveChange(
                    shape_id="s",
                    contour_index=0,
                    steps=[dict(smooth_nodes=[1]), dict(smooth_nodes=[99])],
                    max_deviation_pt=2,
                )
            ],
        )
