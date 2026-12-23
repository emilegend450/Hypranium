# W2 - Trust and safety wiring across every acting tool

- Repo: `/home/emiligend450/hypranium`, branch `main`, HEAD `85cce8d`
- Date: 2026-12-22
- Auditor scope: `trust.py`, `safety.py`, `env.py`, `journal.py`, and every acting tool in `server.py`
- Reference: `docs/PRD.md` §9 (safety model) and the hypruse base at
  `~/.cache/hypruse-base/src/hypruse/` (`trust.py`, `safety.py`, `wire.py`, `server.py`)
- Environment: Ubuntu 26.04/GNOME, no Hyprland session, no browser, no wf-recorder.
  Unit tests and fakes are the ceiling; nothing here was live-tested against a compositor.

## Test run

`TMPDIR=/dev/shm uv run pytest -q` (run twice, same result):

```
2684 passed, 6 skipped, 20 deselected in 22.89s
```

- 6 skipped: registry publish pending (test_cli), no Lua interpreter (4 in test_dialogs),
  no ImageMagick (test_marks).
- 20 deselected: `addopts = -m 'not e2e and not background'` in `pyproject.toml` - the live
  seat/Hyprland tests cannot run here.

## Working tree moved during the audit

The audit was assigned against HEAD `85cce8d`, and the code was read from a clean tree at that
commit. While the report was being written the shared checkout changed underneath it: HEAD is
now `1d3963e` (two CI-only commits) plus ~820 uncommitted lines across 36 files, with
`server.py`, `record.py`, `journal.py`, `session.py` and tests still being edited at 02:25-02:27
PST. Another worker is fixing findings from other audits in the same tree, so per-finding line
numbers may drift and some findings may already be addressed.

Spot re-check against the live tree at 02:27 (not exhaustive, the tree was still moving):
I1 (`screen_record` guards), I2 (`file_picker` auth guard), I5 (`trust._seat_at`) and M3
(`wire.SEAT_ENV`) were still present; M5's `expression` half has since been redacted in
`journal.py` (the `evaluate` result is still recorded verbatim); M7's missing `@_acting` on
`screen_record`/`file_picker`/`clipboard` and M10 (`init_marking` under READONLY) were still
present. Re-verify against the final tree before fixing.

## Method

Read in full: `docs/PRD.md`, `server.py` (all 6452 lines), `trust.py`, `safety.py`, `env.py`,
`journal.py`, `background.py`, `session.py`, `record.py`, `screenshot.py`, `indicator.py`,
`cli_state.py`, the trust-relevant parts of `a11y.py`, `hyprctl.py`, `input.py`, `wire.py`,
`verbs.py` and `cli.py`. Diffed `trust.py`, `safety.py` and `wire.py` against the hypruse base
to separate inherited behaviour from fork changes. Cross-checked the guard order of each tool
against its nearest equivalent and against PRD §9.

`trust.py` is the base file with renames plus the `HYPRUSE_*` fallback (diff shows no logic
change beyond `env.get`); `safety.py` differs only in the beacon's path and name (host runtime
dir, `beacon.json`). So trust-layer regressions would come from server wiring, not from
`trust.py` itself.

## Per-tool table

Acting tools registered over MCP (`server.build_app`), plus the CLI-only `hypr`.
Guard abbreviations: SG seat, SL session-lock, CF confinement, BG background guarantee,
AG auth guard, MK mark, J journal, DR dry-run.

