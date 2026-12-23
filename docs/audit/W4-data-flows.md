# W4 - wiring: data flows between modules

- Date: 2026-12-22
- Repo: `/home/emiligend450/hypranium`, branch `main`, HEAD `85cce8d`
- Method: read every module that produces or consumes each value, traced the
  handoff end to end, compared the coordinate-carrying modules against the
  hypruse originals in `~/.cache/hypruse-base/src/hypruse/`, and ran the
  suite. No compositor, browser or wf-recorder on this machine, so anything
  that needs one is marked UNVERIFIED.
- Tests: `TMPDIR=/dev/shm uv run pytest -q` -> **2684 passed, 6 skipped,
  20 deselected in 20.94s**. The 6 skips are environment-only (no Lua
  interpreter, no ImageMagick, MCP registry not published); the 20 deselected
  are the `e2e`/`background` markers that need a live session.

## Method note on the hypruse originals

`shots.py`, `screenshot.py` and `events.py` are byte-identical to hypruse
0.17.0 apart from the package rename, message wording and thread name
(`diff ~/.cache/hypruse-base/src/hypruse/{shots,screenshot,events}.py
src/hypranium/`); `shots.py` adds only the region-wait primitives
(`frame_delta`, `wait_changed`, shots.py:404-482). So the pixel/scale
transform arithmetic itself is inherited, and this audit checked the
hypranium-side producers and consumers around it (server.py, ocr.py,
record.py, journal.py, cli.py, background.py, session.py, trust.py,
cli_state.py, browser.py).

## Per-flow table

