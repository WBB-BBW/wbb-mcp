"""Read-only MCP connection check. No Adobe launch or document/task writes."""

import argparse
import asyncio
from datetime import timedelta
import json
import os
from pathlib import Path
import queue
import subprocess
import threading
import time

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def verify_legacy_text_client(server, expected):
    """Exercise an older JSON-RPC client without SDK result decoding."""
    env = {**os.environ, **server.get("env", {}), "PATH": "/usr/bin:/bin"}
    process = subprocess.Popen([server["command"], *server.get("args", [])], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8", cwd=server.get("cwd", "/"), env=env)
    received = queue.Queue()

    def read():
        for line in process.stdout:
            received.put(line)
        received.put(None)

    reader = threading.Thread(target=read, daemon=True)
    reader.start()

    def send(value):
        process.stdin.write(json.dumps({"jsonrpc": "2.0", **value}) + "\n")
        process.stdin.flush()

    def response(request_id):
        deadline = time.monotonic() + 30
        while True:
            line = received.get(timeout=max(0.01, deadline - time.monotonic()))
            if line is None:
                raise ValueError("Server exited before JSON-RPC response")
            message = json.loads(line)  # Any non-protocol stdout fails this check.
            if message.get("id") == request_id:
                if "error" in message:
                    raise ValueError(str(message["error"]))
                return message["result"]
            if time.monotonic() > deadline:
                raise TimeoutError("JSON-RPC response deadline")

    try:
        send({"id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "workbuddy-compatibility-probe", "version": "1"}}})
        initialized = response(1)
        assert initialized["protocolVersion"] == "2024-11-05"
        send({"method": "notifications/initialized"})
        send({"id": 2, "method": "tools/list", "params": {}})
        tools = response(2)
        assert len(tools["tools"]) == expected["tool_count"]
        send({"id": 3, "method": "tools/call", "params": {"name": "get_runtime_identity", "arguments": {}}})
        result = response(3)
        assert not result.get("isError", False)
        identity = json.loads(next(c["text"] for c in result["content"] if c["type"] == "text"))["data"]
        assert all(identity[key] == value for key, value in expected.items())
        return {"protocol_version": "2024-11-05", "tools": len(tools["tools"]), "text_only_client": "passed", "stdout_json_rpc_only": True}
    finally:
        process.stdin.close()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.terminate()  # This probe's own child server only; never Adobe.
            process.wait(timeout=5)
        reader.join(timeout=1)
        process.stdout.close()


def tool_data(result):
    if result.isError:
        raise ValueError(str(result.content))
    text = next(c.text for c in result.content if c.type == "text")
    fallback = json.loads(text)
    if result.structuredContent is not None and fallback != result.structuredContent:
        raise ValueError("Text and structured tool results differ")
    return fallback["data"]


async def verify(server, expected):
    env = {**os.environ, **server.get("env", {}), "PATH": "/usr/bin:/bin"}
    params = StdioServerParameters(command=server["command"], args=server.get("args", []), env=env, cwd=server.get("cwd", "/"))
    async with stdio_client(params) as streams:
        async with ClientSession(*streams, read_timeout_seconds=timedelta(seconds=30)) as session:
            initialized = await session.initialize()
            identity = tool_data(await session.call_tool("get_runtime_identity", {}))
            for key, value in expected.items():
                if identity[key] != value:
                    raise ValueError("Unexpected runtime " + key)
            tools = (await session.list_tools()).tools
            assert identity["tools"] == sorted(t.name for t in tools)
            assert identity["tool_count"] == len(tools) and identity["source_unchanged"]
            capabilities = tool_data(await session.call_tool("capabilities", {}))
            assert capabilities["runtime"]["instance_id"] == identity["instance_id"]
            assert capabilities["release_stage"] in ("production", "public-baseline")
            resources = (await session.list_resources()).resources
            uris = {str(r.uri) for r in resources}
            catalog = json.loads((await session.read_resource("creative://catalog")).contents[0].text)
            for skill in catalog["skills"]:
                assert skill["entry"] in uris
                assert (await session.read_resource(skill["entry"])).contents[0].text
            context = {}
            for uri in ("creative://project-context", "creative://usage-feedback"):
                context[uri] = json.loads((await session.read_resource(uri)).contents[0].text)["status"]
            prompts = (await session.list_prompts()).prompts
            prompt = await session.get_prompt("naive_pastel_poster", arguments={"subject": "苹果", "title": "连接检查"})
            assert "连接检查" in prompt.messages[0].content.text
            invalid = await session.call_tool("prepare_vector", {"spec": {}})
            assert invalid.isError and any(c.type == "text" and c.text for c in invalid.content)
            return {
                "scope": "fresh stdio connection using WorkBuddy config; not WorkBuddy UI or an existing chat",
                "identity": identity,
                "protocol_version": initialized.protocolVersion,
                "tool_count": len(tools), "prompt_count": len(prompts), "resource_count": len(resources),
                "context": context,
                "checks": {"minimal_gui_path": True, "text_result_fallback": True, "resource_skill_entries": True, "prompts": True, "invalid_input_rejected": True},
                "environment": {k: capabilities[k] for k in ("photoshop", "illustrator", "ffmpeg", "ffprobe")},
            }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config", type=Path, required=True)
    p.add_argument("--expected", type=Path, default=Path(__file__).with_name("expected-runtime.json"))
    p.add_argument("--report", type=Path, required=True)
    a = p.parse_args()
    server = json.loads(a.config.read_text())["mcpServers"]["WBB"]
    expected = json.loads(a.expected.read_text())
    report = asyncio.run(verify(server, expected))
    report["legacy_client"] = verify_legacy_text_client(server, expected)
    a.report.parent.mkdir(parents=True, exist_ok=True)
    a.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("scope", "tool_count", "prompt_count", "protocol_version", "checks")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
