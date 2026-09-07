# Unity reload recovery: 2026-09-08

Candidate: 0.7.24-dev.1 on feature/multi-project-bridge, implementation commit
`a8b30d96e44d2b05f2b00f663e3c57fdb2973ede` (based on d760325).

## Observed failure

Smaller Games was running Unity 6000.6.0f1 with the dev.0 package. Its MCP
host on 8778 answered in 47ms while Unity bridge health on 8775 timed out.
The editor log recorded a successful server start, StopServer on reload,
completed domain reloads (30402ms and 9441ms), followed by repeated socket
AddressAlreadyInUse failures. The old listener remained attributed to the
editor PID even after StopServer.

Using this exact installation's bundled Mono runtime, the standalone probe
reproduces the mechanism on an ephemeral port:

1. Create a listener and start a compiler-like child process.
2. Mono creates an inheritable socket; the child retains that socket/port.
3. Stop the listener and join its accept thread successfully.
4. Rebinding still fails with AddressAlreadyInUse while the child runs.
5. Repeat with the production PreventInheritance helper. The child has no
   listener and rebinding succeeds immediately while it is still running.

The native handle inheritance mechanism and the flag used to disable it are
documented by [Microsoft](https://learn.microsoft.com/en-us/windows/win32/api/handleapi/nf-handleapi-sethandleinformation).
The test verifies the socket endpoint in the child, not just its numeric handle,
because a closed handle value can be recycled for a different object.

## Changes

- Clear Windows socket inheritance before listening and on accepted sockets.
- Keep exclusive port ownership: no ReuseAddress workaround.
- Answer health from the worker using an editor-thread snapshot, retaining
  Host/Origin checks. Report main-thread age and compiling/importing state.
- Persist the compilation counter across managed-domain reloads in SessionState.
- Measure compilation deadlines using real elapsed time, including HTTP waits.
  Report unobserved completion explicitly; retain whether a write was applied.
- Add a bounded, read-only MCP wait_for_unity tool. Check project identity on
  each probe and stop immediately on a wrong or unprotected project.
- Treat timeouts as busy/unknown, not proof that the editor is closed.
  Instruct clients to keep Unity open and inspect uncertain writes before retrying.

## Executed checks

- Full Python suite: 294 passed, 4 pre-existing coroutine/mock warnings.
- Targeted suite: 92 passed.
- Ruff and git diff --check passed.
- Complete bridge C# compiled with the existing Smaller Games compiler response
  file and Unity 6000.6.0f1 references; all outputs went to a temporary directory.
- Mono socket probe: the original implementation reproduced the bind failure;
  three protected cycles each rebound successfully with the child still alive.

## Live editor validation: passed

After the user paused the other task, the candidate was installed into
`C:\Smaller Games\Smaller Games` without closing its Unity editor. The package
manifest and Unity-resolved packages-lock both pin the implementation commit above.
Only the project-bound MCP host was restarted. Its endpoint remains
`http://127.0.0.1:8778/mcp`; the Unity bridge moved from 8775 to free port 8785.

All tests below ran in the same Unity 6000.6.0f1 process, PID 21492, started at
2026-09-08 00:09:09.9385475 +02:00. No Unity process was terminated by this repair.

| Check | Observed result |
| --- | --- |
| Script compile/reload 1 | Reconnected automatically; counter 0 -> 1; observed health outage approximately 13.4 seconds |
| Script compile/reload 2 | Reconnected automatically; counter 1 -> 2; observed health outage approximately 12.1 seconds |
| Script compile/reload 3 | Reconnected automatically; counter 2 -> 3; observed health outage approximately 12.1 seconds |
| Five-second main-thread block | Health remained responsive; busiest samples took at most 2.57ms; main-thread age reached 5020ms |
| Bounded MCP wait while blocked | Returned TARGET_PROJECT_BUSY with restartAllowed=false, then READY after recovery |
| Fixture removal | Removed through AssetDatabase.DeleteAsset; its resulting reload also recovered; counter 3 -> 4 |
| Final read through MCP | get_input_system_info succeeded against the assigned project |
| Missing binding, wrong ID/path/token | All rejected with HTTP 403 |
| Untrusted Host or Origin on worker health | Both rejected with HTTP 403 |

The outage measurements run from the first unavailable health probe to the first
ready response, sampled at 200ms when reachable and approximately 1.2 seconds
when unavailable; they are not exact domain reload durations. The editor log
reports domain reloads of 9230ms, 9454ms, 8689ms and 8809ms (cleanup), each followed
by a successful bind on 8785 with no retry failures. MCP sessions survived the
reloads. For cycles 2 and 3, a wait started during the actual outage returned READY
about one second after the observer first saw readiness. The first observer
version did not separately timestamp wait completion.

The temporary assembly existed only under `Assets/GladeKitReloadValidation`.
That folder and its .meta are now absent; no test assembly remains in the project.
No scene, gameplay code or user-authored serialized asset was edited by this test.
Raw sanitized receipts and health observations remain locally under
`Library/GladeKitReloadValidation`. The package/settings backup is private under
`C:\Users\Niklas\Tools\gladekit-mcp-host\state\smaller-games-before-dev1`;
it contains the local access token and must not be published.

This closes the single-editor live reload gate. It is not a long-duration soak,
dual-editor isolation release gate, closed-target test, batch-mode test, or user
acceptance. The stable tag and Tellurian installation remain unchanged.

## Reproduction

PowerShell, from the fork root (each command is one line):

    .\scripts\Test-UnityMonoSockets.ps1 -UnityEditorRoot 'C:\Program Files\Unity\Hub\Editor\6000.6.0f1\Editor'

    .\scripts\Test-UnityBridgeCompile.ps1 -UnityProject 'C:\Smaller Games\Smaller Games' -UnityEditorRoot 'C:\Program Files\Unity\Hub\Editor\6000.6.0f1\Editor'

### Opt-in live test fixture

Coordinate with other tasks first. Keep Unity open. Use only a project already
bound to the intended MCP host, and verify its exact path and process ID. Confirm
`Assets/GladeKitReloadValidation` and the corresponding Library evidence directory
do not already contain user files. The fixture is not included in the UPM package.

Start the observer in a separate terminal before installing the two fixture
templates from `scripts/fixtures` under `Assets/GladeKitReloadValidation`, dropping
their `.txt` suffixes. Trigger Assets > Refresh in the existing editor. For the
second and third cycles, increment only the fixture's Revision constant and run
a new observer before refreshing. Replace the example PID with the verified PID:

    .\mcp-server\.venv\Scripts\python.exe .\scripts\Observe-UnityReload.py --project 'C:\Smaller Games\Smaller Games' --pid 21492 --revision 1

For the busy check, run the observer with `--busy` instead of `--revision 1`, then
write `block` into `Library/GladeKitReloadValidation/command.txt`. This intentionally
blocks only the editor's main thread for five seconds. After the test finishes,
write `cleanup` to that command file: the fixture removes only its own Assets
folder via Unity's AssetDatabase. Wait for the resulting reload and run:

    .\mcp-server\.venv\Scripts\python.exe .\scripts\Verify-UnityBoundMcp.py --project 'C:\Smaller Games\Smaller Games'

Both observers support `--mcp` for a different explicitly selected host endpoint.
They fail on mismatched project identity and never stop/start an editor or replay
a mutation. Retain the generated evidence before a later fresh test run.

## Migration note

If an old inherited listener is still retained by a child, new code cannot
retroactively close the child's copy. A free local bridge port (8785 was checked
for Smaller Games) allows migration without restarting the editor. Its MCP
endpoint can remain 8778; restart only that project-bound MCP host after updating
the package and local binding. The old stable tag and Tellurian are unchanged.
