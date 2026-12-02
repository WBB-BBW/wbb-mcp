import asyncio
import hashlib
import json
from pathlib import Path
import pytest
from conversation_skills_mcp.models import StyledLettering
from conversation_skills_mcp.server import catalog, mcp


def test_public_resources_have_no_private_reference_artwork():
    assert json.loads(catalog())["default_lettering_visual_references"] == []
    resources = asyncio.run(mcp.list_resources())
    assert not any(str(r.uri).endswith((".jpg", ".png")) for r in resources)
    data = (
        Path(__file__).resolve().parents[1] / "src/conversation_skills_mcp/skill_data"
    )
    snapshot = json.loads((data / "snapshot.json").read_text())
    for skill, files in snapshot.items():
        for name, digest in files.items():
            assert (
                hashlib.sha256((data / skill / name).read_bytes()).hexdigest() == digest
            )


def test_lettering_requires_explicit_public_reference_inputs():
    with pytest.raises(ValueError, match="reference"):
        StyledLettering(
            text="X",
            width=100,
            height=100,
            glyphs=[
                dict(
                    id="x",
                    character="X",
                    asset_id="a" * 24 + ".png",
                    x=0,
                    y=0,
                    width=30,
                )
            ],
        )
