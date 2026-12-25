# Hypranium

Computer use for AI agents on Hyprland - one repo, deeply integrated, no GNOME, no portals.

A **hypruse**-based fork that ports **deskwright**'s interaction depth to Hyprland, plus a nested agent-owned desktop, browser control, OCR and recording.

Runs on Hyprland with `grim` and `wtype`; OCR (`text_find`) also needs `tesseract-ocr`.

Apps started with `app_launch` get their accessibility tree on: a Chromium-based one (Chrome, Electron) starts with `ACCESSIBILITY_ENABLED=1` and `--force-renderer-accessibility`, which cannot be turned on later (`HYPRANIUM_CHROMIUM_A11Y=0` leaves it as given).

## Goals

- One repository that gives an agent deep control of a Hyprland desktop.
- Semantic-first: read the UI by name, act on widgets, verify the result - pixels only as fallback.
- Background-safe: the agent works on its own workspaces or nested desktop without stealing the human's cursor, focus or workspace.
- Stock Hyprland: no compositor plugin, no root, no ydotool daemon, no portal dependency.
- Visible trust: read-only mode, confinement, journal, dry-run, replay, panic stop, and a bar indicator whenever the agent is attached to the live desktop.
- A nested Hyprland desktop the agent owns: shares your HOME, gets its own session bus, runtime dir and compositor.

## Lineage and licenses

