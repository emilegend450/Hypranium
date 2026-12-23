# Hypranium

Computer use for AI agents on Hyprland - one repo, deeply integrated, no GNOME, no portals.

A **hypruse**-based fork that ports **deskwright**'s interaction depth to Hyprland, plus a nested agent-owned desktop, browser control, OCR and recording.

Runs on Hyprland with `grim` and `wtype`; OCR (`text_find`) also needs `tesseract-ocr`.

Apps started with `app_launch` get their accessibility tree on: a Chromium-based one (Chrome, Electron) starts with `ACCESSIBILITY_ENABLED=1` and `--force-renderer-accessibility`, which cannot be turned on later (`HYPRANIUM_CHROMIUM_A11Y=0` leaves it as given).

## Goals

- One repository that gives an agent deskwright-grade control of a Hyprland desktop.
- Semantic-first: read the UI by name, act on widgets, verify the result - pixels only as fallback.
- Background-safe: the agent works on its own workspaces or nested desktop without stealing the human's cursor, focus or workspace.
- Stock Hyprland: no compositor plugin, no root, no ydotool daemon, no portal dependency.
- Visible trust: read-only mode, confinement, journal, dry-run, replay, panic stop, and a bar indicator whenever the agent is attached to the live desktop.
- A nested Hyprland desktop the agent owns: shares your HOME, gets its own session bus, runtime dir and compositor.

## Lineage and licenses

| Source | License | What we take |
|---|---|---|
| [IlyasKhallouki/hypruse](https://github.com/IlyasKhallouki/hypruse) | MIT | Base architecture, Hyprland IPC layer, input, a11y, background mode, trust layers, journal |
| [tristanmuzzu/deskwright](https://github.com/tristanmuzzu/deskwright) | Apache-2.0 | Semantic interaction discipline, OCR, browser tools, nested-desktop concept, handoff (v2) |
| [Niklas-Ehrenfried/wayland_computer_use_mcp](https://github.com/Niklas-Ehrenfried/wayland_computer_use_mcp) | MIT | Nested/blackbox compositor isolation reference |
| [connorhet/hypruse](https://github.com/connorhet/hypruse) | MIT | Browser bridge, Electron support, benchmark suite |
| [joaoptpsa/hypruse](https://github.com/joaoptpsa/hypruse) | MIT | Disabled-file kill switch |
| [berker-z/hyprhands](https://github.com/berker-z/hyprhands) | MIT | Design reference (per-app memory, route ladder) |

Apache-2.0 notices are kept on any ported deskwright file. This project is MIT.

## Status

The hypruse 0.17.0 base is imported and renamed to hypranium (MIT - see
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)) and every milestone has
landed: M1 foundation (PRD tool names, activity indicator, Waybar module),
M2 nested agent-owned desktop (`session.py`, `desktop_resize`,
`session_status`), M3 semantic guards and OCR (`text_find`, `assert_state`,
`ui_find`), M4 browser bridge and CDP (`browser_act`, `browser_eval`), M5
recording and misc tools (`screen_record`, `frame_diff`, `file_picker`,
`region_changed`, `window_layout`). What has not happened yet is the switch
to a real Hyprland session, so tests run against fakes, with the nested
desktop as the next test path;
[docs/LIVE_TEST_CHECKLIST.md](docs/LIVE_TEST_CHECKLIST.md) lists what to
verify afterwards and [docs/TOOL_SURFACE.md](docs/TOOL_SURFACE.md) maps the
registered tools to the PRD's table. The plan lives in [docs/PRD.md](docs/PRD.md).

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