| Tool | Guards it runs | Verdict | Evidence |
|---|---|---|---|
| `pointer_act` (`pointer`) | SG (1959, skipped for coordinate-less `up`), pointer background policy (1961), SL (1979, non-move), `guard_pointer` per action (2000/2013-14/2024/2033/2047), layer warning, shot staleness, J, DR plan before every hinput call | OK (documented skips) | `move` and the ending `up` skip SL/CF/AG by design (1928, 1987-94, 2044-51); see M2 |
| `key_act` (`keyboard`) | SG 2130, BG decision 2149/2153, SL 2162, keyboard-layer 2164, CF/AG/password 2175-2181, J, DR 2219, seat re-baseline 2246. Background path: CF/AG/SL 2762-64, password refusal 2800, XWayland refusal 2913, DR 2915 | OK | `_keyboard_in_background` is a full parallel chain |
| `ui_act` (`click_ui`, incl. `value`/`text` via `_set_control`) | SG 2351, modal scope 2467, BG decision 2472/2474, `check_free` 2483, CF 2484, AG 2485, SL 2491, covering-layer 2492, click-point 2493, J, DR 2494, re-check after focus 2514-15, seat re-baseline 2517. Background: CF/AG/SL 3250-52; set: CF/AG/SL 3342-44 | OK | Strongest chain in the file; guards run before the focus dispatch, and again after it |
| `window_act` / `workspace_act` (`_hypr_action`) | BG refusals under guarantee 4032-44, CF `guard_client` 4060/4068, SG only for the active-default actions 4062, floating/geometry checks, on-screen refusals, held-button refusal 4085-86, J, DR 4088, seat re-baseline 4136 | SUSPECT | No AG and no SL; address-targeted actions skip SG then absorb the human's focus move into the baseline (M1) |
| `app_launch` (`launch`) | `refuse_argument` 4388, agent-workspace requirement 4399 (guarantee only), on-screen refusal 4402-09, `_confine_allows` only in the agent-workspace pick 4411-24, held-button placement refusal 4441-63, J, DR 4465, `note_launched`/`calm` 4480/4532, conditional seat re-baseline 4540 | SUSPECT | Under `HYPRANIUM_CONFINE` an arbitrary command is executed and `workspace=` is not restricted to the scope (I3) |
| `use_bind` | SG 5090, `guard_use_bind` 5091 (refuses under CONFINE and guarantee), bind lookup, `refuse_argument` 5110, held-button 5111, J, DR 5113, seat re-baseline 5116 | OK | The model for unscopable channels: refuses under confinement |
| `sequence` | Per-step tools' own chains; whole-batch argument pre-check 5936; shot pre-check 5937; guarantee checks for hypr steps 5985-90; `background` propagation 5980-81; J | OK | Not itself guarded, by design: every step runs its tool |
| `screen_record` | None (only `safety.touch` 610/613); DR only inside `record.start` (record.py:168) | MISSING GUARD | No SL, CF, AG, BG. `screenshot` refuses window captures while locked (screenshot.py:535-44) - recording does not (I1) |
| `file_picker` | CF 3121, SL 3122, modal-dialog refusal 3125-30, password-role field check 3160, J, DR 3140/3162 | SUSPECT | No AG and no SG; drives any named window by a11y text + Return + confirm button (I2) |
| `browser_act` | SG 4927, SL 4928, CONFINE refusal for acting 4929-33, guarantee refusals 4934-41, J, DR 4964, seat re-baseline after `activate` 4999 | OK | Reads (`tabs`, `snapshot`) stay available under confinement |
| `browser_eval` | SG 5050, SL 5051, CONFINE refusal 5052-57, guarantee refusal 5058-61, J, DR 5062-70 | OK (guards) | `evaluate` can read password fields by design (docstring 5045-47) and its result is journaled verbatim (M5) |
| `clipboard_io` | Opt-in registration only; J kind split; DR for write 4805 | SUSPECT | No CF/SL/BG/AG; unscopable global read/write passes under confinement and while locked (I4) |
| `desktop_resize` | Size range, nested-only, refuses with windows open, DR through `session.resize` | OK | Nested-only; no human desktop is touched. Minor: no `safety.touch` |
| `hypr` (CLI only) | Same body as `window_act`/`workspace_act` (4169) | SUSPECT | Same as M1 |

Observe tools: `desktop_state`, `window_layout`, `screen_shot`, `screen_zoom`, `region_changed`,
`frame_diff`, `text_find`, `ui_tree`, `ui_find`, `marks`, `binds`, `ui_wait`, `assert_state`,
`health_check`, `session_status`. Read-only registration is exactly this set
(`_OBSERVE_TOOLS`, 6181-83; test_readonly asserts it). `clipboard_io` is double-gated (opt-in,
never read-only).

## Findings

### Critical

None. No default-configuration bypass of the always-on guards, the read-only surface, the
dry-run barriers or the background guarantee was found.

### Important

