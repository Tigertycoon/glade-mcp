# Unity reload recovery: 2026-09-08

Candidate: 0.7.24-dev.1 on feature/multi-project-bridge, based on d760325.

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

These checks do not claim a passed live editor reload or dual-project release
gate. Another active task restarted Smaller Games during diagnosis. Installing
the candidate and controlled live reload testing are pending a coordinated pause.
No Unity process was terminated by this repair.

## Reproduction

PowerShell, from the fork root (each command is one line):

    .\scripts\Test-UnityMonoSockets.ps1 -UnityEditorRoot 'C:\Program Files\Unity\Hub\Editor\6000.6.0f1\Editor'

    .\scripts\Test-UnityBridgeCompile.ps1 -UnityProject 'C:\Smaller Games\Smaller Games' -UnityEditorRoot 'C:\Program Files\Unity\Hub\Editor\6000.6.0f1\Editor'

## Migration note

If an old inherited listener is still retained by a child, new code cannot
retroactively close the child's copy. A free local bridge port (8785 was checked
for Smaller Games) allows migration without restarting the editor. Its MCP
endpoint can remain 8778; restart only that project-bound MCP host after updating
the package and local binding. The old stable tag and Tellurian are unchanged.