| # | Flow | Producer | Consumer | Verdict | Evidence |
|---|------|----------|----------|---------|----------|
| 1 | Capture geometry + scale -> shot id | `screenshot.capture` (screenshot.py:506-626) | `_register_shot` (server.py:420-451), `shots.to_global` (shots.py:166-172) | OK | Exactly one transform: `origin=geometry[:2]`, `scale=image/logical`; `global = origin + px/scale`; the `-T` factor (`own_scale*applied`, screenshot.py:441) and the `-g` factor (`base_scale*applied`, screenshot.py:594) are each computed once. |
| 2 | Shot id -> `screen_zoom` | `zoom` (server.py:502-536) | `shots.to_global`, `shot.zoom_region` | OK | Image px converted once to global (525), then clamped in global space and re-captured as a region; `point` echoes the global point (533). |
| 3 | Shot id -> `text_find` OCR | `text_find` (server.py:539-594) | `ocr.find` (ocr.py:177-208) | OK | Reference PPM dims are proven equal to `shot.image` before use (shots.py:230-256); the no-pixels branch registers a NEW shot and OCRs that one (server.py:575-591), so boxes always map through the shot they name. One semantic widening: finding M3. |
| 4 | OCR boxes -> global click points | `ocr.locate` (ocr.py:159-174) | `pointer_act`, `click_ui`, operator | OK | `bounds.x/y` via `to_global`; `width/height` divided by `shot.scale`; `click_at` is the box centre. Downscaled captures fold the factor into `scale`, so no second division. |
| 5 | Region wait -> `region_changed` result | `shots.wait_changed` (shots.py:440-482) | `region_changed` (server.py:641-676) | **SUSPECT** | The wait captures `-o <monitor>` chosen at 661-665, but on change the tool re-captures with `region=""` (672-676), i.e. the focused monitor *now*. A monitor-focus change during the wait makes the returned shot a different monitor than the one waited on and than the `monitor`/`geometry` fields in the same reply. See M1. |
| 6 | Shot -> `pointer_act`/`click_ui` target checks | `shots.place_problem`/`stale_points` (shots.py:192-224, 362-401) | `pointer` (server.py:1931-1965), `click_ui` (2434-2522) | OK | Place is checked before any input, the pixel box is computed in image px from the global point (`_box`, shots.py:276-288) and compared with a settle pass, TTL 600 s (shots.py:47-49,151-163). A stale id is refused with a fresh capture (`_stale`, server.py:1579-1593). The CLI checks place only, which shots.py:19-21 and verbs.md document. |
| 7 | `marks` -> `ui_act(mark)` -> trust -> journal | `marks` (server.py:1356-1421) | `click_ui` mark branch (2365-2396), `trust.check_click_point`, `journal.journaled` | OK | Mark offsets are window-relative and re-anchored to the current `at`; TTL, class, size and window existence are checked; modal/auth/lock/covering guards run (2467, 2484-2493, 2514-2515); replay refuses a mark because the numbering is process state (cli.py:890-895). |
| 8 | socket2 events -> `wait_for`/`ui_wait` | `events.EventFeed` (events.py:178-267) | `wait_for` (server.py:5270-5340), `_ui_wait` | OK | `_WAIT_EVENTS` keys equal the `WaitEvent` literal and every event name exists in `events._SCHEMAS` (checked programmatically); `mark`/`used` bookkeeping and `complete_since` guard dropped-event gaps (server.py:1837-1848); `ui` waits read the tree, no event needed. |
| 9 | Event feed <-> `sequence` abort logic | `events.EventStream` (events.py:92-172) | `sequence` (server.py:5945-6022) | OK | Own-step events are excused by signature (5513-5542), and a focus-induced workspace switch is excused by reading `activeworkspace` afterwards and adding both name and address signatures (5206-5212, 5997-6006). |
| 10 | Journal entries -> `replay` -> CLI | `journal.journaled` (journal.py:401-453) | `cli.replay` (cli.py:966-1113) | OK | Records name the function; `_MCP_ALIASES` maps MCP names back (cli.py:844-845); `NOT_REPLAYED` tools are skipped with a note (journal.py:630-638); sequence steps carry `parent` and the wrapper is not replayed (journal.py:426-444, 649-654). |
| 11 | Redaction/digests -> replay | `journal.redact` (journal.py:284-302) | `cli.replay` (cli.py:1046-1054) | OK | A recorded `text` digest is detected and the run refuses before `--execute`; `HYPRANIUM_JOURNAL_TEXT` is the documented opt-in. Gap for non-`text` fields: finding M4. |
| 12 | `screen_record` -> `frame_diff` | `record.start`/`stop` (record.py:145-202) | `frame_diff` (record.py:339-396) | OK | The path crosses by string, `_last` is per process (documented), fps/frames come from ffprobe, `picks` is clamped to the clip (233-243). Estimate caveat: finding M5. |
| 13 | Background workspace allocation -> actions | `background.next_workspace` (background.py:162-198) | `launch` (server.py:4389-4425), `trust._confine_scope` (trust.py:125-172) | OK | Selector strings are compared through `matches`/`workspace_ref` on both sides, and `_shown_workspaces` blocks on-screen targets. The `[workspace name:x silent]` rule syntax is UNVERIFIED (needs Hyprland). |
| 14 | Trust guard results -> tool result/journal/dry-run | `trust.guard_*`, `background.refuse` | `_one_at_a_time` (server.py:6285-6328), `journaled`, `verbs.run` (verbs.py:559-620) | OK | Refusals keep their reason as `ToolError`; a stale-shot refusal returns its fresh capture as content (6310-6311); the journal records the refusal before that; dry-run barriers in input/hyprctl/clipboard stop unplanned paths (journal.py:94-105). |
| 15 | Nested session env swap -> host/nested paths | `session.NestedSession` (session.py:251-509) | `safety`, `indicator`, `browser`, `cli_state`, `hyprctl`, `shots` | OK | `host_runtime_dir()` (session.py:76-86) keeps the beacon and browser socket on the host; captures, CLI state and the journal counter use the nested runtime dir; `stop()` restores every saved variable (session.py:405-411). |
| 16 | Browser snapshot/tab ids | `_remember_snapshot` (server.py:4837-4842) | `browser_act` click/type (server.py:4942-4989) | OK | Snapshot ids resolve to a profile/tab before use, and the extension owns staleness (`stale_snapshot` is mapped to a retry message, server.py:4866-4868). |
| 17 | CLI state across verbs | `trust/shots/marks` export (trust.py:93-98, shots.py:488-498, server.py:1316-1343) | `verbs.run` restore (verbs.py:601), `cli_state.save` (cli_state.py:191-219) | OK | One file per compositor instance, JSON round-trip normalised before comparison, merge under `flock`, shot ids allocated under the same lock (cli_state.py:107-126). |

