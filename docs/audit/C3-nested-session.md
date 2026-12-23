# Audit C3 - nested session and desktop

- Date: 2026-12-22
- Repo: /home/emiligend450/hypranium, branch main, HEAD 85cce8d
- Auditor: read-only sweep (the only file written is this report)
- Environment: Ubuntu 26.04 / GNOME Wayland, Intel i915 render node, **no Hyprland
  installed** - so anything that needs a running compositor is marked UNVERIFIED,
  never claimed.
- Tests run: `TMPDIR=/dev/shm uv run pytest -q` -> **2684 passed, 6 skipped, 20 deselected**

## Sources actually read

- In repo: `src/hypranium/session.py` (796 lines), `background.py` (306),
  `indicator.py` (79), `shots.py` (541), `screenshot.py` (702); `server.py`
  session tools (4760-4781), env wiring (6432-6445), beacon path via
  `safety.py:44-52`; `hyprctl.py:236-246` (dialect note); `tests/test_nested.py`,
  `tests/test_file_picker.py`, `tests/test_instructions.py`,
  `tests/test_readonly.py`; `docs/PRD.md` §6, §13; `server.json`;
  `skills/hypranium/SKILL.md`; `waybar/README.md`.
- `/home/emiligend450/.cache/hypruse-base/src/hypruse/session.py` (58 lines) and
  `background.py` (307 lines, diffed against ours).
- `/home/emiligend450/.cache/wayland-computer-use-mcp/`: `README.md`,
  `src/wayland_computer_use_mcp/portal/virtual.py` (417 lines),
  `core/context.py` (106), `blackbox/__init__.py` (env handling for the sandbox
  is in `portal/virtual.py`; `blackbox/*.py` was grepped for XDG/HOME/DBUS and
  has none).
- Hyprland **v0.57.2** source tarball (downloaded): `src/main.cpp`,
  `src/Compositor.cpp`, `src/config/ConfigManager.cpp`,
  `src/config/supplementary/jeremy/Jeremy.cpp`, `src/config/lua/ConfigManager.cpp`,
  `src/state/FallbackState.cpp`, `src/ipc/s1/Commands.cpp`, `src/ipc/s1/Unix.cpp`.
- aquamarine source at tags **v0.9.3, v0.10.0, v0.15.0, v0.16.0**:
  `src/backend/Wayland.cpp`, `Headless.cpp`, `DRM.cpp`, `Backend.cpp`.
- Hyprland wiki (wiki.hypr.land): `/configuring/`, `/configuring/core/`,
  `/configuring/core/monitors/`, `/configuring/core/environment-variables/`,
  `/faq/`.

## Per-file table

| File | Verdict | Evidence |
|---|---|---|
| `src/hypranium/session.py` | **SUSPECT** | Isolation, private bus, process-group/helper/FUSE teardown and stale-dir cleanup are solid and tested; but the generated compositor config is hyprlang-only, names an output aquamarine never creates (`WL-1`), and assumes a `HEADLESS-1` output nothing creates. |
| `src/hypranium/background.py` | **OK** | Diff against hypruse-base is renames plus the `env.get` fallback only (`HYPRANIUM_*` with `HYPRUSE_*` fallback); policy logic unchanged and unit-tested. |
| `src/hypranium/indicator.py` | **OK** | Writes only in live mode (`session.mode() == "nested"` short-circuits at 61), to the host runtime dir, atomically (`tmp` + `replace`); nested sessions write nothing, as PRD §8 says. |
| `src/hypranium/shots.py` | **OK** | Transform bookkeeping, TTL, pixel budget and stale-point checks are coherent and unit-tested; pixels stay in memory, never on disk. |
| `src/hypranium/screenshot.py` | **OK** | Window captures refuse a locked session, a gone or hidden window before capturing; scale is folded into metadata; grim flags are the documented set (`-g -o -s -t -q -T`) - exact `-T` support is UNVERIFIED here (grim not installed). |
| server session tools (`desktop_resize`, `session_status`) + env wiring | **OK** | Thin wrappers (`server.py:4760-4781`); resize passes the dry run, refuses while windows are open, verifies the output; beacon, indicator and browser socket correctly use `host_runtime_dir()` (`safety.py:49`, `browser.py:106`). |

## Ranked findings

### Important

**I1. The nested compositor config is hyprlang, and Hyprland 0.57+ reads Lua only.**
`src/hypranium/session.py:153-181` (`_CONFIG`), `:241-249` (`config_text`,
`command`), `:273-276` (`_write_config`).

- What is wrong: the generated `hyprland.conf` uses hyprlang syntax
  (`monitor = ...`, `general { ... }`) and is passed with `--config`. Current
  Hyprland parses every config file - explicit paths included - with its Lua
  config manager.
