"""Distribution config preservation, rollback and payload integrity boundaries."""

import importlib.util
import json
from pathlib import Path

import pytest


spec = importlib.util.spec_from_file_location(
    "wbb_workbuddy_setup", Path(__file__).resolve().parents[1] / "integrations/workbuddy/setup.py"
)
adapter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adapter)


def server(tmp_path):
    launcher = tmp_path / "中文 空格 运行" / "run_mcp.sh"
    launcher.parent.mkdir()
    launcher.write_text("#!/bin/sh\nexit 0\n")
    launcher.chmod(0o755)
    return adapter.make_server(launcher, tmp_path / "任务 库", tmp_path / "交付", tmp_path / "反馈")


def test_merge_idempotence_and_wbb_only_rollback(tmp_path):
    config = tmp_path / "mcp.json"
    original = {"otherSetting": ["keep"], "mcpServers": {
        "WBB": {"command": "old", "env": {"CUSTOM_OPTION": "preserve", "CREATIVE_WORKSPACE": "old"}},
        "other": {"url": "https://example.test/mcp", "env": {"TOKEN": "private"}},
    }}
    config.write_text(json.dumps(original))
    old_bytes = config.read_bytes()
    wanted = server(tmp_path)
    result = adapter.configure(config, wanted, tmp_path / "backup")
    changed = json.loads(config.read_text())
    assert changed["otherSetting"] == original["otherSetting"]
    assert changed["mcpServers"]["other"] == original["mcpServers"]["other"]
    assert changed["mcpServers"]["WBB"]["env"]["CUSTOM_OPTION"] == "preserve"
    assert changed["mcpServers"]["WBB"]["env"]["CREATIVE_WORKSPACE"] == str(tmp_path / "任务 库")
    assert Path(result["backup"]).read_bytes() == old_bytes
    assert Path(result["backup"]).stat().st_mode & 0o777 == 0o600
    assert adapter.configure(config, wanted, tmp_path / "backup")["status"] == "already_configured"
    changed["mcpServers"]["new-server"] = {"command": "later"}
    config.write_text(json.dumps(changed))
    adapter.restore(Path(result["receipt"]))
    restored = json.loads(config.read_text())
    assert restored["mcpServers"]["WBB"] == original["mcpServers"]["WBB"]
    assert restored["mcpServers"]["new-server"] == {"command": "later"}


def test_restore_rejects_subsequent_wbb_edits(tmp_path):
    config = tmp_path / "mcp.json"
    result = adapter.configure(config, server(tmp_path), tmp_path / "backup")
    changed = json.loads(config.read_text())
    changed["mcpServers"]["WBB"]["command"] = "newer-runtime"
    config.write_text(json.dumps(changed))
    before = config.read_bytes()
    with pytest.raises(ValueError, match="changed"):
        adapter.restore(Path(result["receipt"]))
    assert config.read_bytes() == before


def test_malformed_config_and_symlink_are_not_replaced(tmp_path):
    config = tmp_path / "mcp.json"
    config.write_text('{"broken":')
    desired = server(tmp_path)
    before = config.read_bytes()
    with pytest.raises(ValueError):
        adapter.configure(config, desired, tmp_path / "backup")
    assert config.read_bytes() == before
    alias = tmp_path / "alias.json"
    alias.symlink_to(config)
    with pytest.raises(ValueError, match="regular file"):
        adapter.configure(alias, desired, tmp_path / "backup")
    assert alias.is_symlink() and config.read_bytes() == before


def test_bundle_tampering_and_path_traversal_rejected_before_install(tmp_path):
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    payload = bundle / "wheel.whl"
    payload.write_bytes(b"original")
    manifest = {"edition": adapter.EDITION, "files": {"wheel.whl": adapter.sha(payload)}}
    path = bundle / "bundle-manifest.json"
    path.write_text(json.dumps(manifest))
    assert adapter.verify_bundle(bundle) == manifest
    payload.write_bytes(b"changed")
    with pytest.raises(ValueError, match="integrity"):
        adapter.install(bundle, tmp_path / "runtime")
    assert not (tmp_path / "runtime").exists()
    manifest["files"] = {"../escape": "0" * 64}
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="Unsafe"):
        adapter.verify_bundle(bundle)


def test_archive_preserves_dotted_version_and_payload(tmp_path):
    import zipfile

    spec = importlib.util.spec_from_file_location(
        "wbb_package", Path(__file__).resolve().parents[1] / "scripts/package_workbuddy.py"
    )
    package = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(package)
    root = tmp_path / "WBB_MCP_0.12.6_WorkBuddy_macOS"
    root.mkdir()
    (root / "使用说明.md").write_text("中文 payload")
    result = package.archive(root)
    archive = Path(result["zip"])
    assert archive.name == root.name + ".zip"
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        assert z.read(root.name + "/使用说明.md").decode() == "中文 payload"
