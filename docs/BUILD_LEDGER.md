# Build ledger - Hypranium

Orchestrator recovery map. Subagent hard limit: 10 for the whole build.

## Budget

| Seat | Agent | Job | Reused for |
|---|---|---|---|
| S1 | general | M0+M1 implementer | M0/M1 fix rounds |
| S2 | explore | M0/M1 reviewer | re-reviews |
| S3 | general | M2 nested desktop implementer | M2 fixes |
| S4 | explore | M2 reviewer | re-reviews |
| S5 | general | M3 semantic+OCR implementer | M3 fixes |
| S6 | explore | M3 reviewer | re-reviews |
| S7 | general | M4 browser + M5 record/misc implementer | M4/M5 fixes |
| S8 | explore | M4/M5 reviewer | re-reviews |
| S9 | general | full-project sweep + remaining fixes | - |
| S10 | explore | final whole-project review | - |

## Log

- 2026-12-21: PRD + README read. hypruse 0.17.0 (78ba47a) cloned to ~/.cache/hypruse-base.
  Ruling: work directly on `main` in ~/hypranium (user specified the checkout; no worktree).
  Ruling: /tmp is a full tmpfs - use the home filesystem for clones.
- 2026-12-21: S1 dispatched for M0 (import hypruse) + M1 (restructure, registry, indicator).
- 2026-12-21: M2 prep - Hyprland docs: nested Hyprland = aquamarine Wayland backend as a client of the
  host (WAYLAND_DISPLAY -> host socket); headless output = aquamarine headless backend, but Hyprland
  still needs a GPU render node (/dev/dri/renderD*) - it cannot run pure software. `WLR_BACKENDS` is
  wlroots-only, NOT Hyprland. Nested output is WL-1; set monitor resolution explicitly (not
  `preferred`). A private XDG_RUNTIME_DIR automatically isolates Hyprland's instance sockets.
- 2026-12-21: M2 prep - read wayland_computer_use_mcp README + portal/virtual.py. Pattern to port:
  private XDG_RUNTIME_DIR (0700, pid marker), private `dbus-daemon --session --nofork --print-address=1`,
  AT_SPI_BUS_ADDRESS removed from child env; visible-nested = symlink host wayland socket + WAYLAND_DISPLAY
  to it, hidden = no WAYLAND_DISPLAY (+ headless backend env); wait for compositor socket; teardown =
  process-group terminate, kill detached helpers bound to runtime dir, rmtree; stale-dir cleanup by pid.
