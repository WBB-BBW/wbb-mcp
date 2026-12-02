"""Build an allowlisted WorkBuddy distribution from an immutable released runtime."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import zipfile


PROJECT = Path(__file__).resolve().parents[1]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(release, identity_report, output):
    identity = json.loads(identity_report.read_text())["identity"]
    if identity["version"] != "0.12.6" or not identity["source_unchanged"]:
        raise ValueError("Expected a verified immutable 0.12.6 release")
    expected = {k: identity[k] for k in ("version", "build_id", "tool_count", "tool_schema_sha256")}
    output.mkdir(parents=True, exist_ok=False)
    source = PROJECT / "integrations/workbuddy"
    for name in ("setup.py", "verify_connection.py", "install.command", "README.md", "WorkBuddy使用指引.md"):
        shutil.copy2(source / name, output / name)
    (output / "install.command").chmod(0o755)
    locked = json.loads((release / "install-manifest.json").read_text())
    wheel = "conversation_skills_mcp-0.12.6-py3-none-any.whl"
    for name in (wheel, "requirements.txt"):
        if sha(release / name) != locked[name]:
            raise ValueError("Release payload changed: " + name)
        shutil.copy2(release / name, output / name)
    (output / "expected-runtime.json").write_text(json.dumps(expected, indent=2) + "\n")
    manifest = {
        "edition": "0.12.6-workbuddy.1", "target": "macOS stdio",
        "expected_runtime": expected, "wheel": wheel,
        "files": {p.name: sha(p) for p in sorted(output.iterdir()) if p.is_file()},
    }
    (output / "bundle-manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    return manifest


def archive(root):
    output = root.parent / (root.name + ".zip")
    if output.exists():
        raise ValueError("Archive already exists")
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as z:
        for path in sorted(root.iterdir()):
            if not path.is_file() or path.is_symlink():
                raise ValueError("Unexpected bundle entry")
            z.write(path, root.name + "/" + path.name)
    with zipfile.ZipFile(output) as z:
        assert z.testzip() is None
    return {"zip": str(output), "sha256": sha(output), "bytes": output.stat().st_size}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--release", type=Path, required=True)
    p.add_argument("--identity-report", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    build(a.release, a.identity_report, a.output)
    print(json.dumps(archive(a.output), ensure_ascii=False, indent=2))
