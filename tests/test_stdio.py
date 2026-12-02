"""Real stdio round trips; this suite must never launch a creative application."""

import asyncio
import json
import os
from pathlib import Path
import re
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from PIL import Image


TOOLS = {
    "plan_vector_revision",
    "get_poster_checks",
    "get_runtime_identity",
    "diagnose_illustrator_state",
    "refresh_native_version",
    "get_production_steps",
    "revise_vector",
    "get_version_tree",
    "inspect_recovery",
    "recover_postprocess",
    "revise_poster",
    "inspect_vector_geometry",
    "build_review_evidence",
    "list_jobs",
    "get_job",
    "capabilities",
    "import_asset",
    "prepare_poster",
    "render_poster",
    "verify_poster",
    "render_layer_video",
    "package_delivery",
    "inspect_vector_reference",
    "prepare_vector",
    "prepare_lettering",
    "render_vector",
    "verify_vector",
    "package_vector",
    "prepare_styled_lettering",
    "revise_lettering",
    "get_review_packet",
    "record_visual_review",
}
PROMPTS = {
    "artistic_type_design",
    "graphic_design_to_video",
    "naive_pastel_poster",
    "image_to_vector",
    "hand_lettering",
}
SKILLS = {
    "artistic-type-design",
    "graphic-design-to-video",
    "naive-pastel-poster",
    "adobe-illustrator",
}


def _parameters(tmp_path):
    """Install an audit guard inside the child, not a mocked MCP transport."""
    guard = tmp_path / "child-guard"
    guard.mkdir()
    marker = tmp_path / "unexpected-native-process.txt"
    (guard / "sitecustomize.py").write_text(
        "import pathlib, sys\n"
        f"_marker = pathlib.Path({str(marker)!r})\n"
        "def _forbid_native_process(event, args):\n"
        "    if event in ('subprocess.Popen', 'os.system', 'os.posix_spawn'):\n"
        "        _marker.write_text(event, encoding='utf-8')\n"
        "        raise RuntimeError('This non-render MCP test must not launch native processes')\n"
        "sys.addaudithook(_forbid_native_process)\n",
        encoding="utf-8",
    )
    project = Path(__file__).resolve().parents[1]
    env = dict(os.environ)
    env["CREATIVE_WORKSPACE"] = str(tmp_path / "workspace")
    env["PYTHONPATH"] = os.pathsep.join((str(guard), str(project / "src")))
    return (
        StdioServerParameters(
            command=sys.executable,
            args=["-m", "conversation_skills_mcp.server"],
            cwd=str(project),
            env=env,
        ),
        marker,
    )


def _data(result, expected_status="ok"):
    assert result.isError is False, result.content
    structured = result.structuredContent
    assert structured["status"] == expected_status
    assert isinstance(structured["data"], dict)
    # The legacy text representation must carry the same structured result.
    text = next(item.text for item in result.content if item.type == "text")
    assert json.loads(text) == structured
    return structured["data"]


