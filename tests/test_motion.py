from pathlib import Path
import shutil

from PIL import Image, ImageDraw
import pytest
from pydantic import ValidationError

from conversation_skills_mcp.models import Motion, Video
from conversation_skills_mcp.motion import (
    _compose_frame,
    _expected_final,
    _load_layers,
    render_video,
)


def layers(tmp_path: Path, size=(64, 64)):
    target = tmp_path / "output" / "layers"
    target.mkdir(parents=True)
    Image.new("RGBA", size, "#eee9dd").save(target / "background.png")
    for name, color, box in [
        ("subjects", "#d53b40", (8, 8, 47, 47)),
        ("title", "#246b37", (24, 16, 55, 47)),
        ("typography", "#ffffff", (32, 24, 39, 31)),
    ]:
        image = Image.new("RGBA", size)
        ImageDraw.Draw(image).rectangle(box, fill=color)
        image.save(target / f"{name}.png")
    return target


def config(**kwargs):
    return Video(
        duration=1,
        fps=10,
        max_width=64,
        layers=[
            Motion(layer="typography", start=0, fade=0, from_y=0),
            Motion(layer="title", start=0, fade=0, from_y=0),
            Motion(layer="subjects", start=0, fade=0, from_y=0),
        ],
        **kwargs,
    )


def test_stack_order_is_independent_of_motion_list(tmp_path):
    layers(tmp_path)
    prepared, scale, *_ = _load_layers(tmp_path, 64)
    image = _compose_frame(prepared, config(), 0, scale)
    assert image.getpixel((10, 10)) == (213, 59, 64)
    assert image.getpixel((30, 25)) == (36, 107, 55)
    assert image.getpixel((35, 27)) == (255, 255, 255)


def test_last_frame_boundary_is_fully_opaque_and_at_rest(tmp_path):
    layers(tmp_path)
    prepared, scale, *_ = _load_layers(tmp_path, 64)
    motions = [
        Motion(layer=name, start=0.5, fade=0.4, from_x=30, from_y=-20)
        for name in ("subjects", "title", "typography")
    ]
    conf = Video(duration=1, fps=10, max_width=64, layers=motions)
    assert (
        _compose_frame(prepared, conf, 0.9, scale).tobytes()
        == _expected_final(prepared).tobytes()
    )
    motions[0] = Motion(layer="subjects", start=0.5, fade=0.401)
    with pytest.raises(ValidationError):
        Video(duration=1, fps=10, layers=motions)


def test_missing_layer_fails_before_output_creation(tmp_path):
    target = layers(tmp_path)
    (target / "title.png").unlink()
    with pytest.raises(FileNotFoundError, match="title.png"):
        _load_layers(tmp_path, 64)
    assert not (tmp_path / "video").exists()


def test_padding_preserves_scale_instead_of_stretching(tmp_path):
    layers(tmp_path, (65, 97))
    prepared, scale, source_size, resized_size, _, _ = _load_layers(tmp_path, 720)
    assert source_size == (65, 97)
    assert scale == 1
    assert resized_size == (65, 97)
    assert prepared["background"].size == (66, 98)
    assert prepared["background"].getchannel("A").getextrema() == (255, 255)
    assert prepared["subjects"].getpixel((65, 97))[3] == 0


def test_transparent_background_is_rejected(tmp_path):
    target = layers(tmp_path)
    Image.new("RGBA", (64, 64)).save(target / "background.png")
    with pytest.raises(ValueError, match="fully opaque"):
        _load_layers(tmp_path, 64)


@pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"),
    reason="FFmpeg tools absent",
)
def test_real_ffmpeg_output_is_decoded_and_previous_run_preserved(tmp_path):
    layers(tmp_path)
    first = render_video(tmp_path, config())
    second = render_video(tmp_path, config())
    assert first["status"] == "passed"
    assert first["audio"] is False
    assert first["frames"] == 10
    assert first["size"] == [64, 64]
    assert first["verification"]["decoded_frames"] == 10
    assert Path(first["final_frame"]).is_file()
    assert Path(first["expected_final"]).is_file()
    assert Path(first["report"]).is_file()
    assert first["video"] != second["video"]
    assert Path(first["video"]).is_file()


def test_object_timeline_requires_exact_coverage_and_renders_transforms(tmp_path):
    import json
    from conversation_skills_mcp.models import Video

    layers(tmp_path, (100, 100))
    out = tmp_path / "output/objects"
    out.mkdir()
    Image.new("RGBA", (100, 100), (255, 0, 0, 128)).save(out / "one.png")
    (tmp_path / "job.json").write_text(
        json.dumps(
            dict(
                spec=dict(assets=[dict(id="one", group="title")], texts=[]),
                outputs={"objects/one.png": {}, "layers/background.png": {}},
            )
        )
    )
    config = Video(
        duration=2,
        fps=12,
        layers=[dict(layer="glyph:one", from_scale=0.5, from_rotation=20)],
    )
    prepared, scale, *_ = _load_layers(tmp_path, 720, config)
    assert list(prepared) == ["background", "glyph:one"]
    bad = Video(duration=2, fps=12, layers=[dict(layer="glyph:missing")])
    with pytest.raises(ValueError, match="every asset"):
        _load_layers(tmp_path, 720, bad)
