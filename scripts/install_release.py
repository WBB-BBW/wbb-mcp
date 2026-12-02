"""Install a wheel in a new isolated runtime; never overwrite a previous release."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import hashlib


def install(wheel, requirements, root):
    wheel, requirements, root = (
        wheel.resolve(strict=True),
        requirements.resolve(strict=True),
        root.absolute(),
    )
    if root.exists():
        raise ValueError("Release directory exists; use a new directory")
    root.mkdir(parents=True)
    shutil.copy2(wheel, root / wheel.name)
    shutil.copy2(requirements, root / "requirements.txt")
    # Failure leaves the incomplete directory for diagnosis, never as a registered runtime.
    subprocess.run(["uv", "venv", "--python", "3.12", str(root / "env")], check=True)
    python = root / "env/bin/python"
    subprocess.run(
        ["uv", "pip", "sync", "--python", str(python), str(root / "requirements.txt")],
        check=True,
    )
    subprocess.run(
        [
            "uv",
            "pip",
            "install",
            "--no-deps",
            "--python",
            str(python),
            str(root / wheel.name),
        ],
        check=True,
    )
    launcher = root / "run_mcp.sh"
    import shlex

    launcher.write_text(
        "#!/bin/sh\nset -eu\nexec "
        + shlex.quote(str(python))
        + " -I -B -m conversation_skills_mcp.server\n"
    )
    launcher.chmod(0o755)
    manifest = {
        n: hashlib.sha256((root / n).read_bytes()).hexdigest()
        for n in (wheel.name, "requirements.txt", "run_mcp.sh")
    }
    (root / "install-manifest.json").write_text(json.dumps(manifest, indent=2))
    return launcher


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("wheel", type=Path)
    p.add_argument("requirements", type=Path)
    p.add_argument("root", type=Path)
    a = p.parse_args()
    print(install(a.wheel, a.requirements, a.root))
