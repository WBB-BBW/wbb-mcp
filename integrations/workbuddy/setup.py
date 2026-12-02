"""macOS distribution installer and lossless WorkBuddy MCP configuration adapter.

Uses only the standard library so the system Python can bootstrap uv's Python 3.12.
Never changes Codex, launches Adobe, or installs into a development checkout.
"""

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import uuid


BUNDLE = Path(__file__).resolve().parent
EDITION = "0.12.6-workbuddy.1"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path, value, mode=0o600):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".wbb-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def verify_bundle(root):
    manifest = json.loads((root / "bundle-manifest.json").read_text())
    for name, expected in manifest["files"].items():
        relative = Path(name)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError("Unsafe bundle path: " + name)
        path = root / relative
        if any(p.is_symlink() for p in [path, *path.parents] if p != root.parent):
            raise ValueError("Bundle payload must not contain symlinks")
        if not path.is_file() or sha(path) != expected:
            raise ValueError("Bundle integrity check failed: " + name)
    if manifest["edition"] != EDITION:
        raise ValueError("Unsupported bundle edition")
    return manifest


def uv_command():
    choices = [
        shutil.which("uv"),
        str(Path.home() / ".local/bin/uv"),
        "/opt/homebrew/bin/uv",
        "/usr/local/bin/uv",
    ]
    return next((p for p in choices if p and os.access(p, os.X_OK)), None)


def launcher_text():
    # No activation, shell profile, network access, or progress output at MCP startup.
    return '''#!/bin/sh
set -eu
RUNTIME_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:${PATH:-}"
export PYTHONUNBUFFERED=1
: "${CREATIVE_WORKSPACE:=$HOME/Library/Application Support/WBB/workspace}"
: "${CREATIVE_DELIVERY_ROOT:=$HOME/Desktop/WBB/交付}"
: "${WBB_CONTEXT_ROOT:=$HOME/Library/Application Support/WBB/context}"
export CREATIVE_WORKSPACE CREATIVE_DELIVERY_ROOT WBB_CONTEXT_ROOT
if [ ! -x "$RUNTIME_DIR/env/bin/python" ]; then
    echo "WBB runtime is missing. Run install.command first." >&2
    exit 1
fi
exec "$RUNTIME_DIR/env/bin/python" -I -B -m conversation_skills_mcp.server
'''


def install(bundle, root):
    manifest = verify_bundle(bundle)
    root = root.expanduser().absolute()
    if root.exists():
        raise ValueError("Runtime already exists; choose a new --root: " + str(root))
    uv = uv_command()
    if not uv and sys.version_info < (3, 11):
        raise ValueError("Install uv or Python >=3.11, then retry install.command")
    root.mkdir(parents=True)
    for name in [manifest["wheel"], "requirements.txt", "verify_connection.py"]:
        shutil.copy2(bundle / name, root / Path(name).name)
    python = root / "env/bin/python"
    if uv:
        subprocess.run([uv, "--no-config", "venv", "--python", "3.12", str(root / "env")], check=True)
        subprocess.run([uv, "--no-config", "pip", "sync", "--require-hashes", "--python", str(python), str(root / "requirements.txt")], check=True)
        pip = [uv, "--no-config", "pip", "install", "--python", str(python)]
    else:
        subprocess.run([sys.executable, "-m", "venv", str(root / "env")], check=True)
        pip = [str(python), "-m", "pip", "install"]
        subprocess.run([*pip, "--require-hashes", "-r", str(root / "requirements.txt")], check=True)
    subprocess.run([*pip, "--no-deps", str(root / Path(manifest["wheel"]).name)], check=True)
    launcher = root / "run_mcp.sh"
    launcher.write_text(launcher_text(), encoding="utf-8")
    launcher.chmod(0o755)
    write_json(root / "expected-runtime.json", manifest["expected_runtime"])
    write_json(root / "install-manifest.json", {
        "edition": EDITION,
        "expected_runtime": manifest["expected_runtime"],
        "files": {p.name: sha(p) for p in root.iterdir() if p.is_file()},
    })
    return launcher


def make_server(launcher, workspace, delivery, context):
    launcher = launcher.expanduser().resolve(strict=True)
    if not os.access(launcher, os.X_OK):
        raise ValueError("Launcher is not executable")
    env = {
        "CREATIVE_WORKSPACE": str(workspace.expanduser().absolute()),
        "CREATIVE_DELIVERY_ROOT": str(delivery.expanduser().absolute()),
        "WBB_CONTEXT_ROOT": str(context.expanduser().absolute()),
    }
    return dict(type="stdio", command=str(launcher), args=[], cwd=str(launcher.parent), timeout=30000, env=env)


