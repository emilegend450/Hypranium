# W3 - wiring: every consumer of the runtime dir and session env

- Date: 2026-12-22
- Repo: /home/emiligend450/hypranium, branch main, HEAD 85cce8d
- Read first: docs/PRD.md (§6 nested desktop, §8 indicator, §9 safety)
- Method: read src/hypranium/{session,safety,browser,shots,screenshot,record,indicator,background,a11y,dbuswire,cli,verbs,cli_state,hyprctl,events,wire,server}.py and the tests that cover them; cross-checked the isolation pattern against `~/.cache/wayland-computer-use-mcp/src/wayland_computer_use_mcp/portal/virtual.py`. No Hyprland is installed here, so anything that needs a real compositor is marked UNVERIFIED.
- Test run (`TMPDIR=/dev/shm uv run pytest -q`): **2684 passed, 6 skipped, 20 deselected in 20.53s**. Skips: registry publish (M6), 4 Lua-interpreter tests, 1 ImageMagick test.

## 1. The swap itself

`session.NestedSession.start()` (session.py:251-271) creates a private
runtime dir, starts a private dbus-daemon and Hyprland inside it, then
`_enter_env()` (session.py:391-403) saves the six session variables
(`XDG_RUNTIME_DIR`, `HYPRLAND_INSTANCE_SIGNATURE`, `WAYLAND_DISPLAY`,
`DBUS_SESSION_BUS_ADDRESS`, `AT_SPI_BUS_ADDRESS`, `DISPLAY`; `_SESSION_VARS`,
session.py:137-144) and points the process at the nested desktop.
`_leave_env()` (session.py:405-411) restores exactly those six, and `stop()`
(session.py:487-508) tears down compositor + bus, kills helpers bound to the
dir, unmounts the document portal, removes the dir, and only then restores the
environment.

`host_runtime_dir()` (session.py:76-86) returns the saved host
`XDG_RUNTIME_DIR` while a nested session is entered (falling back to
`/run/user/<uid>` when the host had none), and the current dir otherwise.

Assessment: the save/restore set is complete for what `_enter_env` changes
(nothing else is mutated), it runs on the exception path of `start()`
(session.py:269-271), and the ordering inside `stop()` is right. The defect is
not the save/restore mechanics but *where* `stop()` is called from while the
server keeps serving (finding C1).

## 2. Per-consumer table

