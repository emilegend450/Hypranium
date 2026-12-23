# C4 - full project comparison: OCR, recording/frames, dialogs

Audit of `main` at `85cce8d` (repo `/home/emiligend450/hypranium`), read-only.
Source of truth: `docs/PRD.md` §5.1, §5.4, §5.5, §7, §3, §10.

## Scope and method

Read line by line in this checkout:

- `src/hypranium/ocr.py`, `src/hypranium/record.py`, `src/hypranium/dialogs.py`
- the tools `text_find`, `screen_record`, `frame_diff`, `file_picker`,
  `region_changed`, `window_layout` in `src/hypranium/server.py`, and their helpers:
  `_chooser_window`, `_chooser_frame`, `_chooser_modal`, `_window_now`,
  `_showing_fields`, `_fields_after_key`, `_set_chooser_location`,
  `a11y.confirm_button`, `a11y.is_file_chooser`, `shots.frame_delta`,
  `shots.wait_changed`, `hyprctl.layout_from`/`window_rect`/`overlap`.

Compared against:

- deskwright `~/.cache/deskwright` (Apache-2.0): `deskwright/ocr.py`
  (`tool_find_text`, `_parse_tsv`, `_match_phrase`), `deskwright/frames.py`,
  `deskwright/filechooser.py`, `deskwright/capture.py` (`tool_screencast`,
  `tool_frames`, `tool_region_changed`), `deskwright/headless.py` (skimmed:
  nested-session display setup, no OCR/record code).
- wf-recorder upstream `src/main.cpp` (fetched from
  `https://raw.githubusercontent.com/ammen99/wf-recorder/master/src/main.cpp`)
  for every flag used.
- tesseract 5.5.0 and ffmpeg/ffprobe as installed here, run for real.
- Hyprland IPC fields against the repo's own captured
  `tests/fixtures/desktop.json` (a real `hyprctl -j clients` dump).

Real checks run (not just reasoned about):

- `printf 'P6 ...' | tesseract stdin stdout --psm 6 tsv` - works, 12-column TSV
  header as `ocr.parse_tsv` assumes.
- `ocr.find` on a PNG rendered by ffmpeg `drawtext`: text found at global
  (144, 240) for a shot at origin (100, 200) with the word at image x=44 -
  the `global = origin + pixel/scale` mapping is exact.
- The ffmpeg contact sheet (`select=eq(n\,i)+...,scale=320:-1,tile=CxR`) and
  the motion graph (`tblend=all_mode=difference,signalstats,metadata=print`)
  run for real in `tests/test_record.py::test_a_real_ffmpeg_run_with_separators_in_the_out_dir`
  (ffmpeg is installed here, so it ran, not skipped). A partial tile at EOF
  still writes the sheet (checked with a 2-frame clip and a 4x3 tile).
- `TMPDIR=/dev/shm uv run pytest -q` -> **2684 passed, 6 skipped, 20 deselected**
  in 21.63 s. The 6 skips: MCP registry not published, 4 dialog tests that need
  a Lua interpreter (not installed), one marks test that needs ImageMagick.

## Per-file table

| file | verdict | evidence |
|---|---|---|
| `src/hypranium/ocr.py` | OK | Real tesseract run maps boxes exactly through the shot transform; TSV columns and `stdin` input verified against tesseract 5.5. One documented divergence (`exact` is case-insensitive), one UNVERIFIED branch (ImageMagick upscale). |
| `src/hypranium/record.py` | OK | `-f`, `-g "x,y WxH"`, `-o` all exist in wf-recorder's `main.cpp`; the ffmpeg commands run for real. Minor: recorder orphaned on SIGKILL, no per-dimension tile bound. |
| `src/hypranium/dialogs.py` | OK | Arm/end Lua is built only through `lua_str`, workspace selectors are validated, scopes are counted per workspace; the Lua itself is NOT executed here (no interpreter). `find_chooser` matches deskwright's heuristics except the tightened title fallback. One heuristic false positive. |
| `src/hypranium/a11y.py` `confirm_button` | SUSPECT | Returns "exactly one" confirm button from a walk that may have been truncated (`a11y.py:1717-1732`); `file_picker` then presses it. |
| `src/hypranium/shots.py` `frame_delta`/`wait_changed` | OK | Pure, injectable, 12 tests. The "a caret does not count" claim is stronger than the two-poll check actually proves. The wait can overshoot its timeout by one poll. |
| `src/hypranium/hyprctl.py` `layout_from` | OK | Pure assembly over real hyprctl fields; monitor by largest overlap. Grouped windows read as overlapping; `fullscreen` folds maximized in. |
| `server.py` `text_find` | OK | Registers the capture as a shot, reuses kept pixels, re-captures when none are kept, keeps the capture's note, honest no-tree/no-match text. |
| `server.py` `screen_record` | OK | Thin over `record.py`; clean refusal without wf-recorder; dry-run plan. Registered acting without `@_acting` (minor). |
| `server.py` `frame_diff` | OK | Inline sheet in image mode, the report otherwise; dry run plans without running ffmpeg. |
| `server.py` `file_picker` | SUSPECT | Never answers a follow-up dialog (early check `3187-3189`, loop `3206-3208`) - that holds. But it sends Return by sendshortcut to a chooser that may be XWayland and to a field never proven focused, and can press a confirm button from a truncated walk. |
| `server.py` `region_changed` | OK | Runs inside `_lock_released()` (`667`) as a registered wait (`6377-6379`); validates timeout/poll; delivers the after capture with the shot id. |
| `server.py` `window_layout` | OK | One batched `clients`+`monitors` read; changes nothing; re-arms the seat guard. |

