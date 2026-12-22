# Hypranium

Computer use for AI agents on Hyprland - one repo, deeply integrated, no GNOME, no portals.

A **hypruse**-based fork that ports **deskwright**'s interaction depth to Hyprland, plus a nested agent-owned desktop, browser control, OCR and recording.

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

Foundation milestone: the hypruse 0.17.0 base is imported and renamed to
hypranium (MIT - see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)), the PRD
tool names are registered, and the live-desktop activity indicator is wired
into the server and the Waybar module. Nested desktop, OCR, browser and
recording tools land in later milestones. The plan lives in
[docs/PRD.md](docs/PRD.md).

## Sessions

`HYPRANIUM_SESSION=live` (the default) is the human's own desktop.
`HYPRANIUM_SESSION=nested` or `nested-window` is an agent-owned desktop, which
writes no activity indicator because the human is not looking at it; the
nested launcher lands in M2. The old `HYPRUSE_*` environment names are still
accepted as a fallback.
