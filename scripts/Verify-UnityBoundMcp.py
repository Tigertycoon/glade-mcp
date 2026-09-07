"""Read-only live checks against one explicitly selected project-bound MCP host."""

import argparse
import asyncio
import json
from pathlib import Path

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--mcp", default="http://127.0.0.1:8778")
    args = parser.parse_args()
    project = args.project.resolve()
    async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
        response = await client.get(args.mcp + "/health")
        response.raise_for_status()
        host = response.json()
        assert Path(host["targetProjectPath"]).resolve() == project, (
            "Wrong host project"
        )
        bridge = host["unityBridgeUrl"]
        response = await client.get(bridge + "/api/health")
        response.raise_for_status()
        health = response.json()
        assert Path(health["projectPath"]).resolve() == project, "Wrong bridge project"
        assert health["projectId"] == host["targetProjectId"], "Wrong project ID"
        assert health["projectBindingRequired"] is True, "Unprotected bridge"
        assert health["bridgeVersion"] == "0.7.24-dev.1", "Wrong bridge version"
        assert health["editorState"] == "ready", "Editor busy"
        assert health["mainThreadStalledMsec"] < 2000, "Main thread busy"
        binding = json.loads(
            (project / "UserSettings/GladeKitBridge.local.json").read_text(
                encoding="utf-8-sig"
            )
        )
        headers = {
            "X-GladeKit-Project-Id": health["projectId"],
            "X-GladeKit-Project-Path": str(project),
            "Authorization": "Bearer " + binding["accessToken"],
        }
        cases = [
            ("missing-binding", "/api/tools/list", {}),
            (
                "wrong-project-id",
                "/api/tools/list",
                {**headers, "X-GladeKit-Project-Id": "wrong-project"},
            ),
            (
                "wrong-project-path",
                "/api/tools/list",
                {**headers, "X-GladeKit-Project-Path": "C:/WrongProject"},
            ),
            (
                "wrong-token",
                "/api/tools/list",
                {**headers, "Authorization": "Bearer invalid-test-token"},
            ),
            ("host-rejected", "/api/health", {"Host": "untrusted.invalid"}),
            ("origin-rejected", "/api/health", {"Origin": "https://untrusted.invalid"}),
        ]
        negative = {}
        for name, path, case_headers in cases:
            response = await client.get(bridge + path, headers=case_headers)
            assert response.status_code == 403, (
                f"{name}: expected 403, received {response.status_code}"
            )
            negative[name] = response.status_code
        response = await client.get(bridge + "/api/tools/list", headers=headers)
        response.raise_for_status()
        assert response.json()["success"] is True

    async with streamablehttp_client(args.mcp + "/mcp") as (read, write, _):
        async with ClientSession(read, write) as session:
            initialized = await session.initialize()
            assert "never kill or restart" in initialized.instructions
            result = await session.call_tool("get_input_system_info", {})
            assert not result.isError, "MCP read failed"
            payload = json.loads(
                "\n".join(c.text for c in result.content if hasattr(c, "text"))
            )
            assert payload.get("success") is True, "Unity read failed"

    report = {
        "status": "PASS",
        "health": health,
        "host": host,
        "negativeChecks": negative,
        "mcpReadTool": "get_input_system_info",
        "mcpReadSuccess": True,
        "fixtureRemoved": not (project / "Assets/GladeKitReloadValidation").exists(),
        "fixtureMetaRemoved": not (
            project / "Assets/GladeKitReloadValidation.meta"
        ).exists(),
    }
    path = project / "Library/GladeKitReloadValidation/bound-mcp-final.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