- 2026-12-21 (owner asleep, autonomous run): rulings made in absence -
  (a) env prefix HYPRANIUM_ primary, HYPRUSE_ fallback (PRD's HYVIB_* is a pre-rename draft);
  (b) Waybar module id `custom/hypranium` (PRD says custom/ultron, pre-rename);
  (c) work directly on main in ~/hypranium;
  (d) continue M0 -> M6 as far as the 10-seat budget allows, review loop per segment,
      unit tests/fixtures only, never claim live Hyprland behavior untested.
- 2026-12-21 (owner awake moment): all subagents run on `opencode/subq-savant-1.4-free#max` -
  the owner explicitly asked for the main model, never a switched one. A one-off quota error
  had caused a switch to muse-ember; that reviewer was interrupted and relaunched.
- 2026-12-21: Owner asked for milestone parallelism. Ruling: parallel tracks are allowed only
  across separate git worktrees for file-disjoint modules; shared hot files (server.py registry,
  session.py) serialize in the main tree. Running now: S2 reviewer (main tree, M0/M1) +
  OCR implementer (worktree /home/emiligend450/hypranium-ocr, branch m3-ocr, M3 text_find).
  M2 stays on the main line once M0/M1 review is clean. Merge happens in the sweep seat.
- 2026-12-21: OCR implementer done: commit bea854e on branch m3-ocr (worktree hypranium-ocr),
  2396 passed / 6 pre-existing skips, ruff clean. Concerns: shot reuse refused in read-only mode;
  no upscaling of small captures; grim capture path only fake-tested (no Hyprland session).
  PENDING REVIEW - do not merge yet. Review rides on the S2 reviewer session after M0/M1.
- 2026-12-21: S2 M0/M1 review verdict: CHANGES NEEDED (12 findings: 2 Important - stale tool
  names in agent-facing messages, sdist missing the beacon script; 10 Minor incl. wheel license
  notice, indicator staleness, window_act/workspace_act twins, test_readonly weakened).
  Fix round sent to S1 immediately (per owner: fix as findings come in, don't batch).
  OCR fix round also running in the worktree. Ledger rulings: keep session default "live"
  until M2 lands nested (honesty), treat nested-window as nested, document HYPRANIUM_SESSION.
- 2026-12-21: S1 fix round done: e8798be on main (all 12 findings; 2376 passed / 6 skipped; wheel
  and sdist checked; M1 re-review pending on S2). OCR fix round done: 2419ac2 on m3-ocr
  (2405 passed; upscale via magick, read-only re-capture, seam tests) - under S2 review.
  M2 implementer dispatched in worktree /home/emiligend450/hypranium-m2 (branch m2-nested)
  in parallel; M1 re-review stays on main so M2 cannot collide with M1 fixes.
  Seats used: 4 of 10.
- 2026-12-21: OCR review verdict CHANGES NEEDED (1 Important: text_find bypasses the capture trust
  path - MARK notice, seat baseline, _freshen; 7 Minor incl. Apache-2.0 text not shipped,
  tesseract not in doctor, threshold edges, no CLI verb). OCR fix round 2 dispatched.
  M1 re-review of e8798be dispatched to S2 (scoped to the fix diff + 12 findings).
- 2026-12-21: OCR fix round 2 done: d463377 on m3-ocr (2417 passed / 6 skipped; trust path,
  Apache-2.0 text shipped, doctor ocr check, CLI verb, threshold edges). PENDING RE-REVIEW -
  will send to S2 once its M1 re-review returns.
- 2026-12-21: M1 re-review of e8798be: 10/12 FIXED, 1 PARTIAL, 1 new Important (A: window_act/
  workspace_act unreplayable from journals) + 1 new Minor (B: import-time constants freeze MCP
  names so CLI prints nonexistent verbs). Fix round 2 sent to S1. OCR re-review of d463377 sent
  to S2 in parallel. M2 implementer still running.
- 2026-12-21: M1 fix round 2 done: de82bbf on main (2378 passed / 6 skipped; replay of MCP names,
  per-surface messages). PENDING RE-REVIEW - queues behind the OCR re-review on S2.
- 2026-12-21: OCR re-review of d463377: CLEAN (8/8 fixed; 4 new minors). One polish round sent
  to the OCR session (usage text, tesseract package names - ruling: keep the doctor FAIL,
  append hidden-window note, align leaf threshold validation). M1 re-review of de82bbf sent to S2.
- 2026-12-21: OCR polish done: a3af44d on m3-ocr (2420 passed / 6 skipped). Branch was CLEAN;
  last scoped re-review of the polish diff queued on S2 after the M1 re-review.
- 2026-12-21: M0/M1 COMPLETE - re-review of de82bbf verdict CLEAN (A, B, partial-1 all fixed, no
  new findings). Main line: a307313, 1a91655, e8798be, de82bbf. S2 now doing the final OCR
  polish re-review. M2 implementer (seat 4) still running.
- 2026-12-21: M3 semantic-guards half dispatched to S1 (reuse) in the main tree: ui_find,
  guarded element actions (expect_name/expect_role, read-back, password refusal), modal-dialog
  scope, ui_wait states, assert_state. Three tracks now: M2 (worktree), OCR (worktree), M3 (main).
- 2026-12-21: OCR polish re-review: CLEAN (4/4 fixed; 1 new minor: CLI renderer hides the note).
  Sent as a final one-liner with a test, then the OCR branch is frozen at m3-ocr.
- 2026-12-21: M2 implementer done: 7eeb209 on m2-nested (2412 passed / 6 skipped; 27 new nested
  tests). Concerns: real nested launch unverified (no Hyprland), AT-SPI registry startup ahead
  of apps still open (PRD §13), nested CLI verbs get a throwaway desktop per invocation, default
  now nested so a machine without Hyprland fails at startup unless HYPRANIUM_SESSION=live.
  M2 review dispatched to S2.
- 2026-12-21: OCR branch FROZEN at 2acff5c on m3-ocr (2420 passed / 6 skipped; renderer prints
  the note, test added). Ready to merge in the sweep.
- 2026-12-22: M2 review verdict CHANGES NEEDED (3 Important: host-unreachable beacon breaks the
  panic stop, nested startup errors escape the CLI contract, desktop_resize aborts replay;
  6 Minor incl. @_acting missing, server.json stale, env leaks, session_status honesty,
  untested killpg/wrappers, rmtree through a live FUSE mount). Fix round sent to M2 session,
  instructed to merge main first.
- 2026-12-22: M2 fix round done: merge of main 11105df + fixes 3fcd1b2 on m2-nested (2427 passed
  / 6 skipped; beacon kept on host runtime dir, CLI error contract wrapped, desktop_resize
  NOT_REPLAYED with a note, env narrowed, honest session_status, new wrapper/killpg/mount tests).
  Scoped re-review sent to S2.
- 2026-12-22: M3 guards done: c61b7fd on main (2411 passed / 6 skipped; ui_find + refs, expect_name/
  expect_role live verification, password read-back refusal, modal scope, ui_wait states,
  assert_state with evidence). Review queued behind the M2 re-review on S2.
- 2026-12-22: M4 browser dispatched to the idle OCR session (reuse, no new seat) in worktree
  /home/emiligend450/hypranium-m4 (branch m4-browser): browser_act bridge from connorhet's fork,
  browser_eval CDP, --force-renderer-accessibility.
- 2026-12-22: M2 re-review of 3fcd1b2: 8/9 FIXED, #6 PARTIAL (compositor env still leaks
  XDG_CONFIG_HOME to nested apps) + 3 new minors (A cleanup refusal misfires after unmount and
  leaks the dir; B host_runtime_dir falls back to the nested dir; C replay skip note miscounts
  sequence/range/outcome). M2 fix round 2 sent. M3 review dispatched to S2.
- 2026-12-22: M2 fix round 2 done: 87e238f on m2-nested (2430 passed / 6 skipped; #6 and A/B/C
  addressed with regression tests). PENDING RE-REVIEW - queued behind the M3 review on S2.
- 2026-12-22: M3 review verdict CHANGES NEEDED (3 Important: ui_absent can never pass, modal guard
  bypassed on the recalled-control path, field text leaks into the journal; 8 Minor incl. mark
  presses skip the modal guard, _exact flag dropped, flags checked mismatch, no CLI surface,
  server.json stale, ref window resolution, label+role filter). M3 fix round sent to S1.
  M2 re-review of 87e238f dispatched to S2.
- 2026-12-22: M2 re-review of 87e238f: CLEAN (#6, A, B, C all FIXED; 1 new minor: the unmount
  test would pass on old code). Sent a test-hardening one-liner; M2 freezes after it.
- 2026-12-22: M4 browser done: d96aa1c on m4-browser (2476 passed / 6 skipped; browser.py native
  bridge, cdp.py browser_eval, chromium.py a11y rewrite, both tools registered acting).
  Concerns: no live browser/extension test possible, host name stays dev.hypruse.browser for the
  external extension, browser_act attaches rather than launches, per-action read-only gating is
  a later refinement. M4 review dispatched to S2.
- 2026-12-22: M2 FROZEN at 8b4991a on m2-nested (unmount test now fails on pre-fix code, passes on
  current). M5 dispatched to the idle M2 session (reuse, no new seat) in worktree
  /home/emiligend450/hypranium-m5 (branch m5-misc): screen_record, frame_diff, file_picker,
  region_changed, window_layout.
- 2026-12-22: M3 fix round done: 09bb926 on main (2429 passed / 6 skipped; all 11 items, incl.
  digested field values, modal guard on recalled/mark paths, proven-frame gating, CLI verbs).
  PENDING RE-REVIEW - queued behind the M4 review on S2.
- 2026-12-22: M4 review verdict CHANGES NEEDED (2 Important: browser_eval acting with no seat/
  lock/background/auth guards; browser_act bypasses HYPRANIUM_CONFINE; 7 Minor incl. socket path
  not surviving the nested session, unbounded client timeouts, CDP redirect can leave loopback,
  missing Apache-2.0 section, undocumented HYPRANIUM_CHROMIUM_A11Y). M4 fix round sent to the
  M4 session; M3 re-review of 09bb926 sent to S2.
- 2026-12-22: M3 re-review of 09bb926: CLEAN (11/11 fixed; 1 new minor stale doc line in
  verbs.md). One-liner sent to S1; M3 freezes after it. Main line now: de82bbf, c61b7fd, 09bb926.
- 2026-12-22: M3 FROZEN at 1f1a1ea (stale doc line fixed; 2429 passed / 6 skipped).
- 2026-12-22: M4 fix round done: 902fa7a on m4-browser (2487 passed / 6 skipped; all 9 items,
  incl. browser_eval guards, CONFINE refusal, host_runtime_dir, bounded client deadline,
  redirect refusal, Apache-2.0 section, lineage URLs, a11y doc). M4 re-review dispatched to S2.
  Merge note: m4-browser has a simple host_runtime_dir; m2-nested has the nested-aware one -
  conflict expected in the sweep.
- 2026-12-22: M5 done: 570ed5e on m5-misc (2469 passed / 6 skipped; record.py screen_record,
  frame_diff contact sheet/motion trace, file_picker that never answers a replace dialog,
  region_changed with two-poll hold, window_layout). Concerns: fakes only (wf-recorder flags,
  GTK chooser naming, contact sheet rendering may need live tuning); disabled-file kill switch
  skipped - no reference in this checkout. M5 review queued behind the M4 re-review on S2.
- 2026-12-22: M4 re-review of 902fa7a: 8/9 FIXED, 1 new Important (A: browser_eval still
  bypasses HYPRANIUM_CONFINE) + 3 minors (B confinement over-restricts reads, C owner() overclaims,
  D activate warning wording). M4 fix round 3 sent; M5 review dispatched to S2.
- 2026-12-22: M4 fix round 3 done: 955ac98 on m4-browser (2490 passed / 6 skipped; A-D fixed).
  PENDING RE-REVIEW - queued behind the M5 review on S2.
- 2026-12-22: M5 review verdict CHANGES NEEDED (2 Important: region_changed never releases the
  tool lock though registered yielding; screen_record/file_picker poison replay; 6 Minor incl.
  loose chooser fallback, unescaped ffmpeg filter path, monitor by centre, no CLI verbs,
  Apache text only a pointer, read-only regex stale). M5 fix round sent; M4 re-review of 955ac98
  sent to S2.
- 2026-12-22: M4 re-review of 955ac98: CLEAN (A-D all fixed; 1 cosmetic minor: activate reads
  the seat with no settle delay). Sent the final tweak; M4 freezes after it.
- 2026-12-22: M4 FROZEN at fe50bfb on m4-browser (settle delay before the seat after-read,
  order asserted in the test; 2490 passed / 6 skipped).
- 2026-12-22: Owner asked for grounded research on headless/nested Hyprland in GitHub Actions
  (their source was an AI overview). Sent to S1 (reuse): verify against Hyprland/aquamarine
  docs, real CI workflows and local reference checkouts; report to
  docs/research/headless-hyprland-ci.md with per-claim confidence. M5 fix round still running.
- 2026-12-22: Owner ruled research must be its own subagent, not folded into an implementer's
  session. Interrupted the run in S1's session and relaunched it as a separate general subagent
  (seat 5). Seats used: 5 of 10. Remaining: M5 fixes (reuse S4), sweep (seat 6), final review
  (seat 7), 3 spare for fix loops.
- 2026-12-22: M5 fix round done: 386c25f on m5-misc (2479 passed / 6 skipped; all 8 items incl.
  lock release, replay skip, chooser fallback, filtergraph quoting, monitor overlap, CLI verbs,
  Apache text, read-only regex). M5 re-review dispatched to S2.
- 2026-12-22: M5 re-review of 386c25f: 7/8 FIXED, #4 PARTIAL (colon still breaks the ffmpeg
  filtergraph option value; quoting protects the graph level only) + 1 new minor (--help missing
  the 4 new verbs). M5 fix round 2 sent.
