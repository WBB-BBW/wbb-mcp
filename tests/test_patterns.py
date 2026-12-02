import pytest
from conversation_skills_mcp.vector_models import VectorScene
from conversation_skills_mcp.patterns import expand_repeats


def scene():
    return VectorScene.model_validate(
        dict(
            title="pattern",
            width=200,
            height=200,
            objects=[
                dict(
                    id="flower",
                    name="flower",
                    shapes=[
                        dict(
                            id="petal",
                            fill="#ee4488",
                            paths=[
                                dict(
                                    points=[
                                        dict(anchor=[130, 95], left=[128, 93]),
                                        dict(anchor=[145, 100]),
                                        dict(anchor=[130, 105]),
                                    ]
                                )
                            ],
                            radial_repeat=dict(center=[100, 100], count=4),
                        )
                    ],
                )
            ],
        )
    )


def test_repeat_rotates_bezier_handles_and_preserves_master():
    s = scene()
    before = s.model_dump()
    expanded, mapping = expand_repeats(s)
    assert len(expanded.objects[0].shapes) == 4
    p = expanded.objects[0].shapes[1].paths[0].points[0]
    assert p.anchor == pytest.approx([105, 130])
    assert p.left == pytest.approx([107, 128])
    assert s.model_dump() == before
    assert [m["angle"] for m in mapping] == [0, 90, 180, 270]
    assert expand_repeats(s) == (expanded, mapping)


def test_repeat_enforces_expanded_limits_and_finite_input():
    s = scene().model_dump()
    s["objects"][0]["shapes"][0]["radial_repeat"]["center"] = [float("nan"), 100]
    with pytest.raises(ValueError):
        VectorScene.model_validate(s)
    s = scene()
    s.objects[0].shapes[0].id = "p" * 57
    with pytest.raises(ValueError, match="56"):
        expand_repeats(s)
    s = scene().model_dump()
    s["objects"][0]["shapes"][0]["radial_repeat"] = None
    expanded, mapping = expand_repeats(VectorScene.model_validate(s))
    assert not mapping
    assert len(expanded.objects[0].shapes) == 1


def test_prepare_freezes_master_and_repeat_map_without_adobe(tmp_path):
    import json
    from conversation_skills_mcp.vector_runtime import VectorStore

    store = VectorStore(tmp_path)
    result = store.prepare_vector(scene())
    path = store.job(result["job_id"])
    record = json.loads((path / "job.json").read_text())
    assert len(record["repeat_map"]) == 4
    assert record["spec"]["objects"][0]["shapes"][0]["radial_repeat"]["count"] == 4
    assert not (path / "output").exists()
