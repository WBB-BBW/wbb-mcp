import json

import pytest
from PIL import Image

from conversation_skills_mcp.photoshop import _build_jsx, _validated_spec, _apple_quote


def spec(path):
    return {
        "width": 120,
        "height": 160,
        "background": "#abcdef",
        "paper_noise": False,
        "assets": [
            {
                "id": "one",
                "name": "fruit",
                "path": str(path),
                "x": 0,
                "y": 0,
                "width": 50,
                "group": "subjects",
                "inner_glow": {},
            }
        ],
        "texts": [],
    }


def test_external_values_are_data_not_javascript(tmp_path):
    malicious = '中文"; app.activeDocument.close(); //\n\\test'
    s = spec(tmp_path / "a.png")
    s["assets"][0]["name"] = malicious
    code = _build_jsx(s, tmp_path)
    code.encode("ascii")
    line = next(line for line in code.splitlines() if line.startswith("var cfg="))
    assert json.loads(line[len("var cfg=") : -1])["assets"][0]["name"] == malicious
    assert '"; app.activeDocument.close(); //\n' not in code
    assert _apple_quote('a"b\\c\n') == '"a\\"b\\\\c\\n"'


@pytest.mark.parametrize("extension,mode", [("png", "RGBA"), ("jpg", "RGB")])
def test_genuine_images_and_crop_contract(tmp_path, extension, mode):
    p = tmp_path / ("asset." + extension)
    Image.new(mode, (24, 30)).save(p)
    s = spec(p)
    out = _validated_spec(s)
    assert {
        k: out["assets"][0]["inner_glow"][k] for k in ("size", "noise", "opacity")
    } == {"size": 57, "noise": 50, "opacity": 100}
    s["assets"][0]["crop"] = [0, 0, 25, 30]
    with pytest.raises(ValueError, match="outside"):
        _validated_spec(s)


def test_invalid_image_and_nonfinite_rejected(tmp_path):
    p = tmp_path / "fake.png"
    p.write_bytes(b"not an image")
    with pytest.raises((ValueError, OSError)):
        _validated_spec(spec(p))
    s = spec(p)
    s["width"] = float("inf")
    with pytest.raises(ValueError):
        _validated_spec(s)


def test_native_timeout_blocks_another_attempt(tmp_path, monkeypatch):
    import subprocess
    import conversation_skills_mcp.photoshop as adapter

    p = tmp_path / "input.png"
    Image.new("RGBA", (24, 30), "green").save(p)
    monkeypatch.setattr(adapter, "_LOCK_DIR", tmp_path / "global-state")
    monkeypatch.setattr(adapter, "probe", lambda: {"status": "available"})
    calls = []

    def timed_out(path, timeout):
        calls.append(path)
        raise subprocess.TimeoutExpired("osascript", timeout)

    monkeypatch.setattr(adapter, "_run_script_file", timed_out)
    first = adapter.render_poster(spec(p), tmp_path / "first")
    assert first["status"] == "uncertain"
    assert (tmp_path / "global-state/photoshop-uncertain.json").exists()
    second = adapter.render_poster(spec(p), tmp_path / "second")
    assert second["status"] == "uncertain"
    assert len(calls) == 1 and not (tmp_path / "second").exists()