- 2026-12-22: M5 fix round 2 done: df68c12 on m5-misc (2479 passed / 6 skipped; ffmpeg runs with
  cwd=out_dir and bare file=motion.txt, real colon/comma/bracket/quote out-dir test; usage text
  updated). Final scoped re-review dispatched to S2.
- 2026-12-22: M5 FROZEN at df68c12 (final re-review CLEAN - ffmpeg cwd fix verified with real
  ffmpeg; usage text fixed; no new findings). ALL FOUR BRANCHES FROZEN:
  m2-nested 8b4991a, m3-ocr 2acff5c, m4-browser fe50bfb, m5-misc df68c12; main at 1f1a1ea.
- 2026-12-22: SWEEP dispatched (seat 6, new general subagent): merge the four branches into main
  in order m2, m3, m4, m5, resolve conflicts by union (keep m2's host_runtime_dir), full suite,
  then M6 docs/packaging/MCP registration/live-test checklist. Headless-CI research still running.
- 2026-12-22: Headless CI research DONE (seat 5): docs/research/headless-hyprland-ci.md.
  Verdict VIABLE: vkms DRM card + seatd + AQ_DRM_DEVICES + llvmpipe in an Arch container;
  public green CI jobs (noti-fi, arch-tracker); Weston/sway/labwc cannot host Hyprland
  (xdg_wm_base v5), KWin virtual is the fallback; Hyprland 0.57.2 via Arch container,
  Ubuntu 26.04 package is 0.53.3. Sent to the sweep to add the experimental non-blocking
  workflow per its instructions.
- 2026-12-22: SWEEP DONE (seat 6): merged m2-nested 5d85f4d, m3-ocr cc4ce88, m4-browser 7c25307,
  m5-misc 1276ccf, M6 docs 3b38de9 (final HEAD). 2675 passed / 6 skipped, ruff clean, uv build
  verified (notices in dist-info, waybar scripts, skill, server.json). Conflicts resolved by union
  (host_runtime_dir = M2's nested-aware body; tool count corrected 24 -> 29 after two branches
  silently agreed on a wrong pin). M6: README, TOOL_SURFACE.md, LIVE_TEST_CHECKLIST.md,
  experimental non-blocking .github/workflows/hyprland-ci.yml + tests/ci/*. Housekeeping: the
  ledger and research doc rode into the M5 merge commit as untracked files.
  FINAL WHOLE-PROJECT REVIEW dispatched (seat 7).
- 2026-12-22: FINAL REVIEW verdict CHANGES NEEDED (2 Important: browser_eval executes in dry-run;
  browser actions abort replay with a false "newer hypranium" reason; 12 Minor: file_picker
  dry-run ctrl+L, chromium rewrite loses ~/glob expansion, "live" instructions vs nested default,
  README overclaim, broken troubleshooting link, Waybar README wrong reason, no test CI,
  privileged CI on PRs, server.json env gaps, frame_diff out-of-range picks, recordings deleted
  at teardown undocumented, PRD HYVIB_* stale). Verified working: suite/lint/build, registry
  28/29 tools, read-only 15, trust layers, indicator, nested session, OCR/browser/record security,
  journal, merge integrity. Fix round sent to the sweep session (reuse, seat 6).
- 2026-12-22: Final fix round done: f5cfe49 on main (2681 passed / 6 skipped; all 14 items incl.
  browser_eval dry-run, NOT_REPLAYED, file_picker plan, chromium expansion, nested-default
  instructions, real CI workflow ci.yml, privileged workflow pinned + push-only, server.json envs,
  picks clamp, recordings doc, PRD names). Closing scoped re-review dispatched to the final
  reviewer session (reuse). Seats used: 7 of 10.
- 2026-12-22: CLOSING RE-REVIEW of f5cfe49: CLEAN - all 14 findings FIXED with tests that would
  fail on the old code; suite 2681 passed / 6 skipped, ruff clean. Two optional minors: dry-run
  accepts browser_eval args the real call refuses (two-line fix, sent), "bar indicator" wording
  (sent). After this round the build loop is done; nothing was pushed (push needs the owner).
- 2026-12-22: Owner asked to push and to run a 10-worker audit. Pushed main 85cce8d
  (62a6eb7..85cce8d) - CI workflows now run on GitHub. Seat accounting: 7 seats already used,
  so all 7 sessions were reused and only the last 3 new seats were opened = 10 workers.
  Assignments (reports to docs/audit/, summaries only):
  comparison - C1 core IPC/input/capture (new), C2 a11y/guards (S1), C3 nested session (sweep),
  C4 OCR/record/dialogs (S4), C5 browser/CDP (S3);
  wiring - W1 registry/docs (S2), W2 trust/safety (new), W3 runtime-dir consumers (research),
  W4 data flows (final reviewer), W5 packaging/MCP/CI/docs (new).
  Next: dedupe the reports, then relaunch each session on its own findings (fixer loop).
- 2026-12-22: CI loop with the pushed repo as reference: run 1 hyprland job failed on kitty
  (GLFW X11 fallback - no WAYLAND_DISPLAY); fixed by exporting the nested Wayland socket (7e9b626);
  run 2 failed exit 7 -> instrumented with set -ex and `hyprctl dispatch exit || true` (1d3963e);
  run 3 GREEN (42s), and the normal ci workflow is green too. Both workflows success on 1d3963e.
- 2026-12-22: C5 audit report in: 0 Critical, 1 Important (cdp navigate accepts file:// - evaluate
  could read local files), 12 Minor. Sent back to the C5 session for its fix round. Other nine
  audits still running.
- 2026-12-22: C2 audit report in: 0 Critical, 2 Important (modal scope misses sibling-toplevel
  dialogs like the replace-file prompt; foreground press ignores _unsure), 7 Minor.
  Sent back to the C2 session for its fix round.
- 2026-12-22: C4 audit report in: 0 Critical, 3 Important (all in the chooser confirm path:
  unguarded Return to a possibly XWayland chooser, Return without proving field focus, confirm
  from a truncated walk), 10 Minor. Sent back to the C4 session for its fix round.
  Running fix rounds: C5, C2, C4. Audits still out: C1, C3, W1, W2, W3, W4, W5.
- 2026-12-22: W3 audit report in: 1 CRITICAL (a failed desktop_resize calls stop(), restoring the
  host env while the server keeps serving - the next tool acts on the human desktop, fails open),
  1 Important (CLI file-mode captures saved under the nested runtime dir and deleted at exit),
  minors (indicator/verb-lock bypass host_runtime_dir, second server can overwrite a live beacon,
  silent rmtree failure reported as success, nested cache in shared ~/.cache, no inside marker).
  Sent back to the W3 session for its fix round. Running: C5, C2, C4, W3. Still out: C1, C3,
  W1, W2, W4, W5.
- 2026-12-22: W4 audit report in: 17 flows, 16 OK, 1 SUSPECT (region_changed monitor re-resolved
  at change time), 0 Critical, 0 Important, 6 Minor. Sent back to the W4 session for its fix round.
  Running: C5, C2, C4, W3, W4. Still out: C1, C3, W1, W2, W5.
- 2026-12-22: W1 audit report in: 29 tools across 6 surfaces consistent, 0 Critical, 1 Important
  (region_changed CLI exits 0 on timeout, verbs.md promises exit 4), 5 Minor (skill allowed-tools,
  server.json env vars, no read-only list tie test, PRD §8 custom/ultron + pid, usage pin misses
  browser). Sent back to the W1 session for its fix round. Running: C5, C2, C4, W3, W4, W1.
  Still out: C1, C3, W2, W5.
- 2026-12-22: C3 audit report in: 0 Critical, 3 Important (hyprlang config vs Hyprland 0.57+ Lua
  parsing - rules silently dropped; WL-1 vs aquamarine WAYLAND-N output naming; hidden mode
  assumes HEADLESS-1 nothing creates and does not rule out host DRM), 7 Minor. Sent back to the
  C3 session for its fix round. Running: C5, C2, C4, W3, W4, W1, C3. Still out: C1, W2, W5.
- 2026-12-22: W5 audit report in: 0 Critical, 2 Important (sdist omits .claude-plugin so 2 shipped
  tests fail from the sdist; LIVE_TEST_CHECKLIST desktop_resize snippet fails as written), 8 Minor
  (ci.yml no permissions block, README targets unpublished PyPI, stale inherited docs + broken
  link, server.json publish prerequisites). Sent back to the W5 session for its fix round.
  Running: C5, C2, C4, W3, W4, W1, C3, W5. Still out: C1, W2.
- 2026-12-22: Standing instruction from the owner: after all fix rounds, re-check CI, then rerun
  the rounds until everything is clean. Loop: collect all 10 audit reports -> fix rounds ->
  local suite -> push -> watch both CI workflows -> verification round over all sessions ->
  repeat until reports are CLEAN and CI is green.
- 2026-12-22: C1 audit report in: 8 files, 0 Critical, 1 Important (wire.py:442 virtual-keyboard
  keymap uploaded without the terminating NUL byte Hyprland needs), 7 Minor. Sent back to the C1
  session for its fix round. Running fix rounds: C5, C2, C4, W3, W4, W1, C3, W5, C1. Still out: W2.
- 2026-12-22: W2 audit report in (ALL 10 REPORTS NOW IN): 0 Critical, 5 Important (screen_record
  unguarded, file_picker auth dialog, app_launch escapes CONFINE, clipboard_io unscopable,
  guard_pointer misses pinned hidden-workspace windows), 10 Minor. Sent back to the W2 session
  for its fix round. All 10 sessions now have fix rounds running.
- 2026-12-22: W5 fix round done: 68deaea on main (6 files, committed --only; sdist now ships
  .claude-plugin and its suite passes 2684/6; ci.yml permissions; README mcp-name token as a
  comment until first PyPI release). Shared-tree note: with 10 sessions editing one checkout the
  tree is temporarily red (114 failed mid-flight, sibling edits) - expected; the final suite run
  after all rounds and the verification round will route any real breakage by file ownership.
  W5 minors left: undeclared anyio, waybar README not shipped, cosmetic wording/PRD naming.
- 2026-12-22: C5 fix round done: fc0e159 on main (navigate http(s) only; mixed browser tools
  registered in both modes with acting actions refused read-only; seat re-arm; quoted-token
  preservation; bridge byte order, host slot lock, status crash, client lock). Verified in an
  isolated copy because the shared tree carries sibling edits. Left: blocking relay sends,
  cdp._number 0-as-unset, dry-run validating less than run, lenient RFC bits.
- 2026-12-22: W1 fix round done: 683c33f on main (region_changed timeout exits 4; skill
  allowed-tools observation-only; 5 more env vars in server.json; read-only lists tied to the
  registry by a new test; PRD §8 naming + pid; usage pin covers browser). All 5 W1 minors fixed.
- 2026-12-22: W3 fix round done: 6b31c18 on main (CRITICAL fixed - a failed resize now sets
  broken, tears down pinned to the dead nested session and refuses every tool, with regression
  tests; captures use host_runtime_dir; indicator/lock paths; silent rmtree failure; nested
  cache). Verified in an isolated worktree (2697 passed / 6 skipped), committed via
  update-ref compare-and-swap to avoid disturbing concurrent sessions. Left: multi-owner
  beacon, inside-marker, pid-namespace cleanup, XDG_CURRENT_DESKTOP for nested apps (all
  owner-decision items).
- 2026-12-22: C1 fix round done: 4446bee on main (NUL-terminated keymap upload; virtual keyboards
  destroyed; move_to layout origin + clamp; locks restored after pointer mods; HYPRUSE_SEAT
  fallback). Verified in an isolated worktree: 2704 passed / 6 skipped, ruff clean. Left:
  socket leak on failed init (no real impact), address-case + active_layout group (files
  mid-rewrite - next sweep).
- 2026-12-22: C2 fix round done: df66abf on main (I1: modal scope from the app root, sibling
  toplevel blocks, file_picker refuses a replace prompt; I2: foreground press refuses _unsure;
  M1 chooser/option-pane roles; M2 modal guard fails closed; M3 ToolkitVersion first).
  Verified isolated: 2709 passed / 6 skipped, ruff clean. Left: M4-M8 (churn/contract changes).
- 2026-12-22: C3 fix round done: afe2ca2 on main (config dialect version-detected - Lua 0.57+,
  hyprlang 0.53-0.56; WAYLAND-N output naming; hidden mode creates HEADLESS-1 explicitly,
  removes FALLBACK and refuses any host output; XDG_CURRENT_DESKTOP/SESSION_TYPE; shutdown hooks
  once). Verified on the commit alone: 2717 passed / 6 skipped, ruff clean. Left: M6 enroll
  bookkeeping, M7 stale dirs (age heuristic could delete a live dir - current behavior fails
  safe), M5 reverted (broke other sessions' fakes for zero behavior change).
- 2026-12-22: W4 fix round done: e9a7719 on main (region_changed pins the monitor box; failed
  confirming capture keeps evidence + capture_error; text_find --shot re-captures the exact box;
  browser_eval expressions digested in the journal; ffprobe exact packet count). Each fix's test
  verified to fail without it. Clean-copy suite: 2723 passed / 6 skipped, ruff clean. Left: M6
  address-keyed caches (needs a live compositor).
- 2026-12-22: C4 and W2 fix rounds errored on the free usage limit; both retried on the same
  model (owner instruction: never switch models).
- 2026-12-22: C4 fix round retry done: 9271fd5 on main (file_picker: is_file_chooser check, Return
  only on proven field focus, XWayland refusal, unreadable = unknown; confirm_button truncated
  walk; title fallback floating+recent; orphaned wf-recorder marker; cols/rows bound 8;
  wait_changed sleep clamp; group tabs/maximized excluded). Isolated verification: 2740 passed /
  6 skipped, ruff clean. Note: adjacent hunks of concurrent sessions were inseparable in
  server.py/test_record.py and rode in this commit (complete, covered by tests). Left:
  ocr.match case-sensitivity (owner decision), screen_record @_acting, _window_now recycled
  address (report-only).
- 2026-12-22: ALL 10 FIX ROUNDS COMPLETE (C1 4446bee, C2 df66abf, C3 afe2ca2, C4 9271fd5,
  C5 fc0e159, W1 683c33f, W2 fa788ca, W3 6b31c18, W4 e9a7719, W5 68deaea). Settled-tree
  suite 2754 passed / 6 skipped; stale index reset (it would have reverted 664 lines); audit
  reports committed 9d8ca78 and pushed. CI on 9d8ca78: ci success, hyprland-integration success.
- 2026-12-22: Verification round started: 10 read-only cross-checks (rotation - each session
  verifies another's audit report against HEAD 9d8ca78). Any NOT FIXED/REGRESSED goes back to
  the owning session; the round repeats until clean.
- 2026-12-22: Verification round complete - all 10 cross-checks in (read-only, rotated). Aggregate:
  ~59 FIXED, ~13 NOT FIXED, ~18 ACCEPTED, 0 REGRESSED, plus new issues found by independent eyes
  (notably: app_root fail-open on a D-Bus error, modal scan ignoring truncation, sdist suite cannot
  run its own tests, shared host shot dir cross-process pruning, beacon multi-writer race,
  browser_eval console holding the tool lock, read-only wording drift 15 vs 17).
  Follow-up fix rounds dispatched to all 10 sessions with the deduped lists (address-keyed cache
  assigned once, to the W4 owner). Next: when these land, full suite + push + CI + one more
  verification round if anything remains.
- 2026-12-22: Follow-up rounds landing: C3 7cac516 (hidden-mode output size verified; failed-resize
  message says the desktop is gone and all tools refuse). 9 follow-ups still running.
- 2026-12-22: C4 follow-up done: a0a3989 (region_changed description matches the two-poll
  logic; orphan marker kept when the kill failed; initial unreadable-chooser test).
  8 follow-ups still running.
- 2026-12-22: C2 follow-up done: 734e3d3 (app_root returns None on a broken Parent chain and the
  modal guard refuses; a truncated modal scan is marked uncertain and refuses; wiring tests that
  fail on a revert to frame scope). Isolated verification: 2764 passed / 6 skipped, ruff clean.
  7 follow-ups still running.
- 2026-12-22: C1 follow-up done: 92e5615 (failed-init socket closed, address case folded in
  resolve and dispatch, active_layout follows the active group). At the commit alone: 2762
  passed / 6 skipped, ruff clean. 6 follow-ups still running: C5, W1, W2, W3, W4, W5.
- 2026-12-22: W5 follow-up done: c454a65 (sdist ships TOOL_SURFACE/LIVE_TEST_CHECKLIST/PRD/waybar
  README; ci.yml now builds, unpacks and tests the sdist - the guard; anyio declared; registry
  token test asserts; RELEASING.md comment fixed; waybar wording). Shared tree: 2775 passed /
  5 skipped, ruff clean. 5 follow-ups still running: C5, W1, W2, W3, W4.
- 2026-12-22: W3 follow-up done: 29fb7ed (cross-process shot pruning skips captures younger
  than the shot TTL; Waybar beacon reads every pid in the list; tests fail without each fix).
  2765 passed / 5 skipped, ruff clean. Concurrency note: main was being advanced by other
  sessions during the commit; a CAS briefly dropped c454a65 and was corrected by rebasing -
  C1's follow-up is now 14f96a2 (patch-identical to 92e5615). Nothing lost; remote unaffected
  (last push 9d8ca78). 4 follow-ups still running: C5, W1, W2, W4.
- 2026-12-22: W1 follow-up done: c2e306c (read-only wording now describes the real 17-tool set;
  test_registry_surfaces compares against the live registered set; HYPRANIUM_SEAT documented).
  Suite was 2772 passed / 5 skipped at commit time. Shared-index race swept 7 sibling files into
  the commit (their changes are present at HEAD per the history restack). 3 follow-ups still
  running: C5, W2, W4.
- 2026-12-22: W2 follow-up done: 38f03b5 (app_launch workspace-refusal test; ctrl+L rehearsal
  LIMIT documented in code; screen_record @_acting with feed-mark test; marking-gate test;
  cross-process flock for the beacon merge with a two-process test). Isolated verification:
  2771 passed / 5 skipped, ruff clean. 1 follow-up still running: W4.
- 2026-12-22: C5 follow-up done: 7997e2b (0 is a real value; cdp.check validates what run
  refuses; RFC 6455 handshake headers and masked server frames; status survives a half-dead
  host; SO_SNDTIMEO; console listen releases the tool lock; framing test matrix). 2776 passed /
  5 skipped, ruff clean.
- 2026-12-22: W4 follow-up done: 1af7f05 (trust._owned keys address -> stableId across CLI state
  files; region_changed re-pins the monitor box and reports a vanished monitor). Clean-copy
  suite: 2787 passed / 5 skipped, ruff clean. ALL 10 FOLLOW-UPS COMPLETE.
- 2026-12-22: Settled tree: stale worktree drafts (which would have reverted reviewed fixes)
  saved to ~/.cache/hypranium-worktree-leftovers-*.patch and restored to HEAD - 2787 passed /
  5 skipped, ruff clean. Pushed 1af7f05 (9d8ca78..1af7f05). CI on 1af7f05: ci success,
  hyprland-integration success.
- 2026-12-22: Final verification round dispatched - all 10 sessions re-check the follow-up
  commits in the areas they verified before (scoped, read-only). Loop repeats if anything
  is still open.
- 2026-12-22: Final verification results: CLEAN - C1, C3, W2, W3, W4, W5 follow-ups.
  NOT CLEAN - C2's 734e3d3 and C4's a0a3989 had been REVERTED by c2e306c (a docs commit made
  from a stale tree; it restored old a11y/server/record code and deleted the tests, so the
  suite stayed green only because code and tests reverted together). A per-file revert
  detector over 1d3963e..HEAD confirmed nothing else was lost. Serialized restores:
  C4 d4f0591 (2789 passed), C2 6a36bc5 (2795 passed; restored tests proven to fail pre-fix).
  Two one-liners sent: C5 mask known-answer test, W1 env-docs regression test.
- 2026-12-22: C5 one-liner done: 4c08128 (RFC 6455 §5.7 mask vector pinned; only his test suite: 2796 passed / 5 skipped, ruff clean). Waiting on W1's env-docs test, then final detector + suite + push + CI.
- 2026-12-22: W1 one-liner done: e102ab8 (AST test: every HYPRANIUM_* read via env.get/env.flag is documented in server.json; sentinel set guards a broken extractor; 2797 passed / 5 skipped, ruff clean).
- 2026-12-22: FINAL GATE PASSED - detector: no real work lost (only c2e306c's own superseded stale lines remain flagged); suite 2797 passed / 5 skipped; ruff clean; pushed e102ab8 (1af7f05..e102ab8); CI on e102ab8: ci success, hyprland-integration success. The verification loop is CLEAN; nothing pushed beyond the owner's request, no open items.
- 2026-12-22: OWNER IS NOW IN A REAL HYPRLAND SESSION (0.53.3, old hyprlang dialect, 1 monitor 2240x1400, wayland-1). Env: grim (PNG only - jpeg disabled in Ubuntu's build), tesseract, jq present; wtype, wf-recorder, ImageMagick, Lua MISSING. Owner lifted the subagent limit and allowed clean sessions. Ruling: two clean sessions dispatched - live e2e+background suites (owns the seat, serialized) and a visible nested-window test (hidden mode NEVER tested while the owner is live: unverified DRM contention risk). Doctor: session/events/pointer/AT-SPI/OCR ok; deps fail on wtype; screenshot check fails on grim jpeg.
- 2026-12-22: Live e2e first run: 9 passed, 5 failed (all `ScreenshotError: grim failed: jpeg
  support disabled`), 1 skipped (yad); background: 5 skipped (yad). Owner installed yad, wtype,
  wf-recorder, imagemagick, lua5.4. Grim fix done: 950daa1 (refused format remembered, PNG floor,
  wake() routed) - live e2e now 15 passed, 0 failed. New finding: tests/test_nested.py is
  host-session-dependent (21 failures with a live host session, KeyError 'env' in fake Popen;
  green in CI only because no host session) - queued to the nested session.
- 2026-12-22: First real nested test (visible mode only): start FAILED as shipped - CRITICAL:
  runtime dir /tmp/hypranium-nested-XXXXXXXX + 61-char signature = 110-byte socket path over the
  107 limit; Hyprland binds a truncated `.socket.s`, discovery times out. With a short path it
  starts in 0.3-0.6s. Inside: monitors WAYLAND-1, app launch, grim capture all PASS; host seat not
  stolen PASS; teardown clean PASS; desktop_resize refuses with a window open PASS, but without
  windows it can never verify in nested-window (output follows the host window) and tears the
  session down. Fix round sent to the nested session.
- 2026-12-22: Nested live fix done: aa07c43 (short `hpn-` runtime prefix sized for the worst-case
  socket path, honest truncated-socket error, resize refused in nested-window without teardown,
  no_installed_compositor fixture for host-dependent tests). Live re-test (visible mode):
  ALL PASS - start 0.62s, WAYLAND-1, zenity listed, PNG capture, host cursor unchanged, resize
  refused with session alive, teardown clean. Pushed 9e13871..aa07c43.
  Next live runs dispatched: unit suite in the live env (Lua/ImageMagick now present) and the
  background suite with yad.
- 2026-12-22: Live unit suite in the owner's session: 2809 passed, 0 failed, 0 skipped (Lua,
  ImageMagick, tesseract, yad, ffmpeg, xkb gates all cleared). Background suite: run 1 had 2
  failures + 2 teardown errors from the owner moving the mouse (environment); clean rerun 4
  passed, 1 failed - a TEST race (value read right after async sendshortcut; product converges
  to 153 chars in ~1s). Test fix dispatched to the e2e session.
- 2026-12-22: Live checklist part 1 (real Hyprland 0.53.3): ALL PASS - text_find OCR (96%
  confidence, coords cross-checked pixel-exact), region_changed (change + timeout exit 4),
  screen_record + frame_diff (contact sheet, duplicates measured), window_layout (rects exact
  vs hyprctl). Seat restored unchanged. Notes: doctor in nested-default fails only because /tmp
  is a full tmpfs (environment); screen_record state is per-process by design. Part 2 dispatched
  (file_picker, indicator, panic stop, browser status, a11y).
- 2026-12-22: Live checklist part 2: indicator + Waybar render + nested suppression PASS, panic
  stop PASS (beacon cleared, process dead), browser status read-only PASS (bridge not installed),
  a11y on/off + GTK tree PASS. TWO REAL BUGS: F1 - the portal chooser's OK button is not in
  CONFIRM_NAMES (a11y.py:1752-1755) so file_picker fills but never confirms (a second Return
  closes it); F2 - the replace-file prompt is a separate floating portal window that
  _chooser_modal cannot see (server.py:3201-3212, 3343-3350), so it is not reported as
  follow_up_dialog (safety held: nothing answered, file unchanged). Fix round dispatched.
- 2026-12-22: Live checklist part 3: nearly all PASS (desktop, screenshot, zoom, ui, binds, marks,
  text_find --exact, window_layout --json, pointer move/click/scroll, key type unicode + combo,
  clipboard, window_act, workspace_act, app_launch, ui_act guarded, marks cross-process, sequence,
  use_bind, wait_for, assert_state). Seat restored. 1 REAL BUG: click_ui --mark 0 is treated as
  absent (server.py:2428, :2441 - falsy checks) and the error blames the args; fix dispatched.
  ENVIRONMENT: plain doctor (nested default) still dies on this machine's full /tmp
  (crash-report mkdir), live mode is fully green.
- 2026-12-22: Owner rebooted; resumed. CI on 61edc8f: both workflows success. Owner hands
  full control for a thorough live program. Dispatched in parallel: (A) full live suite rerun
  (unit + e2e + background on the real seat), (B) FIRST hidden nested-mode test, DRM-guarded
  (AQ_DRM_DEVICES=render node + AQ_NO_KMS_REQUIREMENT=1 so the nested compositor cannot modeset
  the host display, hard 120s timeout, host session verified before/after).
- 2026-12-23: Full live rerun: unit 2820 passed / e2e 15 passed / background 4 passed + 1
  environment failure (an apport crash dialog from the concurrent hidden-mode probe stole focus).
- 2026-12-23: Hidden nested mode could never start on a normal desktop (headless backend has no
  allocator -> CBackend::create failed, SIGABRT). Redesigned and fixed: 2f21d65 - hidden uses the
  proven Wayland-backend session and parks the host window on special:hypranium-nested via the
  HOST IPC (host env restored, focus restored only if mapping changed), plus render_unfocused so
  frames keep flowing while parked (a deviation the live run forced). LIVE PASS: start/stop/resize
  hidden, host active window/workspace/cursor unchanged throughout, clean teardown. 2831 passed.
  PRD §6 still says "headless virtual output" - needs an owner-facing note.
- 2026-12-23: Trust-layer matrix live test dispatched (READONLY, DRYRUN, MARK, JOURNAL redaction,
  CONFINE, AUTH_GUARD, STRICT seat, HYPRUSE_ fallback).
- 2026-12-23: Trust-layer matrix live: 8/8 PASS (READONLY refuses acting / allows observing;
  DRYRUN plans and changes nothing; MARK notice visible + marks; JOURNAL redacts text to digest,
  opt-in text; CONFINE in/out scope + fail-closed malformed; AUTH_GUARD password never read back,
  strict refuses typing; STRICT seat-moved refusal then baseline restore; HYPRUSE_ fallback).
  Seat restored. No bugs. Chrome a11y scratch-profile test dispatched next.
- 2026-12-23: Chrome a11y scratch-profile live test: PASS. With --force-renderer-accessibility
  the tree exposes button "Approve" and entry "City" (ui and ui_find by role); without it the
  tool honestly names the flag (+ the a11y switch when off). Scratch profiles removed, a11y
  switch restored, owner's Chrome/flags untouched. Nuance: ui_find on a tree-less window lacks
  the hint - small final round dispatched (hint + PRD §6 hidden-mode wording).
- 2026-12-23: Final polish done: 7c0068d (Chromium flag hint reused by ui/ui_find/wait_for/_tree_frame,
  only when a tree read finds no tree; PRD §6 updated to the parked-host-window hidden mode, marked
  for owner review). Pushed 61edc8f..7c0068d.
- 2026-12-23: CI on 7c0068d: ci FAILED (7 test_nested.py failures - the hidden-mode parking
  precondition needs a host WAYLAND_DISPLAY the runner lacks; tests only passed locally because
  the owner session has one), hyprland-integration success. Test-hermeticity fix dispatched to
  the hidden-mode session. Final live triple-run also dispatched at 7c0068d.
- 2026-12-23: Final live verification at 7c0068d: unit 2837 PASS, e2e 15 PASS, background 5 PASS,
  hidden-mode smoke PASS, seat identical. CI test-hermeticity fix e4b0b65 (fake host Wayland in
  test_nested.py; hermetic run 63 passed where it reproduced 7 failures). Pushed
  7c0068d..e4b0b65; CI on e4b0b65: ci success, hyprland-integration success. PROGRAM CLOSED:
  every suite, mode and trust layer tested live; open items are owner decisions only
  (browser extension install, owner's Chrome flag, hidden mode requires a Hyprland host).
