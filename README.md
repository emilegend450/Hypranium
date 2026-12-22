# Hypranium

Computer use for AI agents on Hyprland - one repo, deeply integrated, no GNOME, no portals.

A **hypruse**-based fork that ports **deskwright**'s interaction depth to Hyprland, plus a nested agent-owned desktop, browser control, OCR and recording.

Runs on Hyprland with `grim` and `wtype`; OCR (`text_find`) also needs `tesseract-ocr`.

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

Pre-alpha scaffold. No product code yet. The plan lives in [docs/PRD.md](docs/PRD.md).
