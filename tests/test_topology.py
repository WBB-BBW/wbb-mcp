from conversation_skills_mcp.vector_models import VectorScene
from conversation_skills_mcp.topology import inspect, flatten


def scene(paths):
    return VectorScene(
        title="topology",
        width=100,
        height=100,
        objects=[
            dict(
                id="obj",
                name="obj",
                shapes=[dict(id="shape", fill="#ffffff", paths=paths)],
            )
        ],
    )


def test_hole_depth_and_crossing_curves_have_locations():
    def contour(points):
        return dict(points=[dict(anchor=p) for p in points])

    outer = contour([(0, 0), (80, 0), (80, 80), (0, 80)])
    hole = contour([(20, 20), (40, 20), (40, 40), (20, 40)])
    r = inspect(scene([outer, hole]))
    assert [c["nesting_depth"] for c in r["contours"]] == [0, 1]
    assert not r["findings"]
    # Non-zero-area crossing, so it reaches the topology check rather than zero-area rejection.
    crossed = contour([(0, 0), (80, 70), (0, 60), (60, 0)])
    r = inspect(scene([crossed]))
    assert any(
        f["code"] == "self_intersection" and f["location"] for f in r["findings"]
    )
    curve = (
        scene(
            [
                dict(
                    points=[
                        dict(anchor=[0, 0], right=[0, -30]),
                        dict(anchor=[80, 0], left=[80, -30]),
                        dict(anchor=[40, 0]),
                    ]
                )
            ]
        )
        .objects[0]
        .shapes[0]
        .paths[0]
    )
    assert len(flatten(curve)) > 5


def test_semantic_merge_does_not_merge_across_other_color_or_curve():
    from conversation_skills_mcp.vector_edit import merge_adjacent
    def box(id,x,color):
        return dict(id=id,fill=color,opacity=100,role='base',paths=[dict(closed=True,points=[dict(anchor=p,left=None,right=None) for p in [(x,0),(x+10,0),(x+10,10),(x,10)]])])
    a,b=box('a',0,'#000000'),box('b',10,'#000000')
    assert len(merge_adjacent([a,b]))==1
    a,b,c=box('a',0,'#000000'),box('b',10,'#ffffff'),box('c',20,'#000000')
    assert len(merge_adjacent([a,b,c]))==3
