# PRD - Hypranium

- Date: 2026-12-24
- Status: implemented (v0.1.0); live testing in progress on Hyprland 0.53.3 (hyprlang)
- Purpose: product and design reference for the Hypranium MCP server and CLI

## 1. End goal

One repository that gives an AI agent deep control of a Hyprland desktop:
semantic UI control, OCR, guarded actions, a nested agent-owned Hyprland
desktop, browser control and recording - without GNOME, without portals,
without a compositor plugin, and without stealing the human's focus.

Success looks like: from an MCP client on a stock Hyprland session, an agent
can open an app on its own hidden workspace or nested desktop, read the UI by
name, press a control, type, verify the result, and leave the human's cursor,
focus and workspace untouched. When the agent attaches to the live desktop,
the bar says so.

## 2. Lineage and licenses

| Source | License | Relationship |
|---|---|---|
| [IlyasKhallouki/hypruse](https://github.com/IlyasKhallouki/hypruse) | MIT | **Base project** (0.17.0): architecture, IPC abstraction, input, AT-SPI, background mode, trust layers, journal |
| [tristanmuzzu/deskwright](https://github.com/tristanmuzzu/deskwright) | Apache-2.0 | **Ports:** OCR (`ocr.py`), CDP client (`cdp.py`), frame analysis (`record.py`); design reference for semantic interaction, browser tools and nested desktop |
| [Niklas-Ehrenfried/wayland_computer_use_mcp](https://github.com/Niklas-Ehrenfried/wayland_computer_use_mcp) | MIT | Nested/blackbox isolation reference (private runtime dir, session bus, AT-SPI bus) |
| [connorhet/hypruse](https://github.com/connorhet/hypruse) | MIT | Browser bridge and Chromium/Electron detection ported from this fork |
| [nyrda/hyprmasq](https://github.com/nyrda/hyprmasq) | MIT | Reference for shot ids with server-held transforms and moved-target thresholds |
| [joaoptpsa/hypruse](https://github.com/joaoptpsa/hypruse) | MIT | Design reference (disabled-file kill switch; not adopted) |
| [artyom08-dev/hypruse](https://github.com/artyom08-dev/hypruse) | MIT | Design reference (animated overlay; not adopted) |
| [berker-z/hyprhands](https://github.com/berker-z/hyprhands) | MIT | Design reference (per-app memory, route ladder) |

Rule: keep Apache-2.0 and MIT notices on ported files
([THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md)). Hypranium's own
license is MIT.

## 3. Base architecture (from hypruse)

- Python 3.11+, `uv`, MCP SDK, pytest.
- Module map: `hyprctl.py` (all Hyprland IPC and both config dialects),
  `events.py` (socket2), `wire.py` (virtual pointer/keyboard), `input.py`
  (wtype), `screenshot.py` (grim), `shots.py` (transforms), `a11y.py`
  (AT-SPI), `dbuswire.py`, `background.py`, `keymap.py`, `trust.py`,
  `journal.py`, `clipboard.py`, `session.py`, `safety.py`, `server.py`
  (MCP tools), `verbs.py` (CLI), plus `ocr.py`, `cdp.py`, `browser.py`,
  `chromium.py` and `record.py` for the added features.
- `server.py` validates and narrates; leaf modules stay importable and
  testable without MCP.
- **Coordinate contract:** Hyprland global logical coordinates everywhere;
  captures return `geometry` + `scale`; shot ids carry their transform.
- Both config managers (hyprlang and Lua) keep working through
  `hyprctl.py` and `session.py`; the Lua config path is selected on
  Hyprland 0.57+ and is covered by unit tests.

## 4. V1 scope

Delivered in 0.1.0:

- Base parity with hypruse (existing tools, guards, journal, dry-run, replay).
- Nested second desktop (§6).
- OCR and semantic guards (§5.1, §5.2).
- Browser tools (§5.3).
- Screencast and frames (§5.4).
- File chooser and misc tools (§5.5).
- Live-desktop activity indicator in the top bar (§8).

## 5. Features added or ported

### 5.1 OCR - `text_find`

Tesseract over a grim capture; returns global logical coordinates with the
shot id they map to. Used when AT-SPI exposes nothing (Chrome, Electron, Qt,
canvas apps). OCR feeds the coarse-to-fine zoom loop.

### 5.2 Semantic guards

`ui_find`, guarded `ui_act`/`click_ui` and `assert_state`: acting calls can
carry an expected identity that is verified live, mismatch refuses, and
password fields are never read back.

### 5.3 Browser tools

`browser_act` drives the hypruse-browser extension bridge (native messaging
host plus MCP browser tool); `browser_eval` adds a CDP client for targets,
eval, console, capture and navigation. Chromium/Electron launches get
`ACCESSIBILITY_ENABLED=1` and `--force-renderer-accessibility`.

### 5.4 Screencast and frames

`screen_record` captures with `wf-recorder`; `frame_diff` extracts frames
and reports motion/duplicate analysis plus a contact sheet via ffmpeg and
Pillow.

### 5.5 File chooser and misc

`file_picker` fills and confirms an open file dialog via AT-SPI and never
answers a "replace file?" prompt. `region_changed` waits for pixels to
change. `assert_state` passes/fails with evidence. `window_layout` is a
read-only layout report. `window_layout`, `region_changed`, `frame_diff` and
`file_picker` are also CLI verbs.

### 5.6 Nested-desktop extras

`desktop_resize` restarts the nested output at a new size (hidden mode only;
refused while windows are open), and `session_status` reports mode,
compositor target and managed apps.

## 6. Nested second desktop

Decisions: **share HOME, private bus**; hidden by default, watchable with a
flag.

- Mode flag: `HYPRANIUM_SESSION=nested | nested-window | live` (`nested` is
  the default for agent work; `live` attaches explicitly to the human's
  desktop).
- Nested session gets: private `XDG_RUNTIME_DIR`, private session
  `dbus-daemon`, private AT-SPI bus, and its own nested Hyprland. HOME and
  `XDG_CONFIG_HOME` are shared so the agent can use the user's real files
  and app config.
- Both nested modes draw the desktop in a window of the host Wayland
  session: a compositor needs an allocator. The nested config targets
  aquamarine's Wayland output (`WAYLAND-1`) only; any other output is the
  host's own display, and the session refuses to drive it.
- Launch modes:
  - `nested` (default): hidden. The host window is moved to the special
    workspace `special:hypranium-nested` (which no monitor shows) as soon as
    it appears, with `render_unfocused` set so the host keeps presenting it:
    a parked window gets no frame callbacks, and the nested compositor stalls
    once its buffers run out (captures hang, apps freeze). The focus that
    mapping stole is given back; the host's cursor and workspace are never
    touched.
  - `nested-window`: the same nested compositor, its window left visible so
    you can watch it. `desktop_resize` is refused here because the output
    follows the host window.
- Implementation reference: Niklas-Ehrenfried/wayland_computer_use_mcp's
  private runtime dir + dbus-daemon + AT-SPI bus + nested compositor
  pattern. On Hyprland the nested compositor is Hyprland itself, launched as
  a Wayland client of the host.
- Every agent action inside the nested session stays inside it - the host
  pointer/focus are never involved.
- `desktop_resize` restarts the nested output at a new resolution and
  re-parks the restarted host window in hidden mode.
- Live tests on Hyprland 0.53.3 passed for start/stop/resize in hidden and
  `nested-window` modes with the host focus, workspace and cursor unchanged.

## 7. Tool surface

Fresh names, consistent `<domain>_<verb>` scheme, chosen for a
vision-language model: predictable, short, no cleverness. Inspired by the
upstream projects. The registry is in `server.py`; the exact mapping to CLI
verbs is in [TOOL_SURFACE.md](TOOL_SURFACE.md).

| MCP tool | CLI verb | Purpose |
|---|---|---|
| `desktop_state` | `desktop` | Windows, workspaces, monitors, focus, cursor |
| `window_layout` | `window_layout` | Read-only layout report (rects, overlaps, off-screen) |
| `screen_shot` | `screenshot` | Capture monitor/window/region with geometry+scale |
| `screen_zoom` | `zoom` | Native-resolution crop |
| `region_changed` | `region_changed` | Wait for a screen region to change |
| `frame_diff` | `frame_diff` | Frame delta/duplicate analysis and contact sheet |
| `text_find` | `text_find` | OCR locate text |
| `ui_tree` | `ui` | Accessibility tree of a window |
| `ui_find` | `ui_find` | Search elements by name/role |
| `ui_act` | `click_ui` | Act on a control by name/mark (guarded) |
| `ui_wait` | `wait_for` | Wait for element or compositor state |
| `assert_state` | `assert_state` | Pass/fail with evidence |
| `marks` | `marks` | Numbered annotated screenshot |
| `binds` | `binds` | List compositor keybinds |
| `pointer_act` | `pointer` | Move / click / drag / scroll |
| `key_act` | `keyboard` | Type / keys |
| `window_act` | `hypr` | Focus, move, resize, minimize, close |
| `workspace_act` | `hypr` | Switch, move window, rename |
| `app_launch` | `launch` | Launch by desktop id/command, await window |
| `use_bind` | `use_bind` | Run a compositor keybind |
| `sequence` | `sequence` | Click/type/enter micro-plan in one call |
| `clipboard_io` | `clipboard` | Read/write clipboard (opt-in) |
| `browser_act` | - | Browser navigation/control through the extension bridge |
| `browser_eval` | - | CDP eval/console/capture/navigate |
| `screen_record` | - | Start/stop recording |
| `file_picker` | `file_picker` | Fill a file dialog |
| `desktop_resize` | - | Resize the hidden nested output |
| `session_status` | - | Which desktop this session is and what it manages |
| `health_check` | `doctor` | Diagnostics |

`ui_read` has no separate tool: `ui_tree` returns each element's value and
`click_ui --value/--text` sets one. `marks`, `binds`, `use_bind`,
`sequence` come from the hypruse base; `window_layout`, `region_changed`,
`assert_state` and `session_status` extend it for Hypranium.

## 8. Activity indicator (live desktop only)

- The server writes state to `$XDG_RUNTIME_DIR/hypranium/state.json`:
  `{"mode": "live|nested", "state": "idle|observing|controlling|waiting", "tool": "...", "pid": 1234, "since": "..."}`
  (`pid` is the server's, so the bar can hide a state a dead server left
  behind)
- Waybar custom module (`custom/hypranium`) reads it: empty when idle;
  `● ULTRA` blue when observing; orange when controlling; amber when waiting.
- Nested sessions write no indicator - the human isn't looking at them.
- `$XDG_RUNTIME_DIR/hypranium/beacon.json` backs the kill switch
  (`waybar/hypranium-beacon.sh` and `hypranium stop`).

## 9. Safety model

- All hypruse trust layers: `HYPRANIUM_*` names (`READONLY`, `CONFINE`,
  `AUTH_GUARD`, `STRICT`, `MARK`, `JOURNAL`, `DRYRUN`, `BACKGROUND`,
  `AGENT_WORKSPACES`, `AGENT_FILL`, `CLIPBOARD`, `JOURNAL_TEXT`, ...), with
  the old `HYPRUSE_*` names accepted as a fallback, plus beacon + kill
  switch and seat guard.
- Guarded-action semantics (§5.2): password fields are never read back;
  system authentication dialogs are refused by default.
- Background guarantee: agent work happens on agent workspaces or the nested
  desktop; the human's focus/cursor/workspace are asserted unchanged around
  actions.
- Panic stop stays a single keybind (`hypranium stop`), and SIGTERM cleans
  up held buttons/keys.
- Live trust-layer matrix verified on 0.53.3: read-only, dry-run, mark,
  journal redaction, confinement, authentication guard, strict seat baseline,
  `HYPRUSE_*` fallback.

## 10. Testing

- Offline unit suite (`pytest`): pure functions, wire parsers/encoders, Lua
  and hyprlang config builders, `hyprctl` state trimming against fixtures, a
  fake IPC harness for command/socket2 sockets, and fake AT-SPI/CDP/browser
  bridges. Every ported feature has a unit test or assert-based self-check.
- Live checklist ([LIVE_TEST_CHECKLIST.md](LIVE_TEST_CHECKLIST.md)): run on
  a real Hyprland desktop for session modes, OCR, guards, browser bridge,
  recording, file chooser, indicator, panic stop and trust layers.
- CI: offline suite and lint on pushes/PRs, plus an experimental non-blocking
  headless-Hyprland compositor smoke on a vkms DRM card
  ([research notes](research/headless-hyprland-ci.md)).

## 11. Not adopted / later

- Explicitly deferred to v2: human handoff to phone, deeper compositor
  plugin integration if ever needed.
- Considered and not adopted in 0.1.0: the disabled-file kill switch and
  animated overlay design references.
- Non-goals: GNOME support, X11, portal dependency, captcha solving,
  credential harvesting, detection evasion.

## 12. Milestones

| # | Milestone | Status |
|---|---|---|
| M0 | Scaffold: repo, README + PRD, hypruse source imported, license notices | Done |
| M1 | Foundation: modules restructured, new tool names, indicator + Waybar | Done |
| M2 | Nested desktop: hidden/visible, private bus + runtime dir, resize | Done |
| M3 | Semantic guards + OCR: guarded actions, `text_find`, wait/assert | Done |
| M4 | Browser: extension bridge, CDP, Chromium a11y flags | Done |
| M5 | Record, frames, file chooser, region/layout tools | Done |
| M6 | Review, docs, packaging, registry metadata, live verification | Done |

## 13. Risks and open decisions

- Live verification ran on Hyprland 0.53.3 (hyprlang). The Lua config path
  for Hyprland 0.57+ and newer compositor releases is unit-tested only and
  should be rechecked on a live 0.57+ session.
- The browser bridge has been checked in `browser status` read-only mode;
  driving a signed-in browser requires installing the `hypruse-browser`
  extension and testing end to end.
- Chromium accessibility needs a per-user flags file on some installs; the
  tool reports the flag but cannot change the user's config safely.
- Hidden nested mode needs Hyprland on the host; on a machine without it,
  use live mode or `nested-window`.
- The package is not yet published to PyPI or the MCP registry; install from
  a checkout until the first release.
- Apache-2.0 notice hygiene for deskwright-derived files: notices live in
  `THIRD_PARTY_NOTICES.md` and in each ported file header.

## 14. References

- https://github.com/IlyasKhallouki/hypruse
- https://github.com/tristanmuzzu/deskwright
- https://github.com/Niklas-Ehrenfried/wayland_computer_use_mcp
- https://github.com/connorhet/hypruse
- https://github.com/joaoptpsa/hypruse
- https://github.com/artyom08-dev/hypruse
- https://github.com/berker-z/hyprhands
- https://github.com/nyrda/hyprmasq
- https://github.com/IlyasKhallouki/hypruse-browser
- https://wiki.hypr.land
