"""Opt-in source stdio/native PS acceptance, with offline vector planning."""

import argparse
import asyncio
import json
import os
import sys
from datetime import timedelta
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from conversation_skills_mcp.photoshop import live_probe
from conversation_skills_mcp.runtime import sha


async def run(root, asset):
    root.mkdir(parents=True, exist_ok=False)
    workspace = root / "workspace"
    before = live_probe()
    calls = []
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "conversation_skills_mcp.server"],
        env={**os.environ, "CREATIVE_WORKSPACE": str(workspace)},
    )
    async with stdio_client(params) as streams:
        async with ClientSession(
            *streams, read_timeout_seconds=timedelta(seconds=300)
        ) as session:
            await session.initialize()

            async def call(name, args):
                result = await session.call_tool(name, args)
                assert not result.isError, result.content
                calls.append(name)
                return result.structuredContent["data"]

            identity = await call("get_runtime_identity", {})
            assert identity["version"] == "0.10.0" and identity["tool_count"] == 32
            aid = (await call("import_asset", dict(source_path=str(asset))))["asset_id"]
            spec = dict(
                title="PS check through MCP",
                width=640,
                height=480,
                paper_noise=False,
                assets=[
                    dict(
                        id="subject",
                        name="Subject",
                        asset_id=aid,
                        x=90,
                        y=145,
                        width=175,
                        inner_glow=dict(size=16, noise=10, opacity=75, color="#fff6c0"),
                    )
                ],
                texts=[
                    dict(
                        id="caption",
                        text="WBB CHECK",
                        x=65,
                        y=72,
                        size=28,
                        font="ArialMT",
                    )
                ],
                checks=dict(object_ids=["subject", "caption"]),
            )
            poster = await call("prepare_poster", dict(spec=spec))
            render = await call("render_poster", dict(job_id=poster["job_id"]))
            checks = await call("get_poster_checks", dict(job_id=poster["job_id"]))
            assert checks["status"] == "passed"
            scene = dict(
                title="offline shape scope",
                width=100,
                height=100,
                objects=[
                    dict(
                        id="one",
                        name="One",
                        shapes=[
                            dict(
                                id="base",
                                fill="#ff0000",
                                paths=[
                                    dict(
                                        points=[
                                            dict(anchor=p)
                                            for p in [
                                                [5, 5],
                                                [30, 5],
                                                [55, 5],
                                                [55, 55],
                                                [5, 55],
                                            ]
                                        ]
                                    )
                                ],
                            )
                        ],
                    )
                ],
            )
            vector = await call("prepare_vector", dict(spec=scene))
            parent = workspace / "jobs" / vector["job_id"] / "job.json"
            digest = sha(parent)
            plan = await call(
                "plan_vector_revision",
                dict(
                    job_id=vector["job_id"],
                    revision=dict(
                        objects=[
                            dict(id="one", shape_ids=["base"], simplify_straight=True)
                        ]
                    ),
                ),
            )
            assert (
                not plan["can_apply"]
                and sha(parent) == digest
                and plan["changes"][0]["after"]["anchors"] == 4
            )
    after = live_probe()
    if before.get("running"):
        assert before["documents"] == after["documents"]
    report = dict(
        status="source-stdio-native-PS-and-offline-vector-passed",
        identity=identity,
        calls=calls,
        poster_job=poster["job_id"],
        poster=render,
        checks=checks,
        vector_plan=plan,
        existing_documents_preserved=True,
        scope="No Illustrator native execution; independent stdio session, not current chat",
    )
    (root / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(
        json.dumps(
            dict(
                status=report["status"],
                report=str(root / "report.json"),
                poster=poster["job_id"],
            ),
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--workspace", type=Path, required=True)
    p.add_argument("--asset", type=Path, required=True)
    a = p.parse_args()
    asyncio.run(run(a.workspace, a.asset))