- Evidence: Hyprland v0.57.2 `src/config/ConfigManager.cpp` has a single
  `Lua::CConfigManager` (`case CONFIG_LUA` only); `Jeremy.cpp:29-33` hands an
  explicit `--config` path to that same manager; `src/config/lua/ConfigManager.cpp:603-700`
  records a syntax error and continues with defaults (emergency binds only if
  none registered). The wiki `/configuring/core/` says "Hyprland uses Lua for
  its configuration file" and names `$XDG_CONFIG_HOME/hypr/hyprland.lua`. The
  repo's own `hyprctl.py:236-246` comment ("0.56 added Lua beside hyprlang and
  picks by extension") describes an older release.
- Why it matters: on 0.57+ every rule in the file - monitor size/position,
  `kb_layout`, gaps, misc flags - is silently dropped: the desktop starts at a
  default size, and `desktop_resize`'s verification then always fails ("Hyprland
  did not take the monitor rule", `session.py:448-463`). On 0.53.3 (the Ubuntu
  26.04 package) it works. The M6 CI sketch already had to use a Lua config for
  the Arch container.
- Suggested fix: pick the dialect by the installed compositor's version
  (`Hyprland --version` prints a tag; or write both files and pass the Lua one
  when the version is 0.57+) - `hl.monitor({...})`, `hl.config({...})` for Lua,
  the current text for 0.53-0.56 - and unit-test both generated configs.

**I2. `WL-1` is not an output name aquamarine creates; the Wayland output is `WAYLAND-N`.**
`src/hypranium/session.py:150-158`; pinned by `tests/test_nested.py:102`.

- What is wrong: nested-window mode writes `monitor = WL-1, ...`, but the nested
  compositor's Wayland-backend output is named `WAYLAND-<n>`.
- Evidence: aquamarine `src/backend/Wayland.cpp` at v0.9.3 (`WAYLAND-{}`,
  line 148), v0.10.0 (line 148), v0.15.0 (line 174) and v0.16.0 (line 174) - the
  same at every version Hyprland could have used.
- Why it matters: in nested-window mode the size rule never matches; Hyprland
  uses the preferred mode, and `desktop_resize` in that mode fails at
  `_verify_output`. (The rule that matches nothing is harmless in itself -
  Hyprland keeps it - but it never does its job.)
- Suggested fix: `WAYLAND-1`, update the test, and assert no other invented
  output names.

**I3. Hidden mode has no guaranteed output, and nothing rules out a host DRM output.**
`src/hypranium/session.py:341-358` (`_compositor_env` pops `WAYLAND_DISPLAY`
when hidden), `:153-158` (`HEADLESS-1` rule), `:370-389` (`_wait_ready` waits
for sockets only).

- What is wrong: nothing creates the `HEADLESS-1` output the config rule expects,
  and with no `WAYLAND_DISPLAY` Hyprland is free to try the host's DRM device.
- Evidence: aquamarine `Headless.cpp` `start()` creates no output (outputs only
  via `createOutput`); Hyprland creates headless outputs on request
  (`src/ipc/s1/Commands.cpp:1854-1856`, `hyprctl output create headless NAME`) or
  as `FALLBACK` in the fallback state (`src/state/FallbackState.cpp:8,100-114`); it
  requests DRM `IF_AVAILABLE` (`Compositor.cpp:318-326`). The M6 CI recipe sets
  `AQ_DRM_DEVICES` to a vkms card for exactly this reason; `session.py` sets no
  `AQ_*` variable.
- Why it matters: if no output matches, the hidden desktop runs on `FALLBACK`
  (or nothing) at a default size - wrong geometry for captures, OCR and resize -
  and if the DRM backend can claim a device in the host session, the "hidden"
  desktop could touch the human's hardware, which nested mode exists to prevent.
  Both outcomes are UNVERIFIED at runtime (no Hyprland here); the PRD §13 itself
  says to verify aquamarine's nested backend before relying on it.
- Suggested fix: after `_wait_ready`, query monitors; create
  `output create headless HEADLESS-1` when it is missing, and stop (an honest
  error) if a non-headless output appears. Consider `AQ_DRM_DEVICES` (as the CI
  recipe does) so the host card is not the one opened.

### Minor

**M1. `XDG_CURRENT_DESKTOP` / `XDG_SESSION_TYPE` leak into the nested session.**
`session.py:323-339`, `:391-403`. They are never normalized; Hyprland only sets
`XDG_CURRENT_DESKTOP=Hyprland` when it is unset (`Compositor.cpp:423-426`), and
an X11 host leaves `XDG_SESSION_TYPE=x11` while `DISPLAY` is popped. Apps and
portals in the nested desktop then believe they run on GNOME. Fix: set
`XDG_CURRENT_DESKTOP=Hyprland` and `XDG_SESSION_TYPE=wayland` for the nested
session.