## Findings

### Critical

None.

### Important

**I1. `file_picker` sends Return to a possibly XWayland chooser with no guard.**
`server.py:3172-3177`. The ctrl+L path refuses an XWayland chooser
(`server.py:3137-3139`), but the Return press afterwards has no such check.
`hyprctl.send_shortcut`'s own docstring says a sendshortcut only goes to an
XWayland window that is itself focused: "between two XWayland windows Hyprland
delivers to the focused one" (`hyprctl.py`, `send_shortcut`), and
`_set_chooser_location` refuses exactly this (`server.py:3015-3018`), as does
`_keyboard_in_background` (`server.py:2704-2705`).
*Why it matters:* the Return can land in the human's focused window - a
seat-safety break, the class of bug this project ranks first.
*Fix:* refuse the Return for `client.get("xwayland")` (or skip Return and only
press the AT-SPI confirm button), with the same message `_set_chooser_location`
uses.

**I2. `file_picker` presses Return without proving the field has keyboard focus.**
`server.py:3166-3177`. `a11y.set_text` writes the field through EditableText and
does not focus it; Return then goes to whatever control the app has focused.
The reference focuses the chooser first and types with keys, so its field is
the focused one (`~/.cache/deskwright/deskwright/filechooser.py:159-166`).
*Why it matters:* Return can activate an unrelated control (open the
currently selected file instead of the typed path).
*Fix:* after `set_text`, require `a11y.is_focused(bus, field[0], field[1])`
before Return; if not focused, `a11y.grab_focus` under the
`_focus_refusal` guard or skip Return and press only the confirm button.

**I3. `confirm_button` does not check that its walk was complete.**
`a11y.py:1717-1732`. `_Walk` can stop at `WALK_BUDGET` (`walk.truncated`), and
"exactly one found" is then not proven - a second Open/Save button may lie
unread. `file_picker` presses the single one it got (`server.py:3191-3195`).
*Why it matters:* the requirement is that a "replace file?" confirmation is
NEVER answered; pressing a confirm button while the tree was only partly read
is how that could happen.
*Fix:* `return found[0] if len(found) == 1 and not walk.truncated else None`.

### Minor

**M1. The chooser is never proven to be a file chooser.**
`dialogs.py:95-97` takes any window of a portal class; `server.py:3119-3131`
then proceeds with only a text-field check. A portal's colour picker or
screenshot dialog also belongs to that class and can have a text field and a
"Select" button. deskwright uses the same pid-based heuristic
(`filechooser.py:60-64`), but it only types, while this code also presses a
button. `a11y.is_file_chooser` already exists (`a11y.py:1680`).
*Fix:* use `is_file_chooser` to gate the confirm press (not necessarily the
typing), or at least report it in the result.

**M2. `_chooser_modal` fails open.**
`server.py:3088-3093` returns None when the frame cannot be read - "no modal"
and "cannot tell" are the same answer, and the code may then press the confirm
button (`3187-3189`, `3206-3208`).
*Fix:* distinguish unknown from absent and skip the button press when unknown.

**M3. "A blinking caret does not count" is not guaranteed.**
`shots.py:448-452` (doc) vs `460-479` (code), repeated at `server.py:647`. The
second capture is compared with the baseline only; if the baseline caught the
caret ON and both polls catch it OFF, a caret blink is reported as a change.
*Fix:* word it as the two-poll heuristic it is, or compare the two changed
captures with each other as well.

