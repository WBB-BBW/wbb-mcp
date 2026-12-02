import json

import pytest
from PIL import Image, ImageDraw
from pydantic import ValidationError

from test_styled_lettering import fixture, complete_fixture
from conversation_skills_mcp.models import LetteringRevision, Poster, PosterRevision
from conversation_skills_mcp.revisions import revise_poster


def test_replace_second_repeat_rotate_and_resize_keeps_parent_and_first(tmp_path):
    store, spec = fixture(tmp_path)
    parent = store.prepare_styled(spec)
    complete_fixture(store, parent)
    path = store.job(parent["job_id"]) / "job.json"
    before = path.read_bytes()
    replacement = tmp_path / "new.png"
    image = Image.new("RGBA", (80, 80))
    ImageDraw.Draw(image).ellipse((5, 5, 70, 70), fill="red")
    image.save(replacement)
    aid = store.import_asset(str(replacement))["asset_id"]
    child = store.revise(
        parent["job_id"],
        LetteringRevision(
            width=240,
            height=140,
            changes=[dict(id="p2", asset_id=aid, rotation=20, dx=5)],
        ),
    )
    data = json.loads((store.job(child["job_id"]) / "job.json").read_text())
    assert data["lettering"]["glyphs"][0] == spec.model_dump(mode="json")["glyphs"][0]
    assert data["lettering"]["glyphs"][1]["asset_id"] == aid
    assert data["spec"]["assets"][1]["rotation"] == 20
    assert data["spec"]["width"] == 240
    assert path.read_bytes() == before
    with pytest.raises(ValueError, match="clipped"):
        store.revise(parent["job_id"], LetteringRevision(width=64))


def test_poster_replace_and_text_edit_preserves_other_objects(tmp_path):
    store, lettering = fixture(tmp_path)
    aid = lettering.glyphs[0].asset_id
    spec = Poster(
        title="poster",
        width=200,
        height=120,
        paper_noise=False,
        assets=[
            dict(id="fruit", name="fruit", asset_id=aid, x=5, y=5, width=40),
            dict(id="title", name="title", asset_id=aid, x=80, y=5, width=40),
        ],
        texts=[dict(id="caption", text="Before", x=10, y=100, size=10)],
    )
    parent = store.prepare(spec)
    complete_fixture(store, parent)
    path = store.job(parent["job_id"]) / "job.json"
    before = path.read_bytes()
    revision = PosterRevision(
        asset_changes=[dict(id="fruit", dx=3, rotation=12)],
        text_changes=[dict(id="caption", text="After")],
    )
    child = revise_poster(store, parent["job_id"], revision)
    data = json.loads((store.job(child["job_id"]) / "job.json").read_text())
    assert data["spec"]["assets"][1] == spec.model_dump(mode="json")["assets"][1]
    assert data["spec"]["assets"][0]["x"] == 8
    assert data["spec"]["texts"][0]["text"] == "After"
    assert path.read_bytes() == before and data["parent_job_id"] == parent["job_id"]
    assert not data.get("review_evidence")
    with pytest.raises(ValueError, match="Unknown text"):
        revise_poster(
            store,
            parent["job_id"],
            PosterRevision(text_changes=[dict(id="missing", text="bad")]),
        )
    with pytest.raises(ValidationError):
        PosterRevision()