Flows audited: **17** - 16 OK, 1 SUSPECT, 0 BROKEN.

## Findings

No Critical or Important findings. All six are Minor.

### M1 - `region_changed` can deliver a capture of a different monitor than it waited on

- File: `src/hypranium/server.py:661-676` (the wait target chosen at 661-665; the delivered capture at 672-676 with `region=region`, which is `""` in the default case).
- What: with no region, the tool waits on the monitor that was focused when it started (`grim -o <name>`), but on a change it calls `_deliver_capture(region="")`, which captures whichever monitor is focused *then*. The `monitor` and `geometry` fields merged from `where` (664-665, 674-675) still describe the first monitor. Focus can change during a wait of up to 300 s, in live mode or inside a nested desktop.
- Why it matters: the returned shot id, image and change statistics can belong to different targets in one reply, so an agent that reads "monitor A changed" and clicks a point of the image may act on monitor B. The image itself is still a valid shot of B with a correct transform, so clicks from its pixels are not mis-scaled - only the evidence is mislabelled.
- Suggested fix: capture the waited region explicitly on change, e.g. build the region from the monitor's `logical_rect` at start and pass `region=f"{x},{y},{w}x{h}"` (or keep an `-o` path for the delivery), so the image, the `where` fields and the wait are the same target.
- Status: code-read; a live race, so UNVERIFIED by test.

### M2 - a failed post-change capture drops the change evidence

- File: `src/hypranium/server.py:672-676`.
- What: `_deliver_capture` can raise (grim error, monitor gone, session locked). The `wait_changed` result (`changed`, `waited_seconds`, `polls`, `change`, `best`) is then never returned; the caller gets only the capture error.
- Why it matters: the expensive part - up to 300 s of polling that detected a change - is lost, and the agent cannot tell "changed but I could not capture it" from "nothing happened". The timeout path (669-671) does return its evidence, so the two outcomes are inconsistent.
- Suggested fix: wrap the delivery; on failure return `{**result, **where, "capture_error": str(exc)}` instead of raising.

### M3 - `text_find --shot` searches the whole window for a window-scoped zoom

- File: `src/hypranium/server.py:575-583` (`if sh.window: window = sh.window`).
- What: when the shot's pixels are not kept (every CLI verb, and read-only mode), a shot with a window re-captures the window - even when the shot is a `zoom` whose box is much smaller than the window. The comment says "read-only mode keeps none", but a CLI verb also keeps none (server.main sets `shots.keep_pixels` only for the serving process).
- Why it matters: `hypranium text_find "x" --shot sN` can match text outside the zoomed area and chooses PSM by the new full-window shot, so the same shot id gives different OCR results from the MCP server (which reuses the kept pixels) and from the CLI. Coordinates still map correctly through the new shot, so this is a result-quality mismatch, not a wrong click.
- Suggested fix: prefer the exact box when the shot has one: capture `region=f"{origin[0]},{origin[1]} {size[0]}x{size[1]}"` for `zoom`/`region` shots, and use `sh.window` only for `window`/`marks` kinds.

### M4 - `browser_eval`'s expression is journaled verbatim

- File: `src/hypranium/journal.py:284-302` (redacts only dict keys named `text`); `src/hypranium/server.py:5014-5047` (the `expression` argument).
- What: `browser_eval(action="evaluate", expression=...)` records the JavaScript source in the journal. The redaction is key-name based, so `text` is digested but `expression` is not - even though an expression can hold a credential (``...value='hunter2'``), which is exactly the case the `text` redaction exists for.
- Why it matters: the journal is an on-disk audit trail (0600, but long-lived and rotated), and the tool is explicitly documented as able to touch password fields. `click_ui(text=...)` and `key_act(text=...)` are digested; `browser_eval` is the one acting text-carrying argument that is not.
- Suggested fix: digest `expression` like `text` (add it to the key set in `redact`), or document in the tool/journal that expressions are recorded verbatim. Replay needs no change: `browser_eval` is `NOT_REPLAYED`.

