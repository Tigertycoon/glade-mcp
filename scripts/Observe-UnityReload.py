"""Opt-in live health/MCP observer; never changes Assets or editor state.

Run with the fork's MCP virtualenv. Install the documented temporary fixture
separately, and start this observer before triggering each compile or busy test.
Only sanitized health data and MCP recovery results are saved as evidence.
"""

import argparse
import asyncio
import json
from pathlib import Path
import time

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


def require(condition, message):
    if not condition:
        raise AssertionError(message)


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--pid", required=True, type=int)
    parser.add_argument("--revision", type=int)
    parser.add_argument("--busy", action="store_true")
    parser.add_argument("--mcp", default="http://127.0.0.1:8778")
    args = parser.parse_args()
    require(bool(args.revision) != args.busy, "Choose one revision or --busy")
    project = args.project.resolve()
    output = project / "Library" / "GladeKitReloadValidation"
    label = "busy" if args.busy else f"reload-{args.revision}"
    receipt_path = output / (
        "block-done.json" if args.busy else f"ready-{args.revision}.json"
    )
    require(not receipt_path.exists(), f"Stale receipt: {receipt_path}")
    samples = []
    started = time.perf_counter()
    recovery = None
    short_wait = None
    wait_events = []
    async with httpx.AsyncClient(timeout=1, trust_env=False) as client:
        host_response = await client.get(args.mcp + "/health")
        host_response.raise_for_status()
        host = host_response.json()
        require(
            Path(host["targetProjectPath"]).resolve() == project, "Wrong MCP project"
        )
        bridge = host["unityBridgeUrl"]

        def identity(health):
            require(
                Path(health["projectPath"]).resolve() == project, "Wrong bridge path"
            )
            require(health["projectId"] == host["targetProjectId"], "Wrong project ID")
            require(health["projectBindingRequired"] is True, "Unprotected bridge")
            require(health["bridgeVersion"] == "0.7.24-dev.1", "Wrong bridge version")

        baseline = (await client.get(bridge + "/api/health")).json()
        identity(baseline)
        async with streamablehttp_client(args.mcp + "/mcp") as (read, write, _):
            async with ClientSession(read, write) as session:

                async def timed_wait(seconds):
                    result = await session.call_tool(
                        "wait_for_unity", {"timeoutSeconds": seconds}
                    )
                    wait_events.append(
                        {
                            "elapsedSeconds": round(time.perf_counter() - started, 3),
                            "timeoutSeconds": seconds,
                        }
                    )
                    return result

                initialized = await session.initialize()
                require(
                    "never kill or restart" in initialized.instructions,
                    "Missing recovery guidance",
                )
                names = [tool.name for tool in (await session.list_tools()).tools]
                require("wait_for_unity" in names, "Recovery tool missing")
                print(
                    json.dumps(
                        {"state": "OBSERVING", "label": label, "baseline": baseline}
                    ),
                    flush=True,
                )
                previous = None
                while time.perf_counter() - started < 120:
                    tick = time.perf_counter()
                    sample = {"elapsedSeconds": round(tick - started, 3)}
                    try:
                        response = await client.get(bridge + "/api/health")
                        response.raise_for_status()
                        health = response.json()
                        identity(health)
                        sample.update(health)
                        state = health["editorState"]
                        if health["mainThreadStalledMsec"] >= 2000:
                            state = "main-thread-busy"
                    except httpx.HTTPError as exc:
                        state = "unavailable"
                        sample["errorKind"] = type(exc).__name__
                    sample["requestMsec"] = round(
                        (time.perf_counter() - tick) * 1000, 2
                    )
                    sample["observedState"] = state
                    samples.append(sample)
                    if state != previous:
                        print(json.dumps(sample), flush=True)
                        previous = state
                    if not args.busy and state == "unavailable" and recovery is None:
                        recovery = asyncio.create_task(timed_wait(60))
                    if args.busy and state == "main-thread-busy" and short_wait is None:
                        short_wait = asyncio.create_task(timed_wait(1))
                    if receipt_path.exists() and state == "ready":
                        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
                        require(receipt["pid"] == args.pid, "Unity PID changed")
                        require(
                            Path(receipt["projectPath"]).resolve() == project,
                            "Wrong receipt project",
                        )
                        if not args.busy:
                            require(
                                health["compilationCount"]
                                > baseline["compilationCount"],
                                "Counter did not survive reload",
                            )
                            require(recovery is not None, "No reload was observed")
                            waited = await recovery
                        else:
                            require(
                                short_wait is not None, "No busy health was observed"
                            )
                            busy_result = await short_wait
                            busy_text = "\n".join(
                                c.text
                                for c in busy_result.content
                                if hasattr(c, "text")
                            )
                            busy_payload = json.loads(busy_text)
                            require(
                                busy_payload["success"] is False,
                                "Busy wait falsely returned READY",
                            )
                            require(
                                busy_payload["restartAllowed"] is False,
                                "Busy wait allowed restart",
                            )
                            require(
                                "TARGET_PROJECT_BUSY" in busy_payload["message"],
                                "Busy not distinguished",
                            )
                            waited = await timed_wait(10)
                        wait_text = "\n".join(
                            c.text for c in waited.content if hasattr(c, "text")
                        )
                        wait_payload = json.loads(wait_text)
                        require(
                            wait_payload["success"] is True,
                            "Recovery wait did not succeed",
                        )
                        require(
                            wait_payload["projectId"] == host["targetProjectId"],
                            "Wrong recovered project",
                        )
                        require(
                            wait_payload["restartAllowed"] is False,
                            "Recovery allowed restart",
                        )
                        break
                    await asyncio.sleep(0.2)
                else:
                    raise TimeoutError(
                        "Live validation did not finish within 120 seconds"
                    )

    report = {
        "status": "PASS",
        "label": label,
        "host": host,
        "baseline": baseline,
        "receipt": receipt,
        "recoveryResult": wait_payload,
        "waitEvents": wait_events,
        "samples": samples,
    }
    if args.busy:
        report["busyResult"] = busy_payload
    report_path = output / f"{label}-observations.json"
    output.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "status": "PASS",
                "label": label,
                "pid": receipt["pid"],
                "compilationCount": health["compilationCount"],
                "report": str(report_path),
            }
        ),
        flush=True,
    )


if __name__ == "__main__":
    asyncio.run(main())
