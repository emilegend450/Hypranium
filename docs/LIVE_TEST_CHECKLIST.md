# Live-test checklist

What to verify on a real Hyprland desktop, in order. This checklist is being
run on Hyprland 0.53.3 (hyprlang config dialect) during 0.1.0 testing; rerun
it after changes or on a newer Hyprland (0.57+ Lua configs). Each step names
the exact command and the expected result, and says how it is covered:

- **[unit]** - covered offline by `pytest` (fake IPC, fake buses, fixtures).
  A failure here is a regression, not a session problem.
- **[nested]** - needs Hyprland installed; exercises the nested desktop.
- **[live]** - needs the real Hyprland session: seat, outputs, the human's
  desktop.

The browser bridge section has only been checked in `browser status`
read-only mode without the extension installed; driving a real signed-in
browser with `hypruse-browser` remains a manual verification.

Run everything from a checkout (`uv sync` first) or an installed
`hypranium`.

## 0. Preconditions

```sh
hypranium --version
hypranium doctor
```

Expected: the version prints; `doctor` exits 0 with session, event socket,
pointer, grim and wtype green. Missing packages are named with what to
install (`grim`, `wtype`, `tesseract-ocr`, `wf-recorder`, `ffmpeg`). [live]

## 1. Session modes

1. Nested, hidden - the default:

   ```sh
   hypranium desktop
   ```

   Expected: a desktop snapshot of the nested desktop, not of yours (its
   windows are only what the nested session has). Your cursor, focus and
   workspace do not move. [nested]

2. Nested, visible:

   ```sh
   HYPRANIUM_SESSION=nested-window hypranium desktop
   ```

   Expected: same snapshot, but a Hyprland window appears in your session
   while the verb runs. Closing that window tears the nested desktop down.
   [nested]

3. Live escape:

   ```sh
   HYPRANIUM_SESSION=live hypranium desktop
   ```

   Expected: your real monitors, workspaces and windows. Use this for every
   step marked [live]. [live]

4. Session status (MCP tool `session_status`, no CLI verb):

   ```sh
   uv run python -c "from hypranium import session; print(session.status())"
   ```

   Expected: `mode`, `compositor`, `target` and `managed_apps`; in nested
   mode nothing it names is your desktop. [nested]

## 2. Basics on the real desktop

```sh
hypranium desktop
hypranium screenshot --out /tmp/check.png
hypranium zoom 100 100
hypranium ui
hypranium binds
hypranium marks
```

Expected: `desktop` lists monitors, workspaces, windows with addresses,
`at`/`size`, the active window and cursor; `screenshot` writes a PNG and
prints its `shot` id plus geometry/scale metadata; `zoom` crops around the
point at native resolution; `ui`, `binds` and `marks` read an app window and
your keybinds. Reading never moves focus. [live]

## 3. Nested resize

MCP tool `desktop_resize` (no CLI verb):

```sh
HYPRANIUM_SESSION=nested uv run python -c "
from hypranium import server, session
session.ensure_session_env()   # starts the nested desktop in this process
try:
    print(server.desktop_resize(1280, 720))
except RuntimeError as exc:
    raise SystemExit(f'refused: {exc}')"
```

Expected: the nested output restarts at 1280x720 and the new resolution is
reported after verification. Refused (`refused: ...`, no traceback) in
live mode or while a window is open in the nested desktop. [nested]

## 4. OCR

Open an app with no accessibility tree (a Chromium page, an image viewer)
and find text on it:

```sh
hypranium text_find "Some visible words"
hypranium text_find "words" --window ADDR --exact
```

Expected: matches with `text`, `confidence`, `bounds` and `click_at` in
global logical coordinates, plus the `shot` id they map to. A miss exits 4
with a note, not an error. Slow (about 0.3 s per window) is normal. [live]

## 5. Semantic guards

1. Find a control, then act on it by name with an identity check:

   ```sh
   hypranium ui_find --window ADDR --name "Save"
   hypranium click_ui "Save" --window ADDR --expect-name "Save" --expect-role button
   ```

   Expected: the click is delivered; a mismatch refuses (exit 3) with the
   live identity it saw, and nothing is clicked. A password field is never
   read back. [live]

2. Wait and assert:

   ```sh
   hypranium wait_for ui --match "Saved" --timeout 5
   hypranium assert_state ui_present --window ADDR --name "Saved"
   ```

   Expected: the wait returns when the control appears (or exits 4 on
   timeout); `assert_state` prints `ok=... evidence=... detail=...` and exits
   4 when the condition does not hold. [live]

## 6. Browser bridge

```sh
hypranium browser install
hypranium browser status
```

Expected: `install` writes Chrome's native-messaging manifest (it needs the
hypruse-browser extension in Chrome/Chromium/Brave); `status` connects when a
browser with the extension is running. Then, from an MCP client, call
`browser_act` to navigate and `browser_eval` to evaluate JS in the page.
Apps launched with `app_launch` get `--force-renderer-accessibility`, so
their page content reaches `ui` too. [live] (only `status` was checked
without the extension installed; the full bridge is manual.)

## 7. Recording and frames

MCP tool `screen_record` (no CLI verb), then the `frame_diff` verb:

```sh
# from an MCP client: screen_record action=start path=/tmp/demo.mp4
# ... do something on screen ...
# from an MCP client: screen_record action=stop  -> path, size, seconds
hypranium frame_diff /tmp/demo.mp4
```

Expected: start refuses (with what to install) without `wf-recorder`; stop
returns the finalised mp4; `frame_diff` writes a contact sheet and prints the
motion trace. One recording at a time. Pass an explicit `path`: the default
lands in the session's runtime dir, which a nested session deletes at
shutdown. [live]

## 8. File chooser

```sh
hypranium file_picker /tmp/check.txt --save
```

Expected: the open chooser is filled with the path and confirmed. It never
answers a "replace file?" dialog; a missing chooser or an ambiguous confirm
button refuses with a reason. [live]

## 9. Indicator and panic stop

1. Waybar indicator (live mode only; follow `waybar/README.md`):

   ```sh
   HYPRANIUM_SESSION=live hypranium serve   # then act from a client
   ```

   Expected: the bar is hidden when idle, `● ULTRA` blue while observing,
   orange while controlling, amber while waiting on you. A nested session
   writes nothing. [live]

2. Panic stop:

   ```sh
   hypranium stop
   ```

   Expected: a running server shuts down safely and the bar goes idle; a
   keybind (`bind = SUPER SHIFT, BackSpace, exec, hypranium stop`) does the
   same. No tool call can be left holding a mouse button down. [live]

## What CI cannot cover

See `docs/research/headless-hyprland-ci.md`: a headless Hyprland on a vkms
card can exercise IPC, windows, capture, events and input in CI, but not the
real seat, a human's focus, the bar, the signed-in browser profile or the
file-chooser portal. Those stay manual steps above.
