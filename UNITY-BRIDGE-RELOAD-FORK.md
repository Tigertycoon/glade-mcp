# Reload-safe Unity bridge fork

This fork carries a focused lifecycle and transport fix for the GladeKit Unity
Editor bridge. It is intended to be consumed as a pinned Unity Package Manager
(UPM) Git dependency across multiple projects.

## Install

Add this exact dependency to the `dependencies` object in
`Packages/manifest.json`:

```json
"com.gladekit.mcp-bridge": "https://github.com/Tigertycoon/glade-mcp.git?path=/unity-bridge#v0.7.23-tellurian.2"
```

The historical `tellurian.2` suffix identifies the first fully verified patch
lineage. It does not restrict the package to the Tellurian project. Do not point
a production project at the moving maintenance branch or at an unpinned `HEAD`.

If a project currently embeds the package under
`Packages/com.gladekit.mcp-bridge`, migrate it separately: update the manifest,
let Unity resolve the Git package, verify `Packages/packages-lock.json`, run the
gate below, and only then remove the embedded copy. Do not keep both forms.

## Scope and provenance

- Upstream repository: `Glade-tool/glade-mcp`
- Upstream base: `6c6b5457453f82c6eb44877be20067ee4162f38a`
- Focused fork commit: `491cfc6` (`UnityBridgeServer.cs` and `package.json` only)
- Package version and immutable tag: `0.7.23-tellurian.2` /
  `v0.7.23-tellurian.2`
- Maintenance branch: `fix/unity-bridge-reload`

The bridge replaces `HttpListener` with a loopback-only HTTP/1.1 adapter backed
by `TcpListener`, shuts the listener and active clients down before assembly
reload or editor quit, joins the listener thread, and retries persistently when
port `8765` is temporarily occupied. Batch-mode Unity and Asset Import Worker
processes are excluded from owning the bridge port.

The fork deliberately keeps the existing endpoint contracts for:

- `GET /api/health`
- `GET /api/tools/list`
- `POST /api/tools/execute`
- `OPTIONS` preflight requests

## Per-project acceptance gate

A successful test in one Unity project is not acceptance for another Unity
version or package graph. Validate every project independently:

1. Record the exact project path, Git revision, Unity version, and pinned fork
   revision.
2. Confirm batch-mode Unity does not start the server.
3. Confirm Asset Import Worker logs contain no bridge start line.
4. Confirm the main editor process owns port `8765`.
5. Trigger three real script compilations / managed-domain reloads without using
   a bridge request that refreshes the bridge's own assembly.
6. Confirm there is no socket bind error and the bridge restarts after every
   reload.
7. Run the read-only contract probe:

   ```powershell
   ./scripts/Test-UnityBridgeContract.ps1 `
     -ExpectedProjectPath 'C:\path\to\UnityProject'
   ```

The probe verifies the health response, pinned bridge version, exact project
path when supplied, tool listing, a read-only `get_input_system_info` call, and
the Windows listener process. It does not trigger or prove domain reloads.

Only one bridge can own the shared default port `8765`. Parallel open Unity
projects need a future configurable-port design; that is outside this patch.

## Updating the fork

1. Fetch `upstream` and inspect changes to `UnityBridgeServer.cs`, lifecycle
   hooks, process filters, and endpoint contracts.
2. Rebase or port the focused patch without silently dropping any part of it.
3. Give the package a new prerelease version and create a new immutable tag.
4. Run the full per-project acceptance gate before moving any project pin.
5. Keep older tags intact so existing projects remain reproducible.

The upstream release workflow is disabled on the GitHub fork. Fork tags are UPM
distribution points only and must not publish the upstream Python package.
