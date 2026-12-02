import pytest
from PIL import Image
from pydantic import ValidationError
from conversation_skills_mcp.models import Poster
from conversation_skills_mcp.poster_checks import verify


def spec():
    return dict(
        title="checks",
        width=64,
        height=64,
        paper_noise=False,
        checks=dict(object_ids=["a"]),
        assets=[
            dict(
                id="a",
                name="A",
                asset_id="a" * 24 + ".png",
                x=10,
                y=10,
                width=20,
                inner_glow=dict(size=5, opacity=60),
            )
        ],
        texts=[],
    )


def fixture(tmp_path):
    folder = tmp_path / "poster-checks"
    folder.mkdir()
    for name in (
        "full",
        "background-before",
        "background-after",
        "a-hidden",
        "a-moved",
        "a-restored",
        "a-move-restored",
        "a-no-effects",
    ):
        Image.new(
            "RGBA",
            (64, 64),
            "white"
            if name in ("full", "a-restored", "a-move-restored")
            else ("black" if name.startswith("a-") else "red"),
        ).save(folder / (name + ".png"))
    return folder


def test_pixel_gate_rejects_invisible_effects_and_incomplete_background(tmp_path):
    folder = fixture(tmp_path)
    s = Poster.model_validate(spec()).model_dump(mode="json")
    assert verify(tmp_path, s)["status"] == "passed"
    Image.new("RGBA", (64, 64), "white").save(folder / "a-no-effects.png")
    with pytest.raises(ValueError, match="no visible"):
        verify(tmp_path, s)
    Image.new("RGBA", (64, 64), "black").save(folder / "a-no-effects.png")
    Image.new("RGBA", (64, 64), (0, 0, 0, 0)).save(folder / "background-before.png")
    with pytest.raises(ValueError, match="Background"):
        verify(tmp_path, s)


def test_pixel_gate_rejects_lossy_restoration_and_canvas_changes(tmp_path):
    folder = fixture(tmp_path)
    s = Poster.model_validate(spec()).model_dump(mode="json")
    Image.new("RGBA", (64, 64), "black").save(folder / "a-restored.png")
    with pytest.raises(ValueError, match="restoration"):
        verify(tmp_path, s)
    Image.new("RGBA", (12, 12), "white").save(folder / "a-restored.png")
    with pytest.raises(ValueError, match="dimensions"):
        verify(tmp_path, s)


def test_check_contract_rejects_unknown_duplicates_and_materials():
    for ids in (["missing"], ["a", "a"]):
        s = spec()
        s["checks"]["object_ids"] = ids
        with pytest.raises(ValidationError):
            Poster.model_validate(s)
    s = spec()
    s["assets"][0].pop("inner_glow")
    s["assets"][0]["material"] = {}
    with pytest.raises(ValidationError, match="material stacks"):
        Poster.model_validate(s)


def test_existing_poster_can_enable_checks_as_a_new_child(tmp_path):
    import json
    from test_styled_lettering import fixture as letter_fixture, complete_fixture
    from conversation_skills_mcp.models import PosterRevision
    from conversation_skills_mcp.revisions import revise_poster

    store, lettering = letter_fixture(tmp_path)
    parent = store.prepare(
        Poster(
            title="old poster",
            width=200,
            height=120,
            assets=[
                dict(
                    id="subject",
                    name="Subject",
                    asset_id=lettering.glyphs[0].asset_id,
                    x=10,
                    y=10,
                    width=40,
                )
            ],
        )
    )
    complete_fixture(store, parent)
    p = store.job(parent["job_id"])
    before = (p / "job.json").read_bytes()
    child = revise_poster(
        store, parent["job_id"], PosterRevision(checks=dict(object_ids=["subject"]))
    )
    d = json.loads((store.job(child["job_id"]) / "job.json").read_text())
    assert (
        d["spec"]["checks"]["object_ids"] == ["subject"] and d["status"] == "prepared"
    )
    assert before == (p / "job.json").read_bytes()
