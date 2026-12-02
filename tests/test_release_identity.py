import asyncio
import json
import pytest
from conversation_skills_mcp import identity
from conversation_skills_mcp.server import mcp, get_runtime_identity
from conversation_skills_mcp.diagnostics import inspect_illustrator
from conversation_skills_mcp.runtime import Store, sha
from conversation_skills_mcp.project_context import write_feedback, UsageFeedback


def test_runtime_contract_matches_discovered_tools_and_process():
    async def check():
        a = (await get_runtime_identity()).data
        b = (await get_runtime_identity()).data
        tools = await mcp.list_tools()
        assert a["tool_count"] == len(tools) == 32
        assert a["tools"] == sorted(t.name for t in tools)
        assert a["instance_id"] == b["instance_id"]
        assert a["source_unchanged"]
        assert a["build_id"] == identity.BUILD_ID
        assert a["tool_schema_sha256"] == b["tool_schema_sha256"]

    asyncio.run(check())


def test_manifest_tracks_lazy_modules_and_resources(tmp_path):
    (tmp_path / "lazy.py").write_text("x=1")
    old = identity.content_manifest(tmp_path)
    (tmp_path / "lazy.py").write_text("x=2")
    assert old != identity.content_manifest(tmp_path)


def test_diagnostic_does_not_follow_foreign_marker_or_clear_it(tmp_path):
    store = Store(tmp_path / "work")
    state = tmp_path / "state"
    state.mkdir()
    marker = state / "illustrator-uncertain.json"
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    (foreign / "native-report.json").write_text('{"secret":true}')
    marker.write_text(json.dumps({"output": str(foreign)}))
    before = marker.read_bytes()
    d = inspect_illustrator(store, state)
    assert d["ownership"] == "unverified_output_path"
    assert "native_report" not in d and marker.read_bytes() == before
    out = store.root / "jobs" / ("a" * 32) / "output"
    out.mkdir(parents=True)
    (out / "native-report.json").write_text('{"status":"success","reopened":true}')
    marker.write_text(json.dumps({"output": str(out)}))
    before = marker.read_bytes()
    d = inspect_illustrator(store, state)
    assert d["native_report"]["data"]["status"] == "success"
    assert d["native_execution"] == "unknown" and not d["safe_to_retry"]
    assert marker.read_bytes() == before


def test_feedback_rejects_extra_and_stale_writes(tmp_path):
    path = tmp_path / "usage-feedback.json"
    d = {
        "schema_version": 1,
        "source_thread_id": "00000000-0000-0000-0000-000000000000",
        "updated_at": "now",
        "entries": [],
    }
    path.write_text(json.dumps(d))
    before = path.read_bytes()
    old = sha(path)
    with pytest.raises(ValueError):
        write_feedback(path, {**d, "arbitrary_field": True}, old)
    assert path.read_bytes() == before
    write_feedback(path, {**d, "updated_at": "next"}, old)
    with pytest.raises(ValueError, match="changed"):
        write_feedback(path, d, old)
    UsageFeedback.model_validate_json(path.read_text())


def test_lossless_legacy_feedback_migration(tmp_path):
    from conversation_skills_mcp.project_context import migrate_legacy_feedback

    path = tmp_path / "ledger.json"
    value = {
        "schema_version": 1,
        "source_thread_id": "00000000-0000-0000-0000-000000000000",
        "updated_at": "now",
        "entries": [
            dict(
                id="TEST",
                classification="technical_evidence",
                summary="Historical",
                source="test",
                expected_behavior="preserve",
                development_action="migrate",
                observed_connected_version="0.6.0",
                verification={"nested": "original"},
            )
        ],
    }
    path.write_text(json.dumps(value))
    original = path.read_bytes()
    result = migrate_legacy_feedback(path, tmp_path / "evidence")
    assert result["status"] == "migrated"
    from pathlib import Path

    assert Path(result["original_path"]).read_bytes() == original
    UsageFeedback.model_validate_json(path.read_text())
    assert (
        migrate_legacy_feedback(path, tmp_path / "evidence")["status"]
        == "already_valid"
    )
    value["entries"][0]["unexpected"] = "must reject"
    path.write_text(json.dumps(value))
    before = path.read_bytes()
    with pytest.raises(ValueError, match="Unknown"):
        migrate_legacy_feedback(path, tmp_path / "evidence")
    assert path.read_bytes() == before
