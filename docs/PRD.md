# PRD - Hypranium

- Date: 2026-12-21
- Owner: Emilio (emilegend450)
- Checkout: `~/hypranium` (private: github.com/emilegend450/Hypranium)
- Build session: OpenCode - main session is the orchestrator (see §11)
- Status: draft, approved decisions from the brainstorm are baked in; naming and indicator details are proposals to refine in M1

## 1. End goal

One repository that gives an AI agent deskwright-grade depth on Hyprland: semantic UI control, OCR, guarded actions, a nested agent-owned Hyprland desktop, browser control and recording - without GNOME, without portals, without a compositor plugin, and without stealing the human's focus.

Success looks like: from an MCP client on a stock Hyprland session, an agent can open an app on its own hidden workspace or nested desktop, read the UI by name, press a control, type, verify the result, and leave the human's cursor, focus and workspace untouched. When the agent attaches to the live desktop, the bar says so.

## 2. Lineage and licenses

| Source | License | Use |
|---|---|---|
| IlyasKhallouki/hypruse | MIT | **Base repo.** Architecture, IPC abstraction, input, AT-SPI, background mode, trust layers, journal |
| tristanmuzzu/deskwright | Apache-2.0 | **Feature/design source.** Semantic interaction, OCR, browser, nested desktop, handoff (v2) |
| Niklas-Ehrenfried/wayland_computer_use_mcp | MIT | Nested/blackbox isolation reference |
| connorhet/hypruse fork | MIT | Browser bridge, Electron support, benchmark suite (cherry-pick) |
| joaoptpsa/hypruse fork | MIT | Disabled-file kill switch |
| artyom08-dev/hypruse fork | MIT | Animated overlay |
| berker-z/hyprhands | MIT | Design reference only |

Rule: keep Apache-2.0 notices on ported deskwright files. New repo license: MIT.

## 3. Base architecture (from hypruse - keep this shape)

- Python 3.11+, `uv`, MCP SDK (FastMCP), pytest.
- Module map stays: `hyprctl.py` (all Hyprland IPC + both config dialects), `events.py` (socket2), `wire.py` (virtual pointer), `input.py` (wtype), `screenshot.py` (grim), `shots.py` (transforms), `a11y.py` (AT-SPI), `dbuswire.py`, `background.py`, `keymap.py`, `trust.py`, `journal.py`, `clipboard.py`, `session.py`, `safety.py`, `server.py` (tools), `verbs.py` (CLI).
- `server.py` validates and narrates; leaf modules stay importable and testable without MCP.
- **Coordinate contract:** Hyprland global logical coordinates everywhere; captures return `geometry` + `scale`; shot ids carry their transform.
- Both config managers (hyprlang and Lua) keep working through `hyprctl.py`.

## 4. V1 scope

Must:
- Base parity with hypruse (all existing tools, guards, journal, dry-run, replay).
- Nested second desktop (§6).
- OCR + semantic guards (§5.1, §5.2).
- Browser tools (§5.3).
- Screencast + frames (§5.4).
- File chooser + misc tools (§5.5).
- Live-desktop activity indicator in the top bar (§8).

Later (v2): human handoff to phone, deeper compositor plugin integration if ever needed.

Non-goals: GNOME support, X11, portal dependency, captcha solving, credential harvesting, detection evasion.

## 5. Features ported from deskwright

### 5.1 OCR - `text_find`
- Desk.: `find_text` (OCR, ~0.3 s/window, returns coordinates).
- Port: Tesseract (8-thread, fast model) over a grim capture; return screen coordinates plus the shot id they map to. Used when AT-SPI exposes nothing (Chrome, Electron, Qt, canvas apps).
- hypruse has `zoom` already; OCR feeds the coarse-to-fine zoom loop.

### 5.2 Semantic guards
- Desk.: `expect_name` / `expect_role` on presses, modal-dialog guards, exact read-back completion checks, password-field refusal.
- Port into `a11y.py` + `trust.py`: every acting element call takes an expected identity, verifies it live, refuses on mismatch, and reports the resulting state. Password fields are never read back.

### 5.3 Browser tools
- Desk.: `agent_browser` (shared signed-in Chrome profile, account chooser), `browser_devtools` (CDP: targets, eval, console, capture, navigate).
- Port: cherry-pick connorhet's browser-bridge commits first (native messaging host + MCP browser tool), then add a `browser_eval`-style CDP tool. Chromium/Electron launches get `--force-renderer-accessibility`.

### 5.4 Screencast + frames
- Desk.: `screencast`, `frames` (per-frame delta series).
- Port: `wf-recorder` capture on Hyprland; frame extraction + delta via ffmpeg/Pillow.

