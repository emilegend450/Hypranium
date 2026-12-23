# C1 audit - core IPC, input and capture (hyprctl, events, wire, input, keymap, clipboard, dbuswire, server IPC surface)

- Auditor: subagent (read-only)
- Repo: `/home/emiligend450/hypranium`, branch `main` (HEAD when the audit ran: `1d3963e`; the assignment named `85cce8d`, which is an ancestor)
- PRD read first: `docs/PRD.md` (source of truth)
- Environment: Ubuntu 26.04/GNOME, **no Hyprland session**, no browser, no wf-recorder. Everything below is static analysis plus the unit suite; no behavior claimed here was live-tested.
- Test run: `TMPDIR=/dev/shm uv run pytest -q` -> **2684 passed, 6 skipped, 20 deselected in 20.44s**

## Scope and method

Files read completely, line by line: `src/hypranium/hyprctl.py`, `events.py`, `wire.py`, `input.py`, `keymap.py`, `clipboard.py`, `dbuswire.py`, and the IPC-facing parts of `server.py` (`desktop`, `window_layout`, `screenshot`, `zoom`, `pointer` + `_pointer_policy`/`_scroll_target`/`_scroll_in_background`, `keyboard` + layout helpers, `_hypr_action`/`hypr`/`window_act`/`workspace_act` + `_addr`/`_workspace`/`_close_and_confirm`/`_floating_rect`/`_geometry_read_back`/`_special_state`, `launch` + `_launch_and_wait`/`_launched_window`/`_own_rule`/`_with_a11y_env`/`_workspace_selectors`/`_launch_target`, `wait_for` event helpers, `use_bind`, `binds`).

Compared against:

- base fork `~/.cache/hypruse-base/src/hypruse/` (same modules, diffed file by file),
- Hyprland wiki: IPC (socket paths, event table), Using hyprctl (command list, flags, batch), Dispatchers (legacy dispatcher list, `hl.dsp.*` Lua API),
- Hyprland source read through GitHub: `src/ipc/s1/S1.cpp`, `src/ipc/s1/Commands.cpp`, `src/protocols/VirtualKeyboard.cpp`, `src/workspace/SpecialWorkspace.cpp`, `src/workspace/RegularWorkspace.cpp`,
- wtype `main.c` (virtual-keyboard client reference), wl-clipboard 2.2.1 installed locally,
- the Wayland protocol definitions for `zwlr_virtual_pointer_unstable_v1` and `zwp_virtual_keyboard_v1` (opcodes/arg types as encoded in `wire.py`).

## Per-file table