**I1 - `screen_record` records what the session lock hides, and is exempt from every trust layer**
- Where: `server.py:595-615`; `record.py:147-184`.
- What is wrong: `record.start` resolves a monitor/region/window and starts wf-recorder with no
  `trust.session_locked()` refusal, no `guard_client`, no auth check on a window target, and no
  background/guarantee consideration. `screenshot` refuses window captures while locked
  precisely because they "would show what the lock screen hides" (`screenshot.py:535-544`).
  A window recording started before or during a lock keeps writing that window's content to an
  mp4; a monitor recording writes the lock screen itself.
- Why it matters: this is the only capture channel with no lock refusal, and it persists the
  capture to disk (the screenshot path at least returns one frame). The `AUTH_GUARD` trust layer
  is also bypassed for a recording aimed at an auth dialog.
- Suggested fix: in `screen_record`, refuse `action='start'` while `trust.session_locked()` for
  `target='window'` (same message as `screenshot`), and run `trust.guard_client`/`guard_auth_client`
  when a window is named (it can be resolved before the recorder starts). Decide explicitly
  whether monitor recording while locked should be refused too - the screenshot tool allows it,
  but a recording captures the credential prompt over time.

**I2 - `file_picker` can drive an authentication dialog: no auth guard**
- Where: `server.py:3121-3122` (`guard_client`, `guard_session_lock` only).
- What is wrong: `file_picker(window=...)` accepts any window address and then sets a text
  field, presses Return and presses the window's confirm button through accessibility - exactly
  the "drive a dialog" pattern the auth guard exists for. `keyboard` and `click_ui` both call
  `guard_auth_client` (2175-76, 2484-85, and 2762-63 in the background path); `file_picker`
  does not, and has no `allow_auth` parameter. The only incidental defense is the
  password-role check on the location field (3160), which does not cover a non-password auth
  field and does not run for the button press.
- Why it matters: `HYPRANIUM_AUTH_GUARD` defaults ON and its stated job is to keep the agent out
  of polkit/keyring/Hyprland permission dialogs. A named window is the only way in, but the
  agent chooses the argument, and the guard is the designed boundary, not the heuristic.
- Suggested fix: resolve the chooser and call `trust.guard_auth_client(client, False)`
  (unconditionally - this tool has no consent path), plus `trust.guard_seat()` for symmetry.

**I3 - `app_launch` under `HYPRANIUM_CONFINE` runs an arbitrary command and can place it outside the scope**
- Where: `server.py:4395-4424`, `4431`, `4464-4469`; `trust.py:202-220`.
- What is wrong: under confinement, `use_bind` is refused wholesale because it "dispatches the
  bind's action verbatim (exec, focuswindow, ...), an arbitrary compositor action that cannot
  be scoped to a window, so it is an escape hatch out of any confinement". `launch` dispatches
  `exec` with the agent's command - the same class of action - and is not refused. The
  confinement scope only narrows the *automatic* agent-workspace choice (`_confine_allows`,
  4411-24, 4603-10); with an explicit `workspace=` in automatic mode there is no scope check
  at all, and the launched process itself runs with the user's full rights and can call
  `hyprctl` regardless of where its window lands.
- Why it matters: a confinement the agent can leave by launching a program is not a
  confinement. This is inherited from hypruse, but the CONFINE rationale is already written
  down for `use_bind` in this repo, so the inconsistency is real.
- Suggested fix: at minimum refuse a `workspace=` outside the explicit confinement scope in
  every mode, and document or refuse `exec` under `HYPRANIUM_CONFINE` the way `use_bind` is
  refused (e.g. allow only launches placed on in-scope agent workspaces, with the limitation
  stated). The guarantee already documents "app_launch runs its command as given" in the
  instructions, so this is a policy ruling the owner should make.

