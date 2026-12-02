import json
import subprocess

import pytest
from PIL import Image
from pydantic import ValidationError

from conversation_skills_mcp.vector_models import VectorScene, Lettering
from conversation_skills_mcp.vector_runtime import VectorStore
from conversation_skills_mcp.illustrator import build_script


def object_spec():
    return {
        "id": "letter-c",
        "name": "custom C",
        "shapes": [
            {
                "id": "base",
                "fill": "#77aacc",
                "paths": [
                    {
                        "points": [
                            {"anchor": [0, 0]},
                            {"anchor": [30, 0]},
                            {"anchor": [30, 40]},
                            {"anchor": [0, 40]},
                        ]
                    }
                ],
            }
        ],
    }


def scene_spec():
    return {"title": "study", "width": 100, "height": 100, "objects": [object_spec()]}


def test_vector_scene_keeps_geometry_and_rejects_invalid_shapes():
    s = scene_spec()
    v = VectorScene.model_validate(s)
    assert v.objects[0].shapes[0].paths[0].closed
    s["objects"][0]["shapes"][0]["paths"][0]["closed"] = False
    with pytest.raises(ValidationError, match="closed"):
        VectorScene.model_validate(s)
    s = scene_spec()
    s["objects"][0]["shapes"][0]["paths"][0]["points"][0]["anchor"][0] = float("nan")
    with pytest.raises(ValidationError):
        VectorScene.model_validate(s)


def test_lettering_requires_each_exact_character_and_drawn_geometry():
    glyph = dict(object_spec(), character="C")
    s = {"text": "C", "width": 100, "height": 100, "glyphs": [glyph]}
    assert Lettering.model_validate(s).to_scene().objects[0].id == "letter-c"
    s["text"] = "G"
    with pytest.raises(ValidationError, match="reading order"):
        Lettering.model_validate(s)
    s["text"] = "CC"
    with pytest.raises(ValidationError):
        Lettering.model_validate(s)


def test_reference_and_preparation_do_not_launch_application(tmp_path, monkeypatch):
    store = VectorStore(tmp_path / "w")
    p = tmp_path / "source.png"
    Image.new("RGBA", (40, 40), "red").save(p)
    imported = store.import_asset(str(p))
    read = store.inspect_reference(imported["asset_id"])
    assert read["palette"][0]["color"] == "#ff0000"

    def fail(*a, **k):
        pytest.fail("Preparation launched a process")

    monkeypatch.setattr(subprocess, "run", fail)
    s = scene_spec()
    s["reference_asset_id"] = imported["asset_id"]
    result = store.prepare_vector(VectorScene.model_validate(s))
    assert store.verify_vector(result["job_id"])["status"] == "prepared"
    with pytest.raises(ValueError):
        store.package_vector(result["job_id"])


def test_vector_script_embeds_untrusted_names_as_data(tmp_path):
    s = scene_spec()
    s["title"] = '"; app.quit(); // 中文'
    script = build_script(VectorScene.model_validate(s), tmp_path)
    script.encode("ascii")
    data = next(line for line in script.splitlines() if line.startswith("var cfg="))
    assert json.loads(data[len("var cfg=") : -1])["title"] == s["title"]


def test_vector_prelaunch_and_uncertain_execution_are_distinguished(
    tmp_path, monkeypatch
):
    import conversation_skills_mcp.illustrator as native

    scene = VectorScene(
        title="stage",
        width=100,
        height=100,
        objects=[
            dict(
                id="shape",
                name="shape",
                shapes=[
                    dict(
                        id="base",
                        fill="#ffffff",
                        paths=[
                            dict(
                                points=[
                                    dict(anchor=[0, 0]),
                                    dict(anchor=[20, 0]),
                                    dict(anchor=[0, 20]),
                                ]
                            )
                        ],
                    )
                ],
            )
        ],
    )
    store = VectorStore(tmp_path / "store")
    prepared = store.prepare_vector(scene)

    def unavailable(*args):
        raise RuntimeError("unavailable before native output")

    monkeypatch.setattr(native, "render", unavailable)
    assert store.render_vector(prepared["job_id"])["status"] == "prepared"
    marker_dir = tmp_path / "state"
    marker_dir.mkdir()
    monkeypatch.setattr(native, "STATE", marker_dir)

    def uncertain(scene, out):
        out.mkdir()
        (marker_dir / "illustrator-uncertain.json").write_text(
            json.dumps({"output": str(out)})
        )
        raise RuntimeError("native timeout")

    monkeypatch.setattr(native, "render", uncertain)
    with pytest.raises(RuntimeError, match="timeout"):
        store.render_vector(prepared["job_id"])
    assert store.verify_vector(prepared["job_id"])["status"] == "uncertain"
    with pytest.raises(ValueError, match="already attempted"):
        store.render_vector(prepared["job_id"])
