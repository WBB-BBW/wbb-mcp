"""Opt-in real Adobe/MCP integration run using an explicit manifest and workspace."""

import argparse
import asyncio
from datetime import timedelta
import json
import os
from pathlib import Path
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from conversation_skills_mcp.photoshop import live_probe


async def run(manifest: Path, workspace: Path):
    data = json.loads(manifest.read_text(encoding="utf-8"))
    before = live_probe()
    env = dict(os.environ, CREATIVE_WORKSPACE=str(workspace))
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "conversation_skills_mcp.server"], env=env
    )
    report = {"before": before, "calls": []}
    async with stdio_client(params) as streams:
        async with ClientSession(
            *streams, read_timeout_seconds=timedelta(seconds=300)
        ) as session:
            await session.initialize()

            async def call(name, args):
                value = await session.call_tool(name, args)
                if value.isError:
                    raise RuntimeError(str(value.content))
                report["calls"].append(name)
                return value.structuredContent["data"]

            report["capabilities"] = await call("capabilities", {})
            imported = {}
            for key, path in data["inputs"].items():
                source = (
                    (manifest.parent / path).resolve()
                    if not Path(path).is_absolute()
                    else Path(path)
                )
                imported[key] = (
                    await call("import_asset", {"source_path": str(source)})
                )["asset_id"]
            for asset in data["spec"]["assets"]:
                asset["asset_id"] = imported[asset["asset_id"]]
            job = await call("prepare_poster", {"spec": data["spec"]})
            report["job_id"] = job["job_id"]
            report["render"] = await call("render_poster", {"job_id": job["job_id"]})
            report["verification"] = await call(
                "verify_poster", {"job_id": job["job_id"]}
            )
            report["video"] = await call(
                "render_layer_video",
                {"job_id": job["job_id"], "config": data.get("video", {})},
            )
            # A smoke run cannot truthfully perform visual inspection itself.
            report["review_packet"] = await call(
                "get_review_packet", {"job_id": job["job_id"]}
            )
    report["after"] = live_probe()
    if report["before"].get("running"):
        if report["before"].get("documents") != report["after"].get("documents"):
            raise RuntimeError("Existing document state changed; inspect Photoshop")
    report["existing_documents_preserved"] = True
    report["status"] = "native-verified-awaiting-visual-review"
    workspace.mkdir(parents=True, exist_ok=True)
    path = workspace / "integration-report.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "status": report["status"],
                "report": str(path),
                "job_id": report["job_id"],
                "preview": report["render"]["preview"],
                "video": report["video"]["video"],
                "review_packet": report["review_packet"],
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    args = parser.parse_args()
    asyncio.run(run(args.manifest.resolve(), args.workspace.resolve()))