**M4. The wait can run past its timeout by one poll.**
`shots.py:460-479`: the deadline is checked only at the top of the loop, and
after a capture the body runs the extra "hold" sleep and capture without
checking it again. `region_changed` accepts timeout 0.2 with poll 5
(`server.py:652-655`), so a 0.2 s wait can block ~10 s.
*Fix:* clamp the sleep to the remaining time and re-check before the second capture.

**M5. `window_layout` counts group tabs and maximized windows as overlaps.**
`hyprctl.py:1299-1309`: windows in one group (tabs) share a rect by design and
are reported as overlapping, and `fullscreen` is `bool(c.get("fullscreen"))`
(`1297`), so a maximized window (`1` on Hyprland 0.42+) is labelled fullscreen.
*Fix:* skip pairs whose addresses are in each other's `grouped` (`hyprctl.py:901`
shows the field), and say `maximized` for state 1.

**M6. A SIGKILLed server leaves wf-recorder recording.**
`record.py:175-182`: the recorder stays in the server's process group with no
pid marker; the shutdown hook cannot run on SIGKILL, and nothing else stops it
(stale runtime cleanup only exists in nested mode).
*Fix:* start it in its own session, write its pid next to the runtime dir's, and
have the stale cleanup kill a bound recorder; or let it watch the server's stdin.

**M7. `ocr.match(exact=True)` is case-insensitive.**
`ocr.py:132-138` always lowercases; deskwright's exact mode is case-sensitive
(`deskwright/ocr.py:223-228`: `wanted = needle if exact else needle.lower()`,
`norm = s if exact else s.lower()`). `ocr.py:130` documents the new behaviour,
so it reads intentional - but `exact` no longer means exact case, and a
caller relying on it gets a different answer.

**M8. Tile bounds are only on the product.**
`record.py:356-357` refuses more than 100 tiles but allows `cols=100, rows=1`;
deskwright bounds each dimension to 1-8 (`capture.py:1573-1576`). A one-row
100-wide sheet is not what "contact sheet" means.

**M9. `screen_record` and `file_picker` lack `@_acting`.**
`server.py:594-596`, `3096-3098` vs e.g. `window_act` (`4141`). The kept
event-feed mark and `_action_gen` are not advanced when they act, so a later
`wait_for` can attribute events to the wrong action. Low impact (a recording or
a chooser press mostly does not move windows), same finding as for
`desktop_resize` in M2.

**M10. `_window_now` trusts a recycled window address.**
`server.py:3215-3217`. Hyprland addresses are heap pointers that a later
window can reuse (the comment in `_window`/`hyprctl.py` says so); after the
chooser closes, a new window at the same address reads as "chooser still
open".
*Fix:* compare a stable id (`stableId`) as well as the address.

## Attribution

- `ocr.py:6-12` and `record.py:10-16` carry the deskwright attribution with
  "Copyright 2026 deskwright contributors" and the Apache-2.0 URL;
  `THIRD_PARTY_NOTICES.md:33-245` carries the upstream LICENSE verbatim,
  including its appendix line "Copyright 2026 deskwright contributors"
  (matches `~/.cache/deskwright/LICENSE:190`).
- `dialogs.py` and the chooser helpers in `server.py`/`a11y.py` are
  hypranium's own code (inspired by deskwright's `filechooser.py`, not a
  literal port); no notice is owed for them.

## UNVERIFIED here

- ImageMagick upscale in `ocr.py:75-94` (`magick - -resize 200% png:-`): no
  ImageMagick on this machine, so the command could not be run; it degrades to
  no upscale on any failure.
- The GTK file-chooser field/button names and the ctrl+L behaviour
  (`server.py:3134-3160`, `a11y.confirm_button`): no way to open a real chooser
  in this environment.
- The Lua scope code in `dialogs.py:142-174` is built and string-checked, but
  never executed here (no Lua interpreter; 4 tests skipped).
- `focusHistoryID` in `dialogs.py:107-116` is a real clients field (the repo's
  own live fixture has it, `tests/fixtures/desktop.json:42`), but its exact
  ordering semantics are from Hyprland docs, not a live check.
- wf-recorder was verified from upstream source, not run (not installed here).

Counts: 0 Critical, 3 Important, 10 Minor.
Top 3: I1 Return to an XWayland chooser, I2 Return without focus proof, I3 confirm button from a truncated walk.
Verdict: ACCEPT AFTER FIXES - the OCR and recording ports are faithful and honest; the chooser confirm path is the one place that needs the safety guards its neighbours already have.