| Consumer | Which dir it resolves | Live | Nested | Evidence |
|---|---|---|---|---|
| session.py - the swap | private mkdtemp under `tempfile.gettempdir()`, 0700, `.pid` marker | n/a | owner of the swap | session.py:251-271, 628-664 |
| session.host_runtime_dir | saved host `XDG_RUNTIME_DIR` (or `/run/user/uid`) | current dir | host dir | session.py:76-86; test_nested.py:496-502 |
| safety.py - beacon | `host_runtime_dir()/hypranium/beacon.json` | host | **host** (survives teardown, reachable by `hypranium stop`) | safety.py:46-51; test_safety.py:72-85 |
| browser.py - bridge socket | `host_runtime_dir()/hypranium/browser.sock` (+ slots) | host | **host** (the human's Chrome runs there) | browser.py:100-107; test_browser.py:508 |
| shots.py - shot transforms | memory only; CLI persists via cli_state | ok | ok (per instance) | shots.py:44-52, 488-541; cli_state.py:54-62 |
| screenshot.py - captures | no disk state (bytes to caller) | ok | ok | screenshot.py:98-107 |
| record.py - recordings | `XDG_RUNTIME_DIR/hypranium/recordings` | host | **nested dir: deleted at teardown** (documented; pass `path` to keep) | record.py:44-48; server.py:600-608; docs/LIVE_TEST_CHECKLIST.md:166-168 |
| indicator.py - state.json | `XDG_RUNTIME_DIR/hypranium/state.json` | host | never written (early return), so path is moot | indicator.py:50-62; test_indicator.py:56-70 |
| background.py | no runtime state | n/a | n/a | background.py |
| a11y.py - AT-SPI | no direct dir; asks the session bus for `org.a11y.Bus`, keeps a Bus while reachable | host bus | private bus (`AT_SPI_BUS_ADDRESS` popped, `DBUS_SESSION_BUS_ADDRESS` swapped) | a11y.py:210-217, 385-406; session.py:323-339, 391-403 |
| dbuswire.py | no dir; connection cache keyed by bus address | ok | ok | dbuswire.py:520-531 |
| cli.py - `stop` | `safety.state_path()` (host) | host | correct only when run from the host | cli.py:592-637 |
| cli.py - `doctor`, `replay --execute` | `ensure_session_env()` -> nested by default | host | targets nested | cli.py:84-90, 1070-1078 |
| verbs.py - acting lock | `XDG_RUNTIME_DIR/hypranium/cli.lock` | host | **nested dir** (host `stop` cannot see it) | verbs.py:537-540; cli.py:640-658 |
| server.py - capture files | `XDG_RUNTIME_DIR/hypranium/shot-*` | host | **nested dir: deleted at teardown, after the path is printed** | server.py:318-322, 400-417; verbs.py:575-577, 744-760 |
| cli_state.py - marks/owned/seat | `XDG_RUNTIME_DIR/hypranium/cli-state-<instance>.json` | host | nested dir, per instance (consistent with a throwaway desktop) | cli_state.py:43-77 |
| hyprctl.py / events.py / wire.py - the target | current `XDG_RUNTIME_DIR` + `HYPRLAND_INSTANCE_SIGNATURE` / `WAYLAND_DISPLAY` | host | **nested instance** (by design) | hyprctl.py:90-102; events.py:84-89; wire.py:173-178 |

Verdict per table: every consumer that must outlive the nested session
(beacon, browser socket) uses `host_runtime_dir()`; the target-facing
consumers correctly use the swapped env; the two problem rows are capture
files and the act lock, plus the resize path below.

## 3. Findings

### Critical

**C1 - A failed `desktop_resize` restores the host environment while the MCP
server keeps serving, so the next tool acts on the human's desktop.**
`NestedSession.resize()` stops the compositor, tries to restart it, and on any
failure calls `self.stop()` (session.py:413-446, specifically 443-445).
`stop()` ends with `_leave_env()` (session.py:405-411, 505), putting the host's
`XDG_RUNTIME_DIR`, `HYPRLAND_INSTANCE_SIGNATURE` and `WAYLAND_DISPLAY` back in
`os.environ`. The server does not exit: `_one_at_a_time` turns the exception
into a ToolError and keeps running (server.py:6285-6328), and only
`desktop_resize`/`session_status` ever call `require_nested()`
(server.py:4781). Every other tool (pointer, keyboard, hypr, screenshot,
wait_for, ...) then resolves `hyprctl`/`wire`/`grim` against the host
instance (hyprctl.py:90-102, events.py:84-89, wire.py:173-178), violating
PRD §6 ("the host pointer/focus are never involved").
Why it matters: this fails **open** - the agent's next click can land on the
human's screen - where a crashed nested compositor fails closed (env stays
nested, calls error). Trigger is rare (restart failure or a monitor rule that
did not take, after all windows are closed) but reachable through a normal
tool call.
Suggested fix: do not restore the host env from the resize failure path. Give
`stop()` a `keep_env=True` option (or tear down compositor+bus+dir directly)
and set a `broken` flag that `hyprctl`-facing tool entry points refuse on, or
immediately retry `start()` and only then give up. If the server cannot keep a
nested desktop, it should terminate rather than silently target the host.

### Important

**I1 - CLI file-mode captures are written under the nested runtime dir and
deleted when the verb exits, so the printed path is dead.**
`verbs.run` forces `HYPRANIUM_SCREENSHOT_MODE=file` for every shell verb
(verbs.py:575-577). `server._package` saves the capture under
`server._runtime_dir()` = `$XDG_RUNTIME_DIR/hypranium/shot-*`
(server.py:318-322, 408-412). In the default nested mode, the verb's own
`NestedSession` is torn down at process exit (`atexit.register(stop_nested)`,
session.py:532), and `_cleanup_runtime` removes the whole runtime dir
(session.py:667-677, 496-503). The path that `emit()` prints
(verbs.py:744-760) therefore points at nothing as soon as the command returns;
`--out` is the only way to keep a CLI capture. The MCP server is unaffected
while it runs.
Suggested fix: have `server._runtime_dir()` use `session.host_runtime_dir()`
for captures (they are transport, not session-private state), or move the
capture to the host dir in `verbs.run` before returning. Add a test that a
nested CLI capture still exists after the session stops.

### Minor

**M1 - indicator.state_path() bypasses host_runtime_dir().**
indicator.py:50-51 reads `XDG_RUNTIME_DIR` directly. Today nothing can write
it from a nested process (`update()` returns early when
`session.mode() == "nested"`, indicator.py:61-62, covered by
test_indicator.py:56-70), so this is latent, not live. Any future caller
(`stop()` with `_enabled` forced, a test helper, a new verb) would write the
nested dir. Fix: resolve through `session.host_runtime_dir()` for consistency
with safety.py/browser.py.

**M2 - The acting-verb lock lives in the nested runtime dir, so a host
`hypranium stop` cannot see a nested verb's lock.**
verbs.py:537-540 uses `XDG_RUNTIME_DIR` after `ensure_session_env()` swapped
it (verbs.py:585, 593). `cli.stop()` reads the lock to find a running verb
(cli.py:605-616, 640-658) from the host, where the path is the host dir. The
beacon still covers the case where no server owns it, but when a host server
owns the beacon a nested verb is only reachable by `pkill`. Fix: keep the lock
in `host_runtime_dir()`, or accept and document that only the beacon spans the
boundary.