| Source | License | Relationship |
|---|---|---|
| [IlyasKhallouki/hypruse](https://github.com/IlyasKhallouki/hypruse) | MIT | Base project (0.17.0): architecture, Hyprland IPC layer, input, accessibility, background mode, trust layers, journal |
| [tristanmuzzu/deskwright](https://github.com/tristanmuzzu/deskwright) | Apache-2.0 | OCR (`text_find`), CDP client and frame analysis ports; semantic interaction and nested-desktop design reference |
| [Niklas-Ehrenfried/wayland_computer_use_mcp](https://github.com/Niklas-Ehrenfried/wayland_computer_use_mcp) | MIT | Nested compositor isolation reference (private runtime dir, session bus, accessibility bus) |
| [connorhet/hypruse](https://github.com/connorhet/hypruse) | MIT | Browser bridge and Chromium/Electron detection ported from this fork |
| [nyrda/hyprmasq](https://github.com/nyrda/hyprmasq) | MIT | Shot-id transform tracking and moved-target check reference |
| [joaoptpsa/hypruse](https://github.com/joaoptpsa/hypruse) | MIT | Design reference (disabled-file kill switch; not adopted) |
| [artyom08-dev/hypruse](https://github.com/artyom08-dev/hypruse) | MIT | Design reference (animated overlay; not adopted) |
| [berker-z/hyprhands](https://github.com/berker-z/hyprhands) | MIT | Design reference (per-app memory, route ladder) |

Portions ported from MIT and Apache-2.0 projects keep their notices in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Hypranium itself is MIT
([LICENSE](LICENSE)).

## Status

Version 0.1.0 is feature-complete for the scope in [docs/PRD.md](docs/PRD.md):
the hypruse base renamed to `hypranium`, nested agent-owned desktop,
semantic guards and OCR, browser bridge and CDP, recording and frame
analysis, file picker, and the live-desktop activity indicator.

**Testing is currently in progress.** Current test environment:
**Ubuntu 26.04.1 LTS** (kernel 7.0.0-56-generic) with **Hyprland 0.53.3**
(`hyprland` package 0.53.3+ds-4, hyprlang config dialect), Python 3.14.4.
So far this environment has exercised live, `nested-window` and parked
hidden `nested` modes; the trust-layer matrix; OCR, recording, file chooser
and `click_ui`; the indicator and panic stop; Chromium accessibility; plus
the offline suite and the headless-compositor CI smoke. The manual checklist
and what it covers are in [docs/LIVE_TEST_CHECKLIST.md](docs/LIVE_TEST_CHECKLIST.md);
[docs/TOOL_SURFACE.md](docs/TOOL_SURFACE.md) maps the registered MCP tools
and CLI verbs to the PRD.

Not yet verified live: driving a real signed-in browser through the
`hypruse-browser` extension (`browser status` was checked without the
extension installed), and the Lua config path on Hyprland 0.57+. Nested
hidden mode requires Hyprland installed on the host.

## Built entirely with AI

This project was made entirely by AI agents, including **SubQ Savant 1.4**
and **DeepSeek V4.1 Flash 1214**.

## Install

Needs Python 3.11+ and Hyprland with `grim` and `wtype` on PATH; OCR
(`text_find`) also needs `tesseract-ocr`, `ui`/`marks`/`click_ui` an AT-SPI
bus, `screen_record` `wf-recorder` and `frame_diff` ffmpeg.

Not on PyPI yet, so install from a checkout for now:

```sh
git clone https://github.com/emilegend450/Hypranium && cd Hypranium
uv tool install .              # puts the hypranium command on PATH
hypranium doctor               # exit 0: session, event socket, pointer, grim
```

Once it is released, `uv tool install hypranium` (or `pipx install
hypranium`, `uvx hypranium`) works the same way.

Register the MCP server with a client that speaks stdio:

```sh
claude mcp add -s user hypranium -- hypranium   # or `-- uvx hypranium` once published
```

`hypranium init` does the same for the clients it detects, then runs
`doctor`. `server.json` is the registry metadata for MCP directories; it is
not published yet - the registry entry waits for the first PyPI release and
reads the ownership token below from this README.

<!-- mcp-name: io.github.emilegend450/hypranium -->

## Run

`hypranium` (or `hypranium serve`) is the MCP stdio server; `hypranium
<verb>` runs one tool as a shell command (`hypranium --help` lists them).
A nested session (the default) starts its own Hyprland desktop, so nothing
the agent does touches your cursor, focus or workspace; `HYPRANIUM_SESSION=live`
attaches to the desktop you are looking at instead. On a multi-seat
compositor, `HYPRANIUM_SEAT` names the seat the virtual pointer and keyboard
are created on (unset: the compositor's default seat; the old `HYPRUSE_SEAT`
is still accepted).

See [docs/PRD.md](docs/PRD.md) for design and scope, and
[skills/hypranium/SKILL.md](skills/hypranium/SKILL.md) for the
agent-facing skill.

## Waybar

`waybar/hypranium-status.sh` is the activity indicator (hidden when idle,
`● ULTRA` while an agent works on the live desktop) and
`waybar/hypranium-beacon.sh` a click-to-kill switch; `waybar/README.md` has
the module config and styles. Nested sessions write no indicator - the
human is not looking at them.

## Troubleshooting

Run `hypranium doctor` first: it checks the session, event socket, pointer,
grim, wtype and the optional pieces, and names what is missing.

- **The nested desktop does not start**: it needs Hyprland installed (the
  nested compositor is Hyprland itself). On a machine without it, or to
  drive the desktop you are looking at, set `HYPRANIUM_SESSION=live`.
- **`ui`, `marks` or `click_ui` find no controls**: they need an AT-SPI bus
  and the app's accessibility tree. `hypranium a11y` reads the session
  switch; Chromium apps need `--force-renderer-accessibility` (what
  `app_launch` adds) and a restart.
- **`text_find` says OCR is unavailable**: install `tesseract-ocr`.
- **The Waybar indicator stays hidden**: only live mode writes
  `state.json`; check `HYPRANIUM_SESSION=live` and that the module script
  is executable and has `jq` (see `waybar/README.md`).
- **A tool refused**: the message says why and what to do instead
  (confinement, read-only, background mode, or a missing window); follow
  it rather than retrying unchanged.

## Sessions

`HYPRANIUM_SESSION=nested` (the default) is an agent-owned Hyprland desktop:
a private runtime directory, session bus and compositor, which writes no
activity indicator because the human is not looking at it. `nested-window`
draws the same desktop as a window in your session, so you can watch it.
`HYPRANIUM_SESSION=live` attaches to the human's own desktop. A shell verb
in nested mode starts its own desktop for the call and tears it down after
(so apps do not persist between verbs); the MCP server keeps one for its
lifetime. The nested desktop needs Hyprland installed: on a machine without
it (or to drive the desktop you are looking at), set
`HYPRANIUM_SESSION=live`. The old `HYPRUSE_*` environment names are still
accepted as a fallback.
