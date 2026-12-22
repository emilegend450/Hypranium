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
