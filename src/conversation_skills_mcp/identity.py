"""Process identity and content fingerprints captured before requests arrive."""

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import uuid

ROOT = Path(__file__).parent
INSTANCE_ID = uuid.uuid4().hex
STARTED_AT = datetime.now(timezone.utc).isoformat()


def digest(value):
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=True
        ).encode()
    ).hexdigest()


def content_manifest(root=ROOT):
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
        and (p.suffix == ".py" or "skill_data" in p.parts)
        and "__pycache__" not in p.parts
    }


START_MANIFEST = content_manifest()
BUILD_ID = digest(START_MANIFEST)


def describe(tools):
    contract = sorted(
        [
            {
                "name": t.name,
                "input": t.inputSchema,
                "output": t.outputSchema,
                "annotations": t.annotations.model_dump(mode="json")
                if t.annotations
                else None,
            }
            for t in tools
        ],
        key=lambda x: x["name"],
    )
    workspace = (
        Path(
            os.environ.get(
                "CREATIVE_WORKSPACE", str(Path.home() / ".local/share/wbb-mcp")
            )
        )
        .expanduser()
        .resolve()
    )
    return dict(
        build_id=BUILD_ID,
        instance_id=INSTANCE_ID,
        started_at=STARTED_AT,
        pid=os.getpid(),
        package_root=str(ROOT.resolve()),
        source_unchanged=content_manifest() == START_MANIFEST,
        tools=[t["name"] for t in contract],
        tool_count=len(contract),
        tool_names_sha256=digest([t["name"] for t in contract]),
        tool_schema_sha256=digest(contract),
        workspace=str(workspace),
        context_root=str(Path(os.environ["WBB_CONTEXT_ROOT"]).expanduser().resolve())
        if os.environ.get("WBB_CONTEXT_ROOT")
        else None,
        delivery_root=str(
            Path(os.environ["CREATIVE_DELIVERY_ROOT"]).expanduser().resolve()
        )
        if os.environ.get("CREATIVE_DELIVERY_ROOT")
        else None,
        scope="This process only; fresh test connections do not identify the current chat connection",
    )