**M2. The config-home comment no longer matches the code.** `session.py:146-149`
says the nested session "gets a private config home", but `_sandbox_env`
deliberately keeps the owner's `XDG_CONFIG_HOME` (`:323-328`) and only the
explicit `--config` file is private. Fix: correct the comment (the isolation
comes from `--config`, not from `XDG_CONFIG_HOME`).

**M3. A failed resize destroys the whole nested session.**
`session.py:434-445`. The exception path calls `stop()`, so after a size the
compositor did not take, every later tool has no desktop. The comment argues
"nothing is lost" (no windows were open), but a rollback to the old size (or at
least a warning naming that the session is gone) would be kinder.

**M4. Shutdown hooks are registered again on every start.**
`session.py:525-536` calls `atexit.register(stop_nested)` and
`safety.on_shutdown(stop_nested)` each time a session is (re)created; they are
idempotent but accumulate. Fix: register once.

**M5. `host_runtime_dir()` reaches into a private attribute.**
`session.py:76-86` reads `_nested._saved_env`. It works and is tested
(`tests/test_nested.py:496`), but a public accessor on `NestedSession` would be
a smaller contract.

**M6. Background enrollment bookkeeping is keyed by address and never
cleared.** `background.py:271-306`: `_enrolled`/`_unenrollable` keep an
address after its window closes, so a later window that reuses the address is
treated as already enrolled (or unenrollable). Fix: drop entries when the
window is gone (the code already trusts `stableId` elsewhere for this reason).

**M7. Stale runtime dirs without a pid marker, or whose pid was reused, are
kept forever.** `session.py:639-664`: a process killed between `mkdtemp` and
the marker write, or a dead owner whose pid now belongs to something else,
leaks its directory. This is the safe direction (never delete a live one), but
an age-based retry (`stat().st_mtime` older than a day, uid ours, no live
process bound) would reclaim them.

## Cross-checks against the references

- **wayland-computer-use-mcp** (`portal/virtual.py:237-417`, `core/context.py`):
  hypranium mirrors the shape - private runtime dir 0700, `.pid` marker,
  `cleanup_stale` before creation, private `dbus-daemon` with
  `start_new_session`, host socket symlink only in headed mode, AT-SPI popped,
  process-group termination, `/proc` scan for helpers bound to the runtime dir,
  document-portal FUSE unmount before `rmtree`. Hypranium goes further: it
  strips `HYPRLAND_INSTANCE_SIGNATURE`, `WAYLAND_DISPLAY`, `DISPLAY` and
  `NO_AT_BRIDGE`, restores the host environment afterwards, and verifies the
  resize. The reference also names its dbus socket via `--print-address`;
  hypranium names it itself (documented in `_start_dbus`), which is sound.
- **hypruse-base**: `session.py` was only discovery (58 lines); hypranium kept
  it byte-for-byte in `ensure_session_env`'s live path and added the nested
  layer. `background.py` diverges by renames only.
- **Hyprland docs/source**: socket discovery
  (`$XDG_RUNTIME_DIR/hypr/<sig>/.socket.sock`, confirmed at
  `src/ipc/s1/Unix.cpp:242`), the Wayland socket in `XDG_RUNTIME_DIR`
  (`Compositor.cpp:391-420`) and the `--config` flag (`main.cpp:31`) are right.
  The monitor rule *dialect* and the output *names* are the parts that do not
  match current Hyprland.

## No invented API, flag or field

Checked against sources: `Hyprland --config` exists (`main.cpp:31`); the IPC
socket path and Wayland socket naming match (`Unix.cpp:242`,
`Compositor.cpp:391-420`); the config option names used (`gaps_in`, `gaps_out`,
`border_size`, `rounding`, `kb_layout`, `disable_hyprland_logo`,
`disable_splash_rendering`, `force_default_wallpaper`, `focus_on_activate`,
`render_unfocused_fps`) are the standard documented values. The invented ones
are the **output names** (`WL-1`, and `HEADLESS-1` as an assumption) - see I2/I3.

## Counts and verdict

- Counts: 2684 passed, 6 skipped, 20 deselected; 10 findings (0 Critical, 3 Important, 7 Minor); session.py SUSPECT, the other 5 table rows OK.
- Top 3: I1 hyprlang config on a Lua-only Hyprland (0.57+); I2 `WL-1` is never an aquamarine output; I3 hidden mode assumes a `HEADLESS-1` output nothing creates and does not rule out a host DRM output.
- Verdict: SUSPECT - the isolation and teardown engineering is faithful and well-tested, but the compositor-facing assumptions (config dialect, output names, hidden-mode backend) have never met a real Hyprland and are likely wrong on current releases.