**I4 - `clipboard_io` is an unscopable global channel that passes under confinement and while locked**
- Where: `server.py:4787-4809`.
- What is wrong: `clipboard` reads/writes the session-wide clipboard with no confinement, lock, background or auth handling. Under `HYPRANIUM_CONFINE` it passes where a browser tab (also unscopable) is refused (4929-33), and while the session is locked it can read the clipboard - which is exactly where a password just copied/pasted at the lock prompt lives. A write also changes the human's desktop state under the guarantee.
- Why it matters: the clipboard is the highest-value unscopable channel on a desktop (password managers copy into it). The tool is opt-in (`HYPRANIUM_CLIPBOARD=1`) and inherited from hypruse, but the assignment's rule - an unscopable channel must refuse, not pass - applies squarely.
- Suggested fix: call `trust.guard_session_lock(False, False)` (refuse) and refuse under an explicit confinement scope, like `browser_act` does; decide whether a read under the guarantee should be allowed.

**I5 - `guard_pointer` cannot see a pinned window whose workspace record is not visible**
- Where: `trust.py:229-240` (`_seat_at` filters clients to `visible_workspaces`), used by `guard_pointer` (271) and `other_window_at` (468-489); contrast `_would_cover` (517-521), which explicitly counts pinned windows from the full client list.
- What is wrong: Hyprland draws a pinned window on every workspace, but `hyprctl clients` reports the workspace it was pinned on. `_seat_at` drops any client whose workspace is not currently shown, so a pinned out-of-scope (or auth-class) window floating over the click point is invisible to `guard_pointer`'s confinement and auth checks. `click_ui`'s `check_click_point` handles pinned windows correctly - the two guards disagree inside the same file.
- Why it matters: `HYPRANIUM_CONFINE` is a boundary; a click that lands on a pinned out-of-scope window is a boundary bypass. Precondition is narrow (a pinned window over the point), but pinning is a normal Hyprland feature and the fix is small.
- Suggested fix: in `_seat_at`, include clients with `pinned` true (or simply use all mapped clients, as `_click_scene` already does for click_ui). Live rendering of pinned windows is UNVERIFIED here (no Hyprland session), but the project's own comment at server.py:3752-54 states pinned windows show on every workspace.

### Minor

**M1 - `window_act`/`workspace_act`: no auth or lock guard, and the seat baseline absorbs the human's focus move**
- Where: `server.py:4045-4068`, `4136`.
- Target actions call `guard_client` but never `guard_auth_client` (so `focus_window`/`close_window` on a polkit dialog is allowed) and never `guard_session_lock`. Address-targeted actions deliberately skip `guard_seat` but then call `trust.remember_seat()` unconditionally, so a human focus change that happened during the call becomes the new baseline and the next STRICT check cannot see it.
- Fix: add `guard_auth_client` for target actions; re-baseline only when the action actually changed the seat, or leave the strict baseline alone for actions that skipped the seat guard.

**M2 - `pointer`: `move` and the ending `up` skip the session-lock, confinement and auth guards**
- Where: `server.py:1928`, `1958-59`, `1973-79`, `1987-94`, `2044-51`.
- Documented ("a move only repositions the cursor"), and the ending `up` must be able to end a hold. The edge that is not covered by the rationale: with `background=false` a `move` is allowed over an auth dialog or out-of-scope window; with focus-follows-mouse a move is a focus change, not just a cursor move. On a lock, only a move is allowed - acceptable.
- Fix: run `guard_pointer` for `move` too (it already resolves the point), or at least the auth check.

**M3 - `HYPRUSE_SEAT` is not accepted as a fallback**
- Where: `wire.py:48` (`SEAT_ENV = "HYPRANIUM_SEAT"`), `wire.py:225`; `env.py:1-17`; base `wire.py:48` uses `HYPRUSE_SEAT`.
- `env.py` promises every setting keeps working under its old name, and PRD §9 asks for the `HYPRUSE_*` fallback. `wire.py` reads `os.environ` directly, so an existing hypruse setup that routed the virtual pointer to a named seat silently falls back to seat 0 - the human's seat - after the rename. Multi-seat is rare, but this is the one fallback that is missing entirely (and it changes which seat the agent drives).
- Fix: `SEAT_ENV` resolution through `env.get("SEAT")`, or try `HYPRANIUM_SEAT` then `HYPRUSE_SEAT`.