### M5 - `frame_diff` can name a tile frame that does not exist

- File: `src/hypranium/record.py:217-243` (estimate and picks), `src/hypranium/record.py:361-372` (`tiles` and `source.frames` built from the estimate).
- What: for a fragmented mp4, `frames` is `round(duration * fps)` (228), which can round one past the real last frame. `picks` clamps to that estimate, not to the clip, and `tiles` is built from the requested numbers, not from what ffmpeg selected. A last number past the end matches nothing in `select=`, so the sheet has one fewer tile than `tiles` claims.
- Why it matters: the reply is the agent's map from tile to frame/time; a phantom tile shifts or blanks the last entry. Low impact (one tile), but it is exactly the "report what happened, not what was asked" rule the module follows elsewhere.
- Suggested fix: derive `frames` conservatively (`math.floor(duration * fps)` when `nb_frames` is absent) or drop numbers ffprobe cannot confirm (`ffprobe -count_frames`), and build `tiles` from the numbers actually selected.

### M6 - address-keyed caches can survive into a different window (inherited)

- File: `src/hypranium/trust.py:61` (`_owned`), `src/hypranium/background.py:272-288` (`_enrolled`/`_unenrollable`).
- What: both sets key windows by address alone, but the codebase itself documents that Hyprland reuses addresses after a window closes (hyprctl.py:872-885, verbs.md "Addresses get reused"). A closed agent-launched window's address may later belong to the human's window; `HYPRANIUM_CONFINE=launched` would then treat it as in scope, and `_freshen` would skip frame enrollment for it.
- Why it matters: for `launched` confinement this is a trust-boundary edge; for enrollment it is only a missed optimisation. Both predate this project's changes (`_owned` and `_enrolled` are inherited from hypruse/background.py).
- Suggested fix: store `(address, stableId)` or re-verify the owning window before leaning on a remembered address (as `_prune_owned` already does in `cli_state.py:144-155`).
- Status: UNVERIFIED - address reuse needs a live compositor; not testable here.

## Verified as consistent (no finding)

- One coordinate space: window `at`/`size`, cursor, monitor `logical_rect`, AT-SPI window-relative extents + window origin, scrollbar extents + window origin, marks offsets + window origin, and shot `origin`/`scale` all meet in global logical pixels; each conversion is applied exactly once on each path read (screenshot.py:506-626, server.py:420-467, 1044-1071, 1656-1706, shots.py:166-172, a11y.py:643-669, 1214-1257).
- Shot ids cannot silently outlive the desktop: existence, TTL, window identity (`stableId`), window rect, monitor layout/scale/workspace, and (server only) the pixels around the target are all checked before a point is used (shots.py:151-163, 192-224, 362-401; server.py:1605-1618).
- The journal is one-way safe into replay: digests cannot be typed, marks cannot be resolved, shots cannot be reused, and `in NOT_REPLAYED` tools are skipped with a note instead of aborting or re-running (journal.py:630-654, cli.py:879-905, 1046-1054).
- No actor can double-run through a wrapper: `window_act`/`workspace_act` call `_hypr_action` directly, so one MCP call writes one act entry; sequence steps are the only nested entries and carry `parent` (server.py:4140-4214, journal.py:426-444).
- Nested/private vs host runtime values are split on purpose and consistently: beacon and browser socket on the host, captures/CLI state/journal counter in the nested dir, all restored on teardown (session.py:76-86, 391-411; safety.py:46-51; browser.py:100-106).

Counts: 17 flows audited - 16 OK, 1 SUSPECT, 0 BROKEN; findings 0 Critical, 0 Important, 6 Minor; tests 2684 passed, 6 skipped, 20 deselected.
Top 3 findings: M1 region_changed monitor mismatch (SUSPECT flow); M4 browser_eval expression journaled verbatim; M3 text_find widens a window-scoped zoom to the whole window.
Verdict: PASS - the wiring is sound; schedule M1-M5 as small follow-ups, and treat M6 as a live-session check.