### 5.5 File chooser + misc
- `choose_file`: fill and confirm an open file dialog via AT-SPI; never answer "replace file?".
- `region_changed`: wait for pixels to change (grim diff).
- `assert_state`: pass/fail with evidence.
- `window_layout`: read-only layout report (no close).
- Pull the `disabled-file` kill switch from joaoptpsa and the overlay from artyom08-dev if it fits.

### 5.6 Nested-desktop extras
- `desktop_resize`, `session_status` (mode, compositor, target, managed apps).

## 6. Nested second desktop

Decisions: **share HOME, private bus**; hidden by default, watchable with a flag.

- Mode flag: `HYPRANIUM_SESSION=nested | nested-window | live` (nested default for agent work; live when explicitly attached to the human's desktop).
- Nested session gets: private `XDG_RUNTIME_DIR`, private session `dbus-daemon`, private AT-SPI bus, and its own nested Hyprland. HOME is shared so the agent can open your real documents.
- Both nested modes draw the desktop in a window of the host Wayland session: a compositor needs an allocator, the headless backend has none without a DRM device, and the host Wayland connection provides one. The nested config targets aquamarine's Wayland output (`WAYLAND-1`) only; any other output is the host's own display, and the session refuses to drive it.
- Launch modes:
  - `nested` (default): hidden. The host window is moved to the special workspace `special:hypranium-nested` (which no monitor shows) as soon as it appears, with `render_unfocused` set so the host keeps presenting it: a parked window gets no frame callbacks, and the nested compositor stalls once its buffers run out (captures hang, apps freeze). The focus that mapping stole is given back; the host's cursor and workspace are never touched.
  - `nested-window`: the same nested compositor, its window left visible so you can watch it (Playwright-style).
- Implementation reference: **read Niklas-Ehrenfried/wayland_computer_use_mcp's README and source before M2** - it implements the private runtime dir + dbus-daemon + AT-SPI bus + nested compositor part in modes `auto`, `--virtual` and `--virtual-window`. On Hyprland the nested compositor is Hyprland itself, launched as a Wayland client of the host.
- Every agent action inside the nested session stays inside it - the host pointer/focus are never involved.
- `desktop_resize` restarts the nested output at a new resolution and re-parks the restarted host window in hidden mode (refused while windows are open, like deskwright).
- Early test path: Hyprland can run nested inside the current GNOME session, so this milestone is testable before the session switch (needs the hyprland package installed).

_Wording refined after 2f21d65: open for owner review._

## 7. Tool surface (proposal - refine in M1)

Fresh names, consistent `<domain>_<verb>` scheme, chosen for a vision-language model: predictable, short, no cleverness. Inspired by both repos.

| New name | Replaces | Purpose |
|---|---|---|
| `desktop_state` | hypruse `desktop` | Windows, workspaces, monitors, focus, cursor |
| `screen_shot` | `screenshot` | Capture monitor/window/region with geometry+scale |
| `screen_zoom` | `zoom` | Native-resolution crop |
| `text_find` | deskwright `find_text` | OCR locate text |
| `ui_tree` | `ui` | Accessibility tree of a window |
| `ui_find` | deskwright `ui_find` | Search elements by name/role |
| `ui_act` | `ui_action` | Invoke action / set text / focus (guarded) |
| `ui_read` | `ui_read_text` | Read a widget's value |
| `ui_wait` | `wait_for` | Wait for element state |
| `pointer_act` | `pointer` | move / click / drag / scroll |
| `key_act` | `keyboard` | type / keys |
| `window_act` | hypruse `hypr` (window verbs) | focus / move / resize / minimize / close |
| `workspace_act` | hypruse `hypr` (workspace verbs) | switch / move window / rename |
| `app_launch` | `launch` | Launch by desktop id, await window |
| `clipboard_io` | `clipboard` | Read/write |
| `browser_act` | deskwright `agent_browser` | Browser navigation/control |
| `browser_eval` | deskwright `browser_devtools` | CDP eval/console/capture |
| `screen_record` | deskwright `screencast` | Start/stop recording |
| `frame_diff` | deskwright `frames` | Frame delta series |
| `file_picker` | deskwright `choose_file` | Fill a file dialog |
| `desktop_resize` | deskwright `desktop_resize` | Resize nested output |
| `health_check` | hypruse `doctor` | Diagnostics |

Keep hypruse's CLI verbs and their exit-code contract.

## 8. Activity indicator (live desktop only)

- The server writes state to `$XDG_RUNTIME_DIR/hypranium/state.json`:
  `{"mode": "live|nested", "state": "idle|observing|controlling|waiting", "tool": "...", "pid": 1234, "since": "..."}`
  (`pid` is the server's, so the bar can hide a state a dead server left behind)
- Waybar custom module (`custom/hypranium`) reads it: hidden when idle; blue dot + `ULTRA` when observing; orange when controlling; amber when waiting on the human.
- Nested sessions write no indicator - the human isn't looking at them.
- Optional layer-shell pill later if a bar module is not visible enough.

## 9. Safety model

- Keep all hypruse trust layers: `HYPRANIUM_*` names (`READONLY`, `CONFINE`, `AUTH_GUARD`, `STRICT`, `MARK`, `JOURNAL`, `DRYRUN`), with the old `HYPRUSE_*` names accepted as a fallback, beacon + kill switch, seat guard.
- Keep deskwright's guarded-action semantics (§5.2).
- Background guarantee: agent work happens on agent workspaces or the nested desktop; the human's focus/cursor/workspace are asserted unchanged before and after.
- Panic stop stays a single keybind.

## 10. Testing without a Hyprland session

- Unit tests: pure functions, wire parsers/encoders, Lua builders, `hyprctl` state trimming against fixtures (hypruse's existing tiers).
- Fake IPC harness for the command/socket2 sockets (extend hypruse's conftest).
- AT-SPI tests can run live against the current GNOME accessibility bus today.
- Nested Hyprland can run inside the current GNOME session for integration tests (Intel i915 render node available) once hyprland is installed.
- Live seat-safe tests (`pytest -m e2e`) after the migration.
- Every ported feature ships with a unit test or assert-based self-check. Nothing is "done" because it compiles.

## 11. Build workflow (orchestration)

The main session is the orchestrator. It plans, delegates and redirects. It rarely writes code itself.

1. **Implementer subagent** gets one segment of work and writes the code.
2. When it reports back, the orchestrator launches a **read-only reviewer** subagent. The reviewer is told only the path where the code was written and the end goal of that code - not the implementer's reasoning. It hunts bugs and logic errors.
3. The reviewer returns findings. The orchestrator launches a **fixer subagent** to address all of them.
4. Loop 2-3 until the reviewer comes back clean.
5. After all code is written, a few subagents do a **full project sweep**: logic works, modules connect, tests pass, nothing orphaned.
6. Hard limit: **10 subagents total** for the whole build. Budget them before starting (e.g. 4 implementers, 3 reviewers, 2 fixers, 1 sweep) and reuse sessions where possible.

In this harness: reviewer = `subagent(agent="explore")` (read-only); implementer/fixer/sweep = `subagent(agent="general")`. Every subagent prompt is self-contained: repo path, task, constraints, how to verify. The orchestrator keeps the PRD as the source of truth.

## 12. Milestones

| # | Milestone | Done when |
|---|---|---|
| M0 | Scaffold | Repo created, README + this PRD, hypruse source imported, license notices, `uv sync` works |
| M1 | Foundation | Modules restructured, tool registry with new names, indicator state file + Waybar module, hypruse unit tests pass |
| M2 | Nested desktop | Nested Hyprland launches hidden/visible with private bus + runtime dir, resize works, agent actions stay inside |
| M3 | Semantic + OCR | Guarded element actions, OCR `text_find`, wait/assert helpers, tests |
| M4 | Browser | Browser bridge cherry-picked, CDP eval tool, accessibility flags |
| M5 | Record + frames + file chooser + misc | wf-recorder capture, frame diffs, file dialog filling, region_changed |
| M6 | Sweep | Full review loop clean, docs, packaging, MCP registration, live-test checklist for after the Hyprland switch |

## 13. Risks and open decisions

- hypruse targets newer Hyprland than Ubuntu's 0.53.3; the dialect abstraction must keep both paths green.
- Nested Hyprland inside GNOME is the early test path - verify aquamarine's nested backend on Intel i915 before relying on it.
- AT-SPI bus management inside the nested session (start registry before apps).
- No live Hyprland session until migration: compositor behavior bugs will surface later. Keep every tool's failure messages honest.
- Apache-2.0 notice hygiene for deskwright-derived files.
- 10-subagent budget is tight for this scope - the orchestrator must plan before spawning.

## 14. References

- https://github.com/IlyasKhallouki/hypruse
- https://github.com/tristanmuzzu/deskwright
- https://github.com/Niklas-Ehrenfried/wayland_computer_use_mcp
- https://github.com/connorhet/hypruse
- https://github.com/joaoptpsa/hypruse
- https://github.com/artyom08-dev/hypruse
- https://github.com/berker-z/hyprhands
- https://wiki.hypr.land