**M4 - `env.get` treats an empty `HYPRANIUM_*` value as "set" and shadows the legacy value**
- Where: `env.py:12-17`.
- `HYPRANIUM_CONFINE=""` plus `HYPRUSE_CONFINE=class:foo` disables confinement; same for `READONLY`, `AUTH_GUARD`, `STRICT`, `DRYRUN`. An exported empty variable is common in wrapper scripts. This is arguably intended ("the new name wins"), but it is the one case where the fallback changes security semantics silently.
- Fix: treat `""` as unset for fallback purposes (or document the precedence explicitly in `env.py` and the PRD).

**M5 - `browser_eval(action='evaluate')` journals the evaluated value verbatim**
- Where: `server.py:5071-5074`; `journal.py:394-397`.
- The docstring already warns that `evaluate` is arbitrary code that can read password fields (5045-47). The value it returns is an `act` result, so the journal keeps its first 240 chars - a password read by the expression lands on disk, against the "password fields are never journaled" rule. Not fixable by the auth guard; fixable at the journal boundary.
- Fix: for `browser_eval`, record a length/summary instead of the raw value (or redact it like `text`). Note: an in-flight uncommitted change already digests the `expression` argument; the evaluated RESULT is still recorded.

**M6 - Dry-run accepts some calls the real run refuses**
- Where: `server.py:2820-2838` (`_keyboard_in_background` ctrl+L branch returns its plan before the post-ctrl+L password/chooser refusals), `4964-4968` vs `4824-4834` (`browser_act` dry run never validates `profile` against the connected sockets), `3140` vs `3151-3161` (`file_picker` dry run returns before the "shows no text field" refusals).
- Why it matters: the repo states the rule itself ("a rehearsal that says yes to a call that can never run proves nothing", 5063-65; "the reads that can refuse come before the dry run", 3340-41), and these are the remaining places it does not hold. Fix: run the local, non-connecting checks before returning the plan.

**M7 - `file_picker`, `screen_record` and `clipboard` are acting tools without `@_acting`**
- Where: `server.py:3096`, `595`, `4787`; `_note_action` 1800-1811; `_recalled_control` 869.
- Consequence: `_action_gen` is not bumped and the kept-feed mark is not reset for these calls. A `ui_act` right after a `file_picker` can press from a read that predates the chooser being filled (`_recalled_control` only checks the generation counter and Hyprland events), and `wait_for` can consume their events as "already". Not a boundary, but the "any acting call forgets the remembered read" invariant is false for them.
- Fix: add `@_acting` (file_picker and screen_record are journaled act already).

**M8 - Two servers share one beacon file; the kill switch reaches only the last writer**
- Where: `safety.py:89-95`; `server.py:6437`; `cli.py:616-630`.
- `main()` calls `safety.init()` unconditionally, so two MCP servers (e.g. a live one and a nested one, or two nested sessions) overwrite `$XDG_RUNTIME_DIR/hypranium/beacon.json`; `hypranium stop` then targets only the beacon's pid. `pkill -f hypranium` still gets both. The beacon was designed as "anything can watch it" but not for N writers.
- Fix: merge/keep a pid list, or refuse a second server (the replay path already does this check in `_take_beacon`).

**M9 - `cli_state` says losing its file means "more refusal, not less", but the strict seat baseline fails open**
- Where: `cli_state.py:6-10`, `17`; `trust.py:1003-1025`.
- `guard_seat` is a no-op until something has remembered a seat. If the state file is lost/corrupt/from another instance, `restore_state` installs `cursor=None` and the next CLI action under `HYPRANIUM_STRICT` runs unguarded. That is the same state as a process's first action, so it is inherent - but the docstring's claim is wrong for this one consumer and could mislead a future fix.
- Fix: correct the comment (or, if desired, make a missing baseline under STRICT refuse until a `desktop` read re-arms it).

**M10 - Read-only mode still dispatches a compositor config change when `HYPRANIUM_MARK` is set**
- Where: `server.py:6442`; `trust.py:1043-1065`.
- `trust.init_marking()` runs in `main()` regardless of `READONLY`, and installs a windowrule (`border_rule`). Read-only mode promises the agent "cannot ... rearrange anything in this mode". A border color is not a rearrangement, but it is a write to the compositor's config performed by a read-only session.
- Fix: skip `init_marking()` when `READONLY` (or rule that marking is an allowed exception and say so in the read-only instructions). The same dispatch also runs under `HYPRANIUM_DRYRUN`, since `eval_lua`/`keyword` are deliberately not dry-run-barriered.

