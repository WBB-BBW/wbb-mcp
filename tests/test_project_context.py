import json
from pathlib import Path

import pytest

from conversation_skills_mcp.delivery import archive_path, export_outputs
from conversation_skills_mcp.project_context import read_local_context
from conversation_skills_mcp.runtime import sha


def binding():
    return dict(
        project_root="/example/project",
        development_root="/example/project/engine",
        output_root="/example/delivery",
        updated_at="2026-11-05",
        source_thread=dict(
            thread_id="00000000-0000-0000-0000-000000000000",
            title="example",
            project_id="example",
            host_id="local",
        ),
        confirmed_preferences=["user feedback is separate from technical verification"],
        read_before_upgrading=[],
    )


def test_optional_binding_can_be_loaded_from_configured_context_without_chat_access(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("WBB_CONTEXT_ROOT", str(tmp_path))
    assert read_local_context("binding")["status"] == "not_configured"
    path = tmp_path / "project-context.json"
    path.write_text(json.dumps(binding()))
    assert read_local_context("binding")["data"]["source_thread"]["title"] == "example"
    assert "background" in read_local_context("binding")["scope"]
    # Explicit test roots override a configured local workspace.
    assert (
        read_local_context("binding", tmp_path / "other")["status"] == "not_configured"
    )


def test_invalid_context_is_not_silently_claimed_as_bound(tmp_path):
    path = tmp_path / "project-context.json"
    path.write_text('{"mcp_name":"pretend","project_root":"/example"}')
    with pytest.raises(ValueError):
        read_local_context("binding", tmp_path)
    path.unlink()
    target = tmp_path / "elsewhere.json"
    target.write_text(json.dumps(binding()))
    path.symlink_to(target)
    with pytest.raises(ValueError, match="regular file"):
        read_local_context("binding", tmp_path)


def test_new_deliveries_export_to_new_root_without_moving_job_or_overwriting(
    tmp_path, monkeypatch
):
    job = tmp_path / "old-workspace/jobs" / ("a" * 32)
    out = job / "output"
    out.mkdir(parents=True)
    source = out / "poster.psd"
    source.write_bytes(b"fixture-source")
    outputs = {"poster.psd": {"sha256": sha(source)}}
    monkeypatch.setenv("CREATIVE_DELIVERY_ROOT", str(tmp_path / "WBB"))
    archive = archive_path(job, "delivery-")
    copies = export_outputs(job, outputs, archive)
    assert archive.is_relative_to(tmp_path / "WBB")
    assert Path(copies["poster.psd"]).read_bytes() == source.read_bytes()
    assert archive_path(job, "delivery-") != archive
    assert source.exists()
    source.write_bytes(b"changed")
    with pytest.raises(ValueError, match="changed"):
        export_outputs(job, outputs, archive)