**M3 - `safety.init()` overwrites a live server's beacon in the same runtime
dir.**
safety.py:89-95 writes unconditionally; `verbs._take_beacon` deliberately
does not (cli.py:918-932), and `shutdown()` only deletes the file when the pid
matches (safety.py:124-131). Two MCP servers on one host desktop leave the
first invisible and un-stoppable through the beacon. Fix: reuse
`_take_beacon`'s liveness check in `init()`, or make the beacon a per-pid
directory/file.

**M4 - `_cleanup_runtime()` reports success even when removal failed.**
session.py:676-677 `shutil.rmtree(..., ignore_errors=True); return True`. A
permission-denied leftover is reported as removed and `runtime_dir` is set to
None (session.py:496-503), so nothing retries. Fix: `rmtree` without
`ignore_errors` in a try, or check `runtime.exists()` before returning.

**M5 - The nested compositor's crash reports and logs go into the owner's
shared cache.**
`_sandbox_env()` keeps `XDG_CACHE_HOME` (session.py:323-339); Hyprland writes
crash reports to `$XDG_CACHE_HOME/hyprland` (hyprwm/Hyprland
docs/ISSUE_GUIDELINES.md, src/debug/crash/CrashReporter.cpp). Teardown cleans
only the runtime dir. Fix: point `XDG_CACHE_HOME` at the nested runtime dir
(HOME stays shared, as the PRD wants).

**M6 - A process already inside the nested desktop cannot find the host
runtime dir, so it re-nests or misses the outer server.**
`host_runtime_dir()` only knows the swap performed by *its own* process
(session.py:76-86); the nested env carries no marker. `hypranium` run in a
terminal inside the nested desktop starts another nested desktop
(session.py:109-116, 521-536) instead of adopting the one it is in, and
`hypranium stop` there reads the nested beacon, not the server's. Fix: export
a marker (e.g. the host runtime path and instance) into the nested env and
adopt-or-refuse on it.

**M7 - Stale cleanup's liveness check is PID-namespace relative.**
cleanup_stale (session.py:639-664) trusts `/proc/<pid>` of its own namespace.
If hypranium runs in a container with a shared /tmp but its own PID namespace,
a host-side cleanup can see the marker pid as dead (or as an unrelated
process) and delete a live session's dir, or keep a dead one forever. Within
one namespace it is safe (test_nested.py:446-476). Fix: also record the
process start time from `/proc/<pid>/stat` and the boot id, or skip cleanup
when a namespace mismatch is detected. UNVERIFIED outside the single-namespace case.

**M8 - Nested apps keep the host's `XDG_CURRENT_DESKTOP`/`XDG_SESSION_TYPE`.**
`_enter_env` does not set them (session.py:391-403), so an app launched in the
nested desktop believes it is on the host DE (e.g. GNOME), which drives portal
and toolkit selection. No hypranium module reads them (grep: none), so this
affects launched apps only. Fix: set `XDG_CURRENT_DESKTOP=Hyprland`,
`XDG_SESSION_TYPE=wayland`, `XDG_SESSION_DESKTOP=Hyprland` in the nested env
(and include them in the saved set).

## 4. Cross-check against the reference

`~/.cache/wayland-computer-use-mcp/.../portal/virtual.py` uses the same
pattern: mkdtemp runtime dir with a pid marker, private dbus-daemon,
compositor in its own process group, doc-portal unmount, `/proc` scan for
processes whose environ/cmdline names the dir, and stale cleanup by pid
liveness. Hypranium adds what the reference lacks: instance-keyed CLI state,
the explicit `host_runtime_dir()`, and mount-safe deletion (it refuses to
delete through a mount it could not unmount; the reference always rmtree's).

One structural difference explains C1: the reference never mutates the
process's `os.environ` (it passes an env to the compositor and tracks a
SessionContext), so ending its virtual session cannot re-point the caller at
the host. Hypranium's global swap does, and only `stop()`'s normal-exit use
keeps that safe.

## 5. Not verified

- Everything requiring a real Hyprland instance (no Hyprland on this machine):
  that the nested compositor actually sets `WAYLAND_DISPLAY` for its children,
  that a restarted output reports the new size, and the exact runtime
  behavior of `hyprctl` after a dead instance.
- M7's container/PID-namespace scenario (reasoned from code, not reproduced).
- Whether a second MCP server in one runtime dir is a deployment anyone uses
  (M3); the code permits it.

counts: 2684 passed, 6 skipped, 20 deselected (`TMPDIR=/dev/shm uv run pytest -q`, 20.53s)
top 3: C1 failed resize restores host env mid-serve (fails open); I1 nested CLI capture paths are deleted at exit; M1/M2/M3 host-vs-nested dir bypasses in indicator, verb lock and beacon
verdict: the isolation wiring is sound at rest and well tested, but C1 breaks PRD §6 after a failed resize, so fix that before trusting nested mode in a long-lived server
