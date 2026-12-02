"""Opt-in native Illustrator test through the actual stdio MCP server."""

import argparse
import asyncio
from datetime import timedelta
import json
import os
from pathlib import Path
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from conversation_skills_mcp.illustrator import live_probe


async def run(manifest, workspace):
    before = live_probe()
    data = json.loads(manifest.read_text())
    calls = []
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "conversation_skills_mcp.server"],
        env=dict(os.environ, CREATIVE_WORKSPACE=str(workspace)),
    )
    async with stdio_client(params) as streams:
        async with ClientSession(
            *streams, read_timeout_seconds=timedelta(seconds=300)
        ) as session:
            await session.initialize()

            async def call(name, args):
                result = await session.call_tool(name, args)
                if result.isError:
                    raise RuntimeError(str(result.content))
                calls.append(name)
                return result.structuredContent["data"]

            if data.get("reference_file"):
                asset = await call(
                    "import_asset", {"source_path": data["reference_file"]}
                )
                await call("inspect_vector_reference", {"asset_id": asset["asset_id"]})
                data["spec"]["reference_asset_id"] = asset["asset_id"]
            task = await call(
                "prepare_lettering"
                if data["kind"] == "lettering"
                else "prepare_vector",
                {"spec": data["spec"]},
            )
            rendered = await call("render_vector", {"job_id": task["job_id"]})
            checked = await call("verify_vector", {"job_id": task["job_id"]})
            review_packet = await call("get_review_packet", {"job_id": task["job_id"]})
    after = live_probe()
    if before.get("running") and before["documents"] != after.get("documents"):
        raise RuntimeError("Existing Illustrator document state changed")
    report = {
        "status": "native-verified-awaiting-visual-review",
        "kind": data["kind"],
        "calls": calls,
        "before": before,
        "after": after,
        "existing_documents_preserved": True,
        "job_id": task["job_id"],
        "result": checked,
        "review_packet": review_packet,
    }
    path = workspace / (data["kind"] + "-integration-report.json")
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(
        json.dumps(
            {
                "status": "native-verified-awaiting-visual-review",
                "report": str(path),
                "ai": rendered["ai"],
                "preview": rendered["preview"],
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest", type=Path, required=True)
    p.add_argument("--workspace", type=Path, required=True)
    a = p.parse_args()
    asyncio.run(run(a.manifest.resolve(), a.workspace.resolve()))
