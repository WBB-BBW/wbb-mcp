from PIL import Image, ImageDraw
from conversation_skills_mcp.asset_quality import inspect
from conversation_skills_mcp.runtime import sha


def test_alpha_body_and_weak_spray_are_reported_without_editing(tmp_path):
    p = tmp_path / "glyph.png"
    image = Image.new("RGBA", (100, 100))
    d = ImageDraw.Draw(image)
    d.rectangle((30, 20, 69, 79), fill=(0, 0, 255, 255))
    d.point((2, 50), fill=(0, 0, 255, 1))
    image.save(p)
    before = sha(p)
    q = inspect(p)
    assert q["nonzero_alpha_bounds"] == [2, 20, 70, 80]
    assert q["substantial_alpha_bounds"] == [30, 20, 70, 80]
    assert q["warnings"][0]["code"] == "weak_alpha_expands_width"
    q = inspect(p, [40, 10, 90, 90])
    assert q["substantial_boundary_pixels"]["left"] == 60
    assert q["substantial_alpha_bounds"] == [40, 20, 70, 80]
    assert sha(p) == before