def test_stdio_discovery_resources_prompts_and_prepare_without_adobe(tmp_path):
    params, marker = _parameters(tmp_path)
    fixture = tmp_path / "测试素材.png"
    Image.new("RGBA", (80, 96), "#aabb66").save(fixture)

    async def exercise():
        async with stdio_client(params) as streams:
            async with ClientSession(*streams) as session:
                initialized = await session.initialize()
                assert initialized.serverInfo.name == "WBB"
                assert initialized.capabilities.tools is not None
                assert initialized.capabilities.resources is not None
                assert initialized.capabilities.prompts is not None

                tools = (await session.list_tools()).tools
                assert {tool.name for tool in tools} == TOOLS
                assert all(tool.outputSchema for tool in tools)

                resources = (await session.list_resources()).resources
                uris = {str(resource.uri) for resource in resources}
                assert "creative://catalog" in uris
                assert {
                    "creative://project-context",
                    "creative://usage-feedback",
                } <= uris
                local_context = await session.read_resource(
                    "creative://project-context"
                )
                assert (
                    json.loads(local_context.contents[0].text)["status"]
                    == "not_configured"
                )
                catalog = await session.read_resource("creative://catalog")
                entries = json.loads(catalog.contents[0].text)["skills"]
                assert {entry["name"] for entry in entries} == SKILLS
                for entry in entries:
                    assert entry["entry"] in uris
                    assert (
                        (await session.read_resource(entry["entry"])).contents[0].text
                    )

                # Read a full skill resource tree and follow every local Markdown link.
                pastel = "creative://skills/naive-pastel-poster/"
                for uri in sorted(uri for uri in uris if uri.startswith(pastel)):
                    resource = await session.read_resource(uri)
                    body = resource.contents[0].text
                    assert body
                    for linked in re.findall(r"\]\((creative://[^)]+)\)", body):
                        assert linked in uris
                        assert (await session.read_resource(linked)).contents[0].text

                assert {
                    prompt.name for prompt in (await session.list_prompts()).prompts
                } == PROMPTS
                prompt = await session.get_prompt(
                    "naive_pastel_poster",
                    arguments={"subject": "红心芭乐", "title": "芭乐有点甜"},
                )
                assert "芭乐有点甜" in prompt.messages[0].content.text

                capabilities = _data(await session.call_tool("capabilities", {}))
                assert set(capabilities["skills"]) == SKILLS
                assert capabilities["transport"] == "stdio"

                imported = _data(
                    await session.call_tool(
                        "import_asset", {"source_path": str(fixture)}
                    )
                )
                assert (imported["width"], imported["height"]) == (80, 96)
                spec = {
                    "title": "芭乐有点甜",
                    "width": 128,
                    "height": 160,
                    "assets": [
                        {
                            "id": "guava",
                            "name": "完整芭乐",
                            "asset_id": imported["asset_id"],
                            "x": 20,
                            "y": 30,
                            "width": 80,
                            "inner_glow": {"size": 12, "noise": 50},
                        }
                    ],
                }
                prepared = _data(
                    await session.call_tool("prepare_poster", {"spec": spec}),
                    "prepared",
                )
                assert prepared["canvas"] == [128, 160]
                found = _data(await session.call_tool("list_jobs", {"query": "芭乐"}))
                assert prepared["job_id"] in {j["job_id"] for j in found["jobs"]}
                saved = _data(
                    await session.call_tool("get_job", {"job_id": prepared["job_id"]}),
                    "prepared",
                )
                assert saved["status"] == "prepared"
                assert prepared["layer_count"] == 1
                state = _data(
                    await session.call_tool(
                        "verify_poster", {"job_id": prepared["job_id"]}
                    ),
                    "prepared",
                )
                assert state["status"] == "prepared"
                job = Path(prepared["job_path"])
                assert job.is_relative_to(tmp_path / "workspace")
                assert (
                    json.loads((job / "job.json").read_text())["status"] == "prepared"
                )
                assert not (job / "output").exists()
                assert not (job / "native-result.json").exists()

                # Exercise the new typed lettering entry over the real transport.
                isolated = tmp_path / "isolated.png"
                image = Image.new("RGBA", (30, 40))
                image.paste("blue", (3, 3, 25, 35))
                image.save(isolated)
                aid = _data(
                    await session.call_tool(
                        "import_asset", {"source_path": str(isolated)}
                    )
                )["asset_id"]
                lettering = _data(
                    await session.call_tool(
                        "prepare_styled_lettering",
                        {
                            "spec": {
                                "text": "P",
                                "reference_asset_ids": [aid, aid],
                                "width": 100,
                                "height": 100,
                                "glyphs": [
                                    dict(
                                        id="p1",
                                        character="P",
                                        asset_id=aid,
                                        x=10,
                                        y=10,
                                        width=40,
                                    )
                                ],
                            }
                        },
                    ),
                    "prepared",
                )
                assert len(lettering["references"]) == 2
                assert not (Path(lettering["job_path"]) / "output").exists()
                assert (
                    await session.call_tool(
                        "get_review_packet", {"job_id": lettering["job_id"]}
                    )
                ).isError
                prompt = await session.get_prompt("hand_lettering", {"text": "HELLO"})
                assert "prepare_styled_lettering" in prompt.messages[0].content.text
                assert "record_visual_review" in prompt.messages[0].content.text

    asyncio.run(exercise())
    assert not marker.exists(), (
        "Discovery/preparation attempted to launch a native process"
    )


def test_stdio_invalid_inputs_are_tool_errors_and_do_not_render(tmp_path):
    params, marker = _parameters(tmp_path)

    async def exercise():
        async with stdio_client(params) as streams:
            async with ClientSession(*streams) as session:
                await session.initialize()
                for tool, arguments in [
                    ("import_asset", {"source_path": str(tmp_path / "missing.png")}),
                    ("verify_poster", {"job_id": "../../outside"}),
                    (
                        "prepare_poster",
                        {
                            "spec": {
                                "title": "invalid input",
                                "assets": [
                                    {
                                        "id": "bad",
                                        "name": "bad",
                                        "asset_id": "../../outside.png",
                                        "x": 0,
                                        "y": 0,
                                        "width": 32,
                                    }
                                ],
                            }
                        },
                    ),
                    (
                        "prepare_poster",
                        {
                            "spec": {
                                "title": "invalid numeric value",
                                "assets": [
                                    {
                                        "id": "bad",
                                        "name": "bad",
                                        "asset_id": "a" * 24 + ".png",
                                        "x": "NaN",
                                        "y": 0,
                                        "width": 32,
                                    }
                                ],
                            }
                        },
                    ),
                ]:
                    result = await session.call_tool(tool, arguments)
                    assert result.isError is True, (tool, result)
                    assert any(
                        item.type == "text" and item.text for item in result.content
                    )

    asyncio.run(exercise())
    assert not marker.exists()
    jobs = tmp_path / "workspace" / "jobs"
    assert not jobs.exists() or not list(jobs.iterdir())
