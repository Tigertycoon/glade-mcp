"""Recovery must distinguish busy from closed, preserve binding, and never replay writes."""
import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from gladekit_mcp import bridge
from gladekit_mcp.server import _handle_tool_call


def response(data):
    return MagicMock(json=lambda: data, raise_for_status=lambda: None)


@pytest.mark.asyncio
async def test_wait_recovers_busy_then_ready_without_mutating():
    probe = AsyncMock(side_effect=[
        {"status": "ok", "editorState": "compiling"},
        {"status": "ok", "mainThreadStalledMsec": 8000},
        {"status": "ok", "editorState": "ready", "projectId": "rpg"},
    ])
    client = MagicMock(post=AsyncMock())
    with patch.object(bridge, "check_health", probe), patch.object(bridge, "_get_client", return_value=client), \
            patch.object(bridge.asyncio, "sleep", AsyncMock()):
        result = await bridge.wait_for_unity()
    assert result["state"] == "READY"
    assert result["projectId"] == "rpg"
    assert probe.await_count == 3
    client.post.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["WRONG_PROJECT: other project", "UNSAFE_BRIDGE: missing binding"])
async def test_wait_refuses_binding_errors_immediately(reason):
    probe = AsyncMock(side_effect=bridge.UnityBridgeError(reason))
    with patch.object(bridge, "check_health", probe):
        result = await bridge.wait_for_unity()
    assert not result["success"]
    assert not result["restartAllowed"]
    assert result["message"] == reason
    assert probe.await_count == 1


@pytest.mark.asyncio
async def test_wait_budget_includes_slow_network_probe():
    async def slow_probe(*_):
        await asyncio.sleep(10)
    start = asyncio.get_running_loop().time()
    with patch.object(bridge, "check_health", slow_probe):
        result = await bridge.wait_for_unity(timeout_seconds=0.03)
    assert asyncio.get_running_loop().time() - start < 0.5
    assert not result["success"]
    assert "BUSY" in result["message"]


@pytest.mark.asyncio
async def test_health_read_timeout_is_not_reported_as_closed():
    client = MagicMock(get=AsyncMock(side_effect=httpx.ReadTimeout("")))
    with patch.object(bridge, "_get_client", return_value=client):
        with pytest.raises(bridge.UnityBridgeError, match="TARGET_PROJECT_BUSY"):
            await bridge.check_health()


@pytest.mark.asyncio
async def test_bound_busy_editor_is_rejected_before_post(monkeypatch):
    monkeypatch.setenv("GLADEKIT_EXPECTED_PROJECT_ID", "rpg")
    client = MagicMock(post=AsyncMock())
    with patch.object(bridge, "check_health", AsyncMock(return_value={"isCompiling": True})), \
            patch.object(bridge, "_get_client", return_value=client):
        result = json.loads(await bridge.execute_tool("create_game_object", {}))
    assert result["message"].startswith("TARGET_PROJECT_BUSY")
    client.post.assert_not_called()


@pytest.mark.asyncio
async def test_interrupted_write_is_never_replayed():
    client = MagicMock(post=AsyncMock(side_effect=httpx.RemoteProtocolError("reload disconnected")))
    with patch.object(bridge, "_get_client", return_value=client):
        result = json.loads(await bridge.execute_tool("create_game_object", {}))
    assert result["outcomeUnknown"]
    assert not result["restartAllowed"]
    assert client.post.await_count == 1


@pytest.mark.asyncio
async def test_compilation_deadline_includes_network_wait_and_does_not_claim_success():
    async def slow_get(*_, **__):
        await asyncio.sleep(10)
    start = asyncio.get_running_loop().time()
    client = MagicMock(get=slow_get)
    with patch.object(bridge, "_get_client", return_value=client):
        with pytest.raises(bridge.UnityBridgeError, match="COMPILATION_PENDING"):
            await bridge._wait_for_compilation("http://unused", timeout_seconds=0.03)
    assert asyncio.get_running_loop().time() - start < 0.5


@pytest.mark.asyncio
async def test_compilation_count_increment_does_not_return_while_still_compiling():
    client = MagicMock(get=AsyncMock(side_effect=[
        response({"isCompiling": True, "compilationCount": 6}),
        response({"isCompiling": False, "compilationCount": 6}),
    ]))
    with patch.object(bridge, "_get_client", return_value=client), patch.object(bridge.asyncio, "sleep", AsyncMock()):
        await bridge._wait_for_compilation("http://unused", baseline_count=5)
    assert client.get.await_count == 2


@pytest.mark.asyncio
async def test_successful_write_with_pending_compile_preserves_applied_outcome():
    client = MagicMock(post=AsyncMock(return_value=response({
        "success": True, "requiresCompilation": True, "compilationCount": 5, "result": "script saved",
    })))
    with patch.object(bridge, "_get_client", return_value=client), patch.object(
        bridge, "_wait_for_compilation", AsyncMock(side_effect=bridge.UnityBridgeError("COMPILATION_PENDING"))
    ):
        result = json.loads(await bridge.execute_tool("create_script", {}))
    assert result["operationApplied"]
    assert result["compilationPending"]
    assert result["toolResult"] == "script saved"
    assert client.post.await_count == 1


@pytest.mark.asyncio
async def test_wait_meta_tool_uses_host_recovery_not_unity_dispatch():
    with patch.object(bridge, "wait_for_unity", AsyncMock(return_value={"success": True, "state": "READY"})) as wait:
        result = await _handle_tool_call("wait_for_unity", {"timeoutSeconds": 10})
    assert json.loads(result[0].text)["state"] == "READY"
    wait.assert_awaited_once_with(timeout_seconds=10)
