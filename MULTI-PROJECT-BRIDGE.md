# Project-bound parallel Unity bridges

The `feature/multi-project-bridge` branch is an unreleased development line.
It builds on the reload-safe `v0.7.23-tellurian.2` tag without changing that
tag or any project pinned to it.

Its goal is stronger than selecting an editor by prompt: an MCP host bound to
one Unity project must be technically unable to execute a request in another
Unity project.

## Identity and local configuration

On first interactive editor load, the Unity package creates:

- `ProjectSettings/GladeKitBridgeSettings.json`: stable project id. Commit this
  file with the Unity project.
- `UserSettings/GladeKitBridge.local.json`: machine-local bridge port and
  access token. Never commit or publish this file.

The port can be changed under **Edit > Project Settings > GladeKit MCP
Bridge**. Applying a new port restarts only that project's bridge. The package
continues to exclude Unity batch-mode jobs and Asset Import Workers from
owning an interactive bridge port.

Every endpoint except `GET /api/health` requires all three values:

- `X-GladeKit-Project-Id`
- `X-GladeKit-Project-Path`
- `Authorization: Bearer <machine-local token>`

The bridge checks them before dispatching any request to Unity. Health stays
unauthenticated on loopback so a client can distinguish a closed target from a
wrong project; it never returns the token.

## One persistent MCP host per Unity project

Start a separate long-lived HTTP MCP host for each project. `--unity-project`
loads the id, port, path, and token file while Unity is open or closed:

```powershell
uv run --project C:\Users\Niklas\Tools\glade-mcp\mcp-server `
  gladekit-mcp `
  --unity-project 'X:\path\to\RPG' `
  --transport http `
  --host 127.0.0.1 `
  --port 8768 `
  --path /mcp
```

Use a different MCP port for the next project, for example `8778`. The Unity
bridge port is read from that project's local settings and is separate from
the MCP port.

The MCP host itself starts without Unity. Its `/health` endpoint remains
available and reports the configured target without exposing credentials.
Unity operations then have four explicit outcomes:

- `READY`: matching authenticated bridge is available.
- `TARGET_PROJECT_BUSY`: the editor reports compilation/import, its main-thread
  heartbeat is stale, or a status request timed out. Keep the editor open.
- `TARGET_PROJECT_UNAVAILABLE`: no responding target bridge; it may be closed
  **or reloading**. A socket failure alone does not prove which.
- `WRONG_PROJECT`: the listener belongs to another project.
- `UNSAFE_BRIDGE` or HTTP 403: the bridge does not enforce the binding or
  rejected the credentials.

There is no port probing or fallback to another open Unity editor.

## Bind Codex to the project host

Place a project-scoped `.codex/config.toml` in the repository. For the RPG
example:

```toml
[mcp_servers.gladekit-unity]
url = "http://127.0.0.1:8768/mcp"
enabled = true
required = false
startup_timeout_sec = 30
tool_timeout_sec = 120
```

The Space Dogfight repository points the same local server name at its own MCP
port, for example `http://127.0.0.1:8778/mcp`. `required = false` ensures Codex
can still perform filesystem, Git, and closed-editor test work if the local MCP
host is unavailable. A running project host still refuses Unity operations
while its target editor is closed.

## Reload recovery (0.7.24-dev.1)

Windows Unity Mono creates inheritable socket handles. Compiler/import child
processes can retain the old listener after `StopServer`, preventing the next
managed domain from binding until the child exits. The bridge now clears handle
inheritance before listening and on accepted connections. Address reuse remains
disabled; this does not allow another editor to take over an occupied port.

`GET /api/health` answers on a worker using a main-thread-built snapshot. It
reports `editorState` and `mainThreadStalledMsec` without queuing behind imports.
Compilation counts persist in Unity SessionState across managed-domain reloads.
Compilation waits use elapsed wall time, including failed network calls, and
report `COMPILATION_PENDING` if completion was not observed instead of claiming
success after the deadline.

The MCP `wait_for_unity` tool polls only the bound target for up to 60 seconds
per call. Repeat it during longer imports. Do not kill/restart Unity in response
to bridge timeouts without explicit user authorization. A lost mutation response
has an unknown outcome: wait and inspect the target before considering a retry.
No mutation is automatically replayed.

Existing inherited handles cannot be retroactively removed by loading new code.
During migration from an already wedged bridge, choose a free project-local
bridge port and restart only that project's MCP host. This avoids closing the
editor or terminating its workers.

`scripts/Probe-UnityMonoSocket.cs` reproduces the inherited-port failure and tests
the production socket fix with the affected Unity installation's Mono runtime.
`scripts/Test-UnityBridgeCompile.ps1` compiles the fork using a project's existing
compiler response file and writes its output only to a temporary directory.

The dev.1 candidate passed three live script reloads in Smaller Games on
2026-09-08, plus a main-thread busy-health test and fixture cleanup reload,
without restarting Unity. See [RELOAD-RECOVERY.md](RELOAD-RECOVERY.md) for exact
versions, measured timings, reproducible checks and remaining release gates.

After every project has its scoped entry, disable the old global shared
`gladekit-unity` endpoint. Leaving it enabled would retain an ambiguous route.

## Required acceptance before a release tag

1. Run Python unit tests and Unity EditMode tests.
2. Open two different Unity projects simultaneously on distinct ports.
3. Verify each MCP host reports its configured project id and path.
4. Execute a read-only tool through each host.
5. Point each host at the other project's bridge and prove the request is
   rejected before tool dispatch.
6. Repeat after three managed-domain reloads in both editors.
7. Close one editor and prove its MCP host reports `TARGET_PROJECT_UNAVAILABLE`
   while the other project continues normally.
8. Run a Unity batch-mode test with the interactive editor closed and verify it
   does not claim the bridge port.

Only after those gates pass should this branch receive a new immutable UPM
tag. Existing projects pinned to `v0.7.23-tellurian.2` remain unaffected.
