import pytest
from pydantic import ValidationError
from conversation_skills_mcp.models import (
    NativeFinish,
    Material,
    Asset,
    LetteringRevision,
)


def test_native_recipe_does_not_accept_paths_or_legacy_conflicts():
    with pytest.raises(ValidationError):
        NativeFinish(grain_path="/private/input.png")
    with pytest.raises(ValidationError):
        NativeFinish(seed=-1)
    with pytest.raises(ValidationError):
        Asset(
            id="a",
            name="a",
            asset_id="a" * 24 + ".png",
            x=0,
            y=0,
            width=100,
            material=Material(native_finish=NativeFinish()),
            inner_glow={},
        )
    change = LetteringRevision(
        changes=[dict(id="g0", native_finish=dict(highlight=dict(size=12)))]
    )
    assert change.changes[0].native_finish.highlight.size == 12