def configure(config, server, backup_root):
    config = config.expanduser().absolute()
    if config.is_symlink():
        raise ValueError("MCP config must be a regular file")
    config.parent.mkdir(parents=True, exist_ok=True)
    with config.with_suffix(config.suffix + ".wbb.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        old = config.read_bytes() if config.exists() else None
        data = json.loads(old) if old is not None else {"mcpServers": {}}
        servers = data.setdefault("mcpServers", {})
        if not isinstance(servers, dict):
            raise ValueError("mcpServers must be an object")
        before = servers.get("WBB")
        desired = {**(before or {}), **server}
        desired["env"] = {**(before or {}).get("env", {}), **server["env"]}
        if before == desired:
            return {"status": "already_configured", "config": str(config)}
        backup_root = backup_root.expanduser().absolute()
        backup_root.mkdir(parents=True, exist_ok=True)
        receipt = backup_root / ("workbuddy-" + uuid.uuid4().hex + ".json")
        # Store the original file only locally, never inside the distribution.
        backup = receipt.with_suffix(".mcp-backup.json")
        if old is not None:
            backup.write_bytes(old)
            backup.chmod(0o600)
        write_json(receipt, {
            "config": str(config), "backup": str(backup) if old is not None else None,
            "previous_wbb": before, "configured_wbb": desired,
        })
        if (config.read_bytes() if config.exists() else None) != old:
            raise ValueError("MCP config changed during update; read and retry")
        servers["WBB"] = desired
        write_json(config, data)
        return {"status": "configured", "config": str(config), "receipt": str(receipt), "backup": str(backup) if old is not None else None}


def restore(receipt):
    saved = json.loads(receipt.read_text())
    config = Path(saved["config"])
    if config.is_symlink():
        raise ValueError("MCP config must be a regular file")
    with config.with_suffix(config.suffix + ".wbb.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        old = config.read_bytes()
        data = json.loads(old)
        servers = data["mcpServers"]
        if servers.get("WBB") != saved["configured_wbb"]:
            raise ValueError("WBB configuration changed since installation; do not overwrite")
        if saved["previous_wbb"] is None:
            servers.pop("WBB", None)
        else:
            servers["WBB"] = saved["previous_wbb"]
        if config.read_bytes() != old:
            raise ValueError("MCP config changed during restore")
        write_json(config, data)
    return {"status": "restored_wbb_only", "config": str(config)}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    commands = p.add_subparsers(dest="action", required=True)
    i = commands.add_parser("install")
    i.add_argument("--root", type=Path, default=Path.home() / "Library/Application Support/WBB/runtimes" / EDITION)
    c = commands.add_parser("configure")
    c.add_argument("--launcher", type=Path, required=True)
    c.add_argument("--config", type=Path, default=Path.home() / ".workbuddy/mcp.json")
    c.add_argument("--workspace", type=Path, default=Path.home() / "Library/Application Support/WBB/workspace")
    c.add_argument("--delivery", type=Path, default=Path.home() / "Desktop/WBB/交付")
    c.add_argument("--context", type=Path, default=Path.home() / "Library/Application Support/WBB/context")
    c.add_argument("--backup-root", type=Path, default=Path.home() / "Desktop/WBB/开发备份/WorkBuddy")
    r = commands.add_parser("restore")
    r.add_argument("receipt", type=Path)
    a = p.parse_args()
    if platform.system() != "Darwin":
        p.error("This edition targets macOS native Adobe workflows")
    try:
        if a.action == "install":
            launcher = install(BUNDLE, a.root)
            server = make_server(launcher, Path.home() / "Library/Application Support/WBB/workspace", Path.home() / "Desktop/WBB/交付", Path.home() / "Library/Application Support/WBB/context")
            output = launcher.parent / "workbuddy-mcp.json"
            write_json(output, {"mcpServers": {"WBB": server}})
            print(json.dumps({"status": "installed_not_registered", "launcher": str(launcher), "config_example": str(output)}, ensure_ascii=False, indent=2))
        elif a.action == "configure":
            print(json.dumps(configure(a.config, make_server(a.launcher, a.workspace, a.delivery, a.context), a.backup_root), ensure_ascii=False, indent=2))
        else:
            print(json.dumps(restore(a.receipt), ensure_ascii=False, indent=2))
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        print("WBB setup: " + str(error), file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