## Cross-check against PRD §9 and the hypruse trust model

- Trust layers kept with fallback: READONLY, CONFINE, AUTH_GUARD, STRICT, MARK, JOURNAL, DRYRUN all go through `env.get` (`trust._flag`, `journal._flag`, `verbs._flag`, `cli`). The one exception is `HYPRUSE_SEAT` (M3). Verified with a diff against `~/.cache/hypruse-base`: `trust.py` has no logic change beyond renames and `env.get`; `safety.py` only relocates the beacon to the host runtime dir and renames it.
- Beacon + kill switch in nested mode: `safety.state_path()` uses `session.host_runtime_dir()`, which returns the saved host `XDG_RUNTIME_DIR` while the nested session has replaced it (`session.py:76-86`), and `main()` starts the nested session before `safety.init()` (`server.py:6432-6437`). `hypranium stop`/`_take_beacon` use the same path, and the Waybar beacon script reads `$XDG_RUNTIME_DIR/hypranium/beacon.json` from the human's shell. Covered by `tests/test_safety.py::test_the_beacon_stays_in_the_host_runtime_dir`. The indicator (`state.json`) is correctly suppressed in nested mode (`indicator.py:61-62`).
- Seat baseline after focus-changing actions: `remember_seat()` runs after `keyboard`, `click_ui`, `hypr`, `use_bind`, `browser_act activate`, non-ending pointer actions, captures and UI reads; ending `up` and background a11y paths intentionally do not re-baseline. STRICT across CLI calls is carried by `cli_state` (with M9's caveat). Background actions that open a dialog can leave the baseline stale and cause a fail-closed refusal on the next action - annoying, not unsafe.
- Dry run vs real path: every effect boundary is barriered (`input.py`, `hyprctl.dispatch`, `clipboard.write`, `record.start`) and all tools return their plan before the effect; guards run before the plan. Remaining divergence: M6.
- Read-only surface: exactly the 15 observation tools (`build_app` 6372-6385, test_readonly), acting tools absent, clipboard never present.
- Password handling: `a11y.element_value` never reads role 40 (`a11y.py:102`, `703-730`); set/click/type paths read back only lengths (`_shown`, `_text_read_back`, `_typed_over_read_back`); `file_picker` refuses a password location field. Journal redaction digests every `text` key at any nesting depth (`journal.py:284-306`, tested). The one leak is M5.
- Background guarantee: every acting tool either refuses or takes the background path under `HYPRANIUM_BACKGROUND=1`; verified tool by tool above. `launch`'s arbitrary command is documented as the agent's responsibility in the guarantee instructions (`server.py:166-69`) - I3 is about CONFINE, not the guarantee.

## UNVERIFIED (needs a live Hyprland session)

- Pinned-window rendering and the `_seat_at` blind spot (I5): code evidence is solid, live hit-testing not tested.
- `sendshortcut` behaviour that makes background key paths safe without `guard_keyboard_layer` (the code's argument: it delivers to the named surface). No compositor here to test.
- Session-lock detection (`hyprctl locked`, `/proc` scan) and whether the clipboard is readable while locked (I4): inferred from Wayland architecture, not tested.
- wf-recorder behaviour for `screen_record` (I1): the tool is not even installed here.
- `HYPRANIUM_SEAT` multi-seat routing (M3): no second seat exists in this environment.

## Counts

Tools audited: 15 acting (14 MCP + `hypr` CLI-only), plus the read-only surface,
the beacon/kill switch and the seat baseline. Core modules: `trust`, `safety`, `env`, `journal`.

Counts: Critical 0, Important 5 (I1-I5), Minor 10 (M1-M10).
Top 3 findings: 1. `screen_record` has no session-lock or trust guards (records what the lock hides). 2. `app_launch` escapes `HYPRANIUM_CONFINE` with an arbitrary exec. 3. `file_picker` can drive an authentication dialog (no auth guard).
Verdict: trust wiring is broadly sound (read-only surface, dry-run barriers, journal redaction, host-reachable beacon, seat baselines), but NOT CLEAN: the 5 Important guard-consistency holes on secondary channels should be fixed before W2 is closed.