| File | Verdict | Evidence |
|---|---|---|
| `src/hypranium/hyprctl.py` | **OK** | Base file plus one new window-layout section; every command it sends (`monitors`, `workspaces`, `clients`, `activewindow`, `cursorpos`, `layers`, `devices`, `binds`, `status`, `getoption`, `submap`, `locked`) is in the documented hyprctl command list, every JSON key it reads exists in Hyprland's `Commands.cpp`, and the socket request format matches `S1.cpp`. |
| `src/hypranium/events.py` | **OK** | Identical to base; socket2 path matches the IPC page; every schema entry (`openwindow`, `activespecial`, `screencast`, `activelayout`, `fullscreen`, ...) matches the wiki event table's data columns. |
| `src/hypranium/wire.py` | **SUSPECT** | Encoders match the protocol opcodes/arg types, but generated keymaps are uploaded without their terminating NUL (#1), virtual keyboards are never destroyed (#2), and `move_to` tracks a position the compositor may have clamped (#3). |
| `src/hypranium/input.py` | **OK** | Identical to base apart from renames; pointer/key paths use real dispatchers and real device fields; one lock-restore gap after pointer actions (#5). |
| `src/hypranium/keymap.py` | **OK** | Byte-identical to base; `xkb_rule_names` field order, case-insensitive keysym lookup, level masks and `modifier_map` syntax checked against the libxkbcommon API. |
| `src/hypranium/clipboard.py` | **OK** | wl-clipboard 2.2.1 is installed here; `wl-paste` really contains the "Nothing is copied" string the empty-clipboard path matches, and `wl-copy`'s forking daemon is handled with `DEVNULL`. |
| `src/hypranium/dbuswire.py` | **OK** | Header layout, alignment table, array padding, variant encoding, EXTERNAL auth and message framing checked against the D-Bus specification; no fork changes. |
| `src/hypranium/server.py` (IPC-facing parts) | **OK** | `hypr` split into `_hypr_action` + `window_act`/`workspace_act` is a pure refactor (same body); every dispatcher and field is real; two minor gaps (#7, #8). |

## Fork vs base

| File | Divergence from `~/.cache/hypruse-base/src/hypruse/` | Intentional / documented / correct |
|---|---|---|
| `hyprctl.py` | +92-line "window layout" section (`window_rect`, `overlap`, `layout_from`, `layout`) | Intentional: PRD §5.5 `window_layout`. Documented in the function docstrings. Correct: pure functions over `clients`/`monitors`; `at`/`size` are already logical coordinates, `mapped` filtering matches the clients JSON, and `tests/test_window_layout.py` pins the monitor assignment, off-screen detection and the single batched read. |
| `events.py`, `input.py`, `clipboard.py`, `dbuswire.py` | only `hypruse` -> `hypranium` strings/thread name | Rename only; no behavior change. |
| `wire.py` | only rename (`HYPRUSE_SEAT` -> `HYPRANIUM_SEAT`) | Intentional rename, but it drops the old-name fallback (#6). |
| `keymap.py` | none (byte-identical) | - |
| `server.py` | `hypr` split into `_hypr_action` + `hypr`/`window_act`/`workspace_act`; new `window_layout`; many new tools (other audit segments); `_TOOL_NAMES` registry | The split is a pure refactor; the MCP surface registers `window_act`/`workspace_act` (not `hypr`), and the CLI keeps `hypr` (`build_app`, `verbs`). All divergences in the C1 scope are documented in docstrings/PRD. |

No invented hyprctl command, dispatcher, option or JSON field was found in the in-scope files. Inventory: all `query`/`batch_query` commands and all `dispatch(...)` names in `src/hypranium/*.py` were checked one by one against the wiki lists.

## Findings (ranked)

### Important

**1. Virtual-keyboard keymaps are sent without their terminating NUL byte - `wire.py:442`**
- What: `_upload_keymap` sends `size = len(keymap)`, but the keymaps it uploads are built as plain text and `.encode()`d with no trailing `\0` (`_keymap_for` wire.py:550, `_keymap_for_combo` wire.py:613, `_mod_keymap` wire.py:658). Only `restore_locks` uploads a keymap that already carries the NUL (it comes from the seat's `wl_keyboard.keymap` event, `_read_keymap` wire.py:514-527).
- Why it matters: the `zwp_virtual_keyboard_v1.keymap` fd is consumed as a NUL-terminated XKB string. Hyprland `mmap`s exactly `len` bytes and calls `xkb_keymap_new_from_string` on them (`src/protocols/VirtualKeyboard.cpp:74-99`), which reads until a NUL. wtype writes `fputc('\0')` before computing `keymap_size = ftell(f)` (wtype `main.c`, `upload_keymap`), and wayvnc/kitty/noctalia all send `strlen + 1`. Here the terminator is only the zero-filled tail of the last mapped page: it works by accident until the keymap length is an exact multiple of the page size, where xkbcommon reads an unmapped page (failed parse at best, compositor crash at worst). It affects every typing and modifier-hold path on a named seat.
- Fix: in `_upload_keymap`, `keymap = keymap if keymap.endswith(b"\0") else keymap + b"\0"` and send `len(keymap)`.

### Minor

**2. `type_text` and `key_combo` leak a virtual keyboard per call - `wire.py:698-705`, `wire.py:770-778`**
- What: both create a `zwp_virtual_keyboard_v1` with `_new_keyboard()` and never send `VK_DESTROY`, while `mod_keys` (wire.py:478-482) and `restore_locks` (wire.py:759) do destroy theirs.
- Why it matters: the objects live as long as the shared connection. Hyprland makes the newest keyboard the seat's keyboard and falls back to the newest remaining one after a destroy (the mod_keys docstring, wire.py:456-463, explains that this broke sendshortcut's key-name lookup when a stale keymap stayed behind). A leaked text keymap has exactly that shape, plus unbounded server-side object growth over a long session.
- Fix: send `VK_DESTROY` after the final roundtrip in both methods (all keys are already released by then).

**3. `move_to` assumes the layout origin is (0, 0) and never accounts for clamping - `wire.py:333-349`**
- What: it sweeps `move(-4000, -4000)` ten times and then sets `self._pos = (0.0, 0.0)`, and after every move it records the requested position.
- Why it matters: the compositor clamps to its layout, whose top-left is not (0, 0) when a monitor sits at negative coordinates, and any request outside the layout is clamped while `_pos` keeps the unclamped value - every later absolute move on that seat is then offset. Only the named-seat path uses this, but that is the nested/multi-seat case it exists for.
- Fix: derive the origin from `hyprctl.query("monitors")` logical rects (min x/y) instead of assuming 0, and clamp x/y into the layout before recording `_pos`.

**4. A failed Wayland setup leaks the socket (and any fds) - `wire.py:179-215`, `wire.py:293-296`**
- What: `VirtualPointer.__init__` creates and connects `self._sock` and can then raise `WireError` (no manager at wire.py:192, a `wl_display.error`, a sync timeout or a closed connection from `_roundtrip`). Nothing closes the socket on those paths.
- Why it matters: `_with_pointer`/`_with_keyboard` (input.py:291-328) retry by constructing a new connection on every `WireError`; a broken compositor or an unsupported interface leaks one fd per attempt.
- Fix: wrap the init body in `try/except BaseException: self._sock.close(); raise`, or close in `_roundtrip`'s error paths.

**5. Pointer actions with held modifiers leave the app reading Caps/Num Lock and the layout group as cleared - `input.py:756-778` with `wire.py:476-477`**
- What: on release, `mod_keys` sends `VK_MODIFIERS` with `depressed = 0` and `latched = locked = group = 0`, then destroys the keyboard. `_give_locks_back`/`restore_locks` (`input.py:187-213`, `server.py:2245`) does the reverse for key actions, but pointer actions never call it.
- Why it matters: the modifiers request reaches the focused surface; the app's XKB state now says Caps Lock/Num Lock off and group 0 until the next real modifier event or focus change. `restore_locks`' own docstring (input.py:187-203) describes exactly this stale state as a bug for keys.
- Fix: send the real `locked` mask and active group in the release request (the values `hyprctl.lock_state()` already returns), or call `restore_locks()` after `_holding`.

**6. `HYPRUSE_SEAT` is no longer accepted after the rename - `wire.py:48`, `wire.py:225`**
- What: `wire.py` reads `HYPRANIUM_SEAT` with `os.environ.get` directly instead of `env.get`, which implements the documented `HYPRANIUM_*`-then-`HYPRUSE_*` fallback (`env.py:13-16`, PRD §9).
- Why it matters: anyone with the old variable set loses their seat routing silently after upgrading.
- Fix: use `env.get("SEAT")` (and register it in `env.py`'s table if it has one).

**7. Window address case is handled inconsistently - `server.py:679-691` vs `server.py:4058`**
- What: `_hypr_action` lowercases the target before `_resolve_window`, but `keyboard(window=)`, `screenshot(window=)`, `zoom(window=)` and `_scroll_target` pass it as given.
- Why it matters: hyprctl always reports lowercase hex, so `window="0xABC..."` works in `window_act` and is refused as "not found" in `key_act`.
- Fix: lowercase inside `_resolve_window`.

**8. `active_layout()` returns the first layout, not the active group's - `hyprctl.py:691-698` (used at `input.py:660`, `server.py:2201-2202`)**
- What: it takes `layout.split(",")[0]`; on a multi-layout keyboard (`us,ru`) the active layout can be another one. `layout_group()` (hyprctl.py:724-733) knows the active index but is not consulted by these callers.
- Why it matters: `keymap.for_layout()` (cached) then maps characters and keycodes on the wrong layout: `check_wtype_binds` can miss a bind that Hyprland matches on the active layout, and chords are computed for the wrong characters. Single-layout keyboards (the normal case) are unaffected.
- Fix: select `layout.split(",")[group]` (with matching variant) or refuse when `group != 0`, as the XWayland path already does (`_refuse_other_layout`, server.py:2702-2711).

## Notes (not findings)

- `hyprctl.parse_layers`' docstring (hyprctl.py:1059-1072) says unmapped layers are listed like live ones; current Hyprland skips unmapped layers in the `layers` JSON (`Commands.cpp:847-849`). The code's conservative handling is still safe.
- `_special_state` (server.py:3986-3999) checking `specialWorkspace["address"]` then `["name"]` against `special:<name>` is correct: special workspaces are built with the same string as display and addressable name (`SpecialWorkspace.cpp:5-22`), and monitors emit both fields (`Commands.cpp:250-312`).
- The `hypr` -> `_hypr_action` split keeps every check in the same order as base; only the docstrings and Literal wrappers are new (`window_act`/`workspace_act` are what the MCP surface registers).

## UNVERIFIED

- `_lua_exec`'s claim that `hl.dsp.exec_cmd` still parses a leading `[workspace N silent]` rule prefix (hyprctl.py:323-327). If it does not, `launch()` falls back to detecting and moving the window, with a slightly misleading note.
- Exact parameter acceptance of `hl.dsp.window.pin({ action = "toggle" })` and `hl.window_rule({...})` under the Lua manager (hyprctl.py:406-408, 764-769). The dispatcher names themselves are documented.
- Field-level details of Hyprland versions other than current `main` (0.53-0.57 behavior is asserted in comments and tests; no Hyprland session exists here to check them).
- `screencast`/`activespecial` payload semantics beyond the wiki table (the schemas match the table; the values were not observed).

## Last lines

- Counts: 8 files checked; 8 findings - 1 Important, 7 Minor, 0 Critical.
- Top 3: (1) virtual-keyboard keymap sent without its NUL terminator (wire.py:442); (2) virtual keyboards leaked per `type_text`/`key_combo` call (wire.py:698-705, 770-778); (3) `move_to` assumes layout origin (0,0) and ignores clamping (wire.py:333-349).
- Verdict: the core IPC layer is faithful to real Hyprland - every command, dispatcher and JSON field checked exists as used - and the fork's only in-scope divergence (the window-layout feature) is documented, correct and tested; `wire.py` is the one file with protocol-level defects, all in the virtual-input path that no session here can exercise.
