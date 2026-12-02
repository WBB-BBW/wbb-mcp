import json

import pytest
from PIL import Image
from pydantic import ValidationError

from conversation_skills_mcp.models import Poster, Video
from conversation_skills_mcp.runtime import Store


def make_spec(asset_id):
    return Poster(
        title="test",
        width=100,
        height=100,
        assets=[dict(id="fruit", name="fruit", asset_id=asset_id, x=0, y=0, width=50)],
    )


def test_import_freezes_copy_and_prepare_does_not_render(tmp_path):
    store = Store(tmp_path / "workspace")
    src = tmp_path / "input.png"
    Image.new("RGBA", (30, 40), (1, 2, 3, 255)).save(src)
    imported = store.import_asset(str(src))
    assert imported["width"] == 30
    src.unlink()
    result = store.prepare(make_spec(imported["asset_id"]))
    job = store.job(result["job_id"])
    assert result["status"] == "prepared" and not (job / "output").exists()
    assert (
        json.loads((job / "job.json").read_text())["input_hashes"][imported["asset_id"]]
        == imported["sha256"]
    )
    assert store.prepare(make_spec(imported["asset_id"]))["job_id"] != result["job_id"]
    with pytest.raises(ValueError, match="completed"):
        store.package(result["job_id"])


def test_bad_crop_and_transparent_regions_rejected(tmp_path):
    store = Store(tmp_path / "w")
    p = tmp_path / "blank.png"
    Image.new("RGBA", (20, 20)).save(p)
    imported = store.import_asset(str(p))
    spec = make_spec(imported["asset_id"])
    with pytest.raises(ValueError, match="transparent"):
        store.prepare(spec)
    spec.assets[0].crop = (0, 0, 21, 20)
    with pytest.raises(ValueError, match="Crop"):
        store.prepare(spec)


def test_workspace_traversal_rejected(tmp_path):
    store = Store(tmp_path / "w")
    for value in ("../secret", "a/../../b", "/tmp/anything"):
        with pytest.raises(ValueError):
            store.job(value)
        with pytest.raises(ValueError):
            store.asset(value)


def test_strict_manifest_and_finite_values():
    valid = make_spec("a" * 24 + ".png").model_dump()
    valid["assets"][0]["x"] = float("nan")
    with pytest.raises(ValidationError):
        Poster.model_validate(valid)
    valid = make_spec("a" * 24 + ".png").model_dump()
    valid["arbitrary_script"] = "malicious()"
    with pytest.raises(ValidationError):
        Poster.model_validate(valid)
    valid.pop("arbitrary_script")
    valid["assets"].append(valid["assets"][0])
    with pytest.raises(ValidationError, match="unique"):
        Poster.model_validate(valid)


def test_last_frame_must_be_finished():
    spec = Video().model_dump()
    spec["layers"][-1].update(start=3.7, fade=0.3)
    with pytest.raises(ValidationError, match="last frame"):
        Video.model_validate(spec)


def test_changed_prepared_asset_never_reaches_adobe(tmp_path, monkeypatch):
    import conversation_skills_mcp.photoshop as adapter

    store = Store(tmp_path / "workspace")
    source = tmp_path / "input.png"
    Image.new("RGBA", (30, 40), "green").save(source)
    imported = store.import_asset(str(source))
    job = store.prepare(make_spec(imported["asset_id"]))
    Image.new("RGBA", (30, 40), "red").save(store.asset(imported["asset_id"]))

    def must_not_run(*args, **kwargs):
        pytest.fail("Changed input reached Adobe")

    monkeypatch.setattr(adapter, "render_poster", must_not_run)
    with pytest.raises(ValueError, match="Input changed"):
        store.render(job["job_id"])
