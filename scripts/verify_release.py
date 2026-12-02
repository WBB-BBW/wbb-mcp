"""Read-only stdio release verification; does not open Adobe or reload a chat."""

import argparse
import asyncio
import json
import os
from pathlib import Path
import tomllib
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def verify(command, env, expected_version, expected_tool_count=None):
    async with stdio_client(
        StdioServerParameters(command=command, env={**os.environ, **env})
    ) as streams:
        async with ClientSession(*streams) as session:
            await session.initialize()

            async def call(name):
                r = await session.call_tool(name, {})
                assert not r.isError, r.content
                return r.structuredContent["data"]

            cap = await call("capabilities")
            ident = await call("get_runtime_identity")
            tools = (await session.list_tools()).tools
            assert ident["version"] == expected_version
            assert cap["runtime"]["instance_id"] == ident["instance_id"]
            assert ident["tools"] == sorted(t.name for t in tools)
            assert ident["tool_count"] == len(tools) and ident["source_unchanged"]
            if expected_tool_count is not None:
                assert ident["tool_count"] == expected_tool_count
            resources = {}
            for uri in ("creative://project-context", "creative://usage-feedback"):
                r = await session.read_resource(uri)
                resources[uri] = json.loads(r.contents[0].text)["status"]
            return dict(
                scope="fresh stdio connection only, not current chat",
                command=command,
                capabilities=cap,
                identity=ident,
                resources=resources,
                illustrator=await call("diagnose_illustrator_state"),
            )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("report", type=Path)
    p.add_argument("--command")
    p.add_argument("--expected-version", default="0.12.1")
    p.add_argument("--expected-tool-count", type=int)
    a = p.parse_args()
    cfg = tomllib.loads((Path.home() / ".codex/config.toml").read_text())[
        "mcp_servers"
    ]["WBB"]
    r = asyncio.run(
        verify(
            a.command or cfg["command"],
            cfg.get("env", {}),
            a.expected_version,
            a.expected_tool_count,
        )
    )
    a.report.write_text(json.dumps(r, ensure_ascii=False, indent=2))
    print(
        json.dumps(
            {
                k: r["identity"][k]
                for k in (
                    "version",
                    "build_id",
                    "instance_id",
                    "tool_count",
                    "source_unchanged",
                )
            },
            indent=2,
        )
    )
