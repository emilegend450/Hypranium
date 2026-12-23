# W5 audit - wiring: packaging, MCP registration, CI and docs consistency

- Date: 2026-12-22
- Repo: /home/emiligend450/hypranium, branch main, HEAD 85cce8d
- Scope: pyproject.toml, server.json, .github/workflows/*.yml, tests/ci/*, README.md,
  docs/*.md, waybar/, skills/hypranium/, LICENSE, THIRD_PARTY_NOTICES.md
- Method: every file in scope read; artifacts built and inspected; test suite run on the
  checkout and from the unpacked sdist; server.json validated against the schema it declares;
  docs links and upstream-license claims checked against their live sources.
- Limits of this environment: no Hyprland session, no browser; Python in .venv is 3.14 (so
  3.11-3.13 support is UNVERIFIED); GitHub-runner behavior (vkms, docker, Arch packages inside
  the container) could not be executed here and is marked UNVERIFIED where it depends on a
  runner.

## Commands run and their output

| Command | Result |
|---|---|
| `TMPDIR=/dev/shm uv run pytest -q` | **2684 passed, 6 skipped, 20 deselected** in 20.93s |
| `uv run ruff check src tests` | All checks passed |
| `uv build --out-dir /dev/shm/hypranium-dist` | wheel + sdist built (wheel from the sdist) |
| full suite from the unpacked **sdist** | **2682 passed, 2 failed, 6 skipped, 20 deselected** (both failures: `tests/test_cli.py`, missing `.claude-plugin`) |
| fresh venv + pip install of the **wheel** | `hypranium --version` -> `hypranium 0.1.0`; `python -m hypranium --version` -> `hypranium 0.1.0`; `hypranium skill path` -> site-packages/hypranium/skill |
| server.json vs `https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json` (fetched, jsonschema Draft7Validator) | **valid**, 0 errors; description length 88 (schema max 100) |
| link check | 11 external links all HTTP 200; 1 broken internal link (below) |
| upstream license check | hypruse LICENSE (MIT, "Copyright (c) 2026 Ilyas Khallouki") and deskwright LICENSE (Apache-2.0, appendix "Copyright 2026 deskwright contributors", no NOTICE file - 404) match THIRD_PARTY_NOTICES.md |

## Per-file table

| File | Verdict | Evidence |
|---|---|---|
| pyproject.toml | SUSPECT | Console script `hypranium = hypranium.cli:main` resolves (wheel installed, `hypranium --version` works). `mcp>=1.21.1,<3` is declared and used; the only other third-party import in src/, `anyio` (server.py:6336), is NOT declared. Wheel: all 30 src modules, both licenses in dist-info, skill (4 files), waybar scripts 0755 - complete. Sdist: src, tests, server.json, README, LICENSE, notices, uv.lock, waybar scripts all present, but `.claude-plugin/` is missing and the shipped test suite needs it (see finding 1). `waybar/README.md` is also absent although line 41 force-includes the waybar directory. |
| server.json | OK | Valid against the declared 2025-12-11 schema. name `io.github.emilegend450/hypranium`, version 0.1.0 == pyproject 0.1.0 == `__init__.__version__` == skill metadata (tests/test_cli.py:15 agrees). All 15 documented env vars checked against code: SESSION default nested + 3 choices (session.py:49,58), SCREENSHOT_MODE image (server.py:236), READONLY observation-tool list exactly matches `_OBSERVE_TOOLS` + `_TOOL_NAMES` (server.py:59-70, 6181-6183), CHROMIUM_A11Y on by default (server.py:4361), BACKGROUND auto (background.py:20-30), AGENT_WORKSPACES 99-90 (background.py:77), AUTH_GUARD 1/strict (trust.py:913-922), JOURNAL_MAX_BYTES 8388608 (journal.py:142-146), MARK/STRICT/CLIPBOARD/JOURNAL/TEXT/DRYRUN all default off (trust.py:73,990,1032; journal.py:86-95,109; server.py:242-243). Package `hypranium` 0.1.0 is not on PyPI yet (pypi.org/pypi/hypranium/json -> 404), so it cannot be published as-is (finding 8). |
| .github/workflows/ci.yml | SUSPECT | Valid YAML. Runs checkout@v4, setup-uv@v5, `uv sync`, `uv run pytest -q`, `uv run ruff check src tests` - all commands verified locally; covers pytest+ruff. No `permissions:` block, so the token scope is the repository default instead of minimal (finding 4). No privileged code. |
| .github/workflows/hyprland-ci.yml | OK | Valid YAML. `permissions: contents: read`; job-level `continue-on-error: true` and `timeout-minutes: 30`, so non-blocking. Trigger is push + workflow_dispatch only (deliberately no pull_request): no PR-controlled privileged code. Recipe matches docs/research/headless-hyprland-ci.md: vkms modprobe with linux-modules-extra fallback, `udevadm settle`, vkms card discovery, `docker run --privileged` archlinux:base-devel with CARD/UID_, seatd + AQ_DRM_DEVICES inside tests/ci/hyprland-ci.sh. `ubuntu-24.04` pinned as the research recommends. Runtime behavior on a runner UNVERIFIED (never run for Hypranium). |
| tests/ci/hyprland-ci.sh | OK (details UNVERIFIED) | Honest header ("Not run for Hypranium so far"). Arch package names all exist (hyprland, kitty, grim, jq, seatd, mesa, dbus, ttf-dejavu, python, python-pillow checked against archlinux.org package API); `archlinux:base-devel` tag exists; seatd accepts `-u` and `-l` (seatd.c getopt "u:l:"). `SEATD_VTBOUND`, the `hyprctl output create headless TEST-1` naming, and `Hyprland -c <lua>` are UNVERIFIED (no Hyprland here; the script has never run). |
| tests/ci/hyprland.lua | OK (UNVERIFIED) | Matches the research doc's minimal config (`hl.monitor`, `hl.config`); the Lua API of current Hyprland could not be exercised here. Header notes the hyprlang equivalent for 0.53.x. |
| README.md | SUSPECT | Feature and status claims match the code: tool names/verbs exist, nested default, no indicator in nested mode, doctor behaves as described (run here: 5 checks fail honestly with no session, exit 1). All relative links resolve. But `uv tool install hypranium` / `pipx install hypranium` / `uvx hypranium` / `claude mcp add ... uvx hypranium` target a package that is not on PyPI yet (404) - finding 8. |
| docs/PRD.md | SUSPECT | Source of truth and consistent with the delivered tool surface (docs/TOOL_SURFACE.md maps it). Stale on the Waybar module id: line 130 says `custom/ultron`, the shipped config is `custom/hypranium` (waybar/README.md:26,49; the rename is recorded in docs/BUILD_LEDGER.md:38). The ledger (line 213) also notes the PRD's `HYVIB_*` names are stale. |
| docs/TOOL_SURFACE.md | OK | Every row matches the registry: `_TOOL_NAMES` (server.py:59-70) and the acting list (server.py:6386-6388) register each named MCP tool; `ui_read` has no separate tool as stated (click_ui --value/--text exists in `hypranium --help`); read-only list at lines 37-41 is identical to server.json's and to `_OBSERVE_TOOLS`. |
| docs/LIVE_TEST_CHECKLIST.md | SUSPECT | Honest about nothing having run live (lines 3-14). Every command checked against the CLI exists except section 3: `HYPRANIUM_SESSION=nested uv run python -c "from hypranium import server; print(server.desktop_resize(1280, 720))"` fails with `NestedError: no nested desktop is running in this process` (ran it; require_nested at session.py:552-560, and nothing in that snippet calls ensure_session_env). Its "refused, not a traceback" expectation also does not hold for the raw call. |
| docs/research/headless-hyprland-ci.md | OK | Key claims spot-checked against sources today: noti-fi run 50993680173 `hyprland-focus` conclusion success (2026-12-22); arch-tracker run 47851068182 "Window tracking on Sway, GNOME and Hyprland" success (2026-12-07); monet-shot latest hyprland workflow run 42481089341 success (2026-11-08); Hyprland's own ci.yaml is clang-format/checks only and nix-test.yml builds `checks.x86_64-linux.tests` (hyprtester); Ubuntu 26.04 `hyprland` is 0.53.3+ds-4 (apt-cache here); all named repos exist. Claims about Weston/sway/KWin protocol versions and the 24.04/26.10 package table are UNVERIFIED here. Its workflow sketch has `on: [push, pull_request]` while the real workflow is push-only (a deliberate safety improvement, not a contradiction of the recipe). |
| docs/hypruse-ARCHITECTURE.md | SUSPECT | Entirely inherited: 24 mentions of hypruse/HYPRUSE, 0 of hypranium. Module map (line 8 `src/hypruse/`), "the 15 tools" (line 11), HYPRUSE_BACKGROUND (line 41) describe the base project, not this tree (src/hypranium/, 20+ tools). Not linked from README, but a contributor reading docs/ gets a false map. |
| docs/hypruse-CHANGELOG.md | SUSPECT | Historical base-project changelog, fine as history, but line 847 links `[Nix](README.md#nix)`: from docs/ that points at docs/README.md (does not exist) and the root README has no Nix section. Only broken link found. |
| docs/BUILD_LEDGER.md | OK | Historical build log; its rulings are consistent with the final tree (env prefix, Waybar id, session modes). Earlier entries (e.g. line 28 "needs a GPU render node") are superseded by the later research doc, which is what a chronological ledger is for. |
| waybar/README.md | SUSPECT | Module config, CSS classes and state semantics match hypranium-status.sh and indicator.py. Lines 45-46 say the beacon shows a robot "while a server or verb is running": only the MCP server (safety.init in server.py:6437) and `replay --execute` (cli.py:919-933) write beacon.json; ordinary CLI verbs only arm cleanup (safety.py:66-73, verbs.py:595). The file is also not shipped in the wheel or sdist (finding 9). |
| waybar/hypranium-status.sh | OK | Executable in git (100755), 0755 in wheel and sdist; jq-built JSON, liveness-checked pid, hides stale state; matches indicator.py's schema (mode/state/tool/pid/since) and waybar README's classes. Covered by tests/test_indicator.py (passes). |
| waybar/hypranium-beacon.sh | OK | Executable in git and in both artifacts; reads beacon.json fields written by safety.py (pid, last_action), jq-built JSON; tests/test_waybar.py covers hostile `last_action` injection and dead-pid hiding (passes; jq present here). |
| skills/hypranium/SKILL.md | OK | Every verb mentioned exists (`wait-for` is a documented alias, see `hypranium --help`); exit-code table matches the CLI's (0/1/2/3/4); frontmatter fields are valid Agent Skills fields; version 0.1.0 is asserted by tests/test_cli.py:30. Note (not a defect): allowed-tools pre-approves the observation verbs plus file_picker but not most acting verbs the body teaches, so those would prompt. |
| skills/hypranium/references/verbs.md | OK | 1262 lines; every TOC anchor resolves; every `hypranium <verb>` mention in the file is a real verb/alias (checked against `hypranium --help`). |
| skills/hypranium/references/recipes.md | OK | 454 lines; every internal anchor resolves; verbs referenced exist. |
| skills/hypranium/agents/openai.yaml | OK | Interface metadata only (display_name, short_description, default_prompt); shipped in the wheel at hypranium/skill/agents/openai.yaml. |
| LICENSE | OK | MIT, Copyright (c) 2026 Emilio (emilegend450); shipped verbatim in wheel dist-info/licenses and sdist. |
| THIRD_PARTY_NOTICES.md | OK | hypruse MIT text is verbatim the upstream LICENSE (fetched today); deskwright Apache-2.0 text is verbatim the canonical license (substring match after whitespace normalization), the appendix copyright line matches upstream, and the "no NOTICE file" claim is true (upstream NOTICE returns 404). Files ported from deskwright (ocr.py, cdp.py, record.py) each carry an in-file Apache-2.0 attribution. |

## Ranked findings

### Critical

None.

### Important

1. **The sdist cannot run its own test suite: `.claude-plugin/` is missing.**
   - File: pyproject.toml:43-49 (sdist include list) with tests/test_cli.py:33,37,45.
   - What is wrong: pyproject.toml:47 says the sdist ships the tests because "downstream packages run the tests from the sdist (#14)", but the sdist does not include `.claude-plugin/plugin.json` or `marketplace.json`, which two tests read.
   - Evidence: unpacked the built sdist and ran the full suite: 2682 passed, **2 failed** (`test_version_sources_agree`, `test_claude_plugin_runs_its_own_locked_source`, both FileNotFoundError on `.claude-plugin/plugin.json`), 6 skipped, 20 deselected.
   - Why it matters: downstream/distro packagers running the shipped tests get failures that have nothing to do with their build.
   - Suggested fix: add `"/.claude-plugin"` to the sdist include list (cheapest), or make the two tests skip when the directory is absent.

2. **docs/LIVE_TEST_CHECKLIST.md section 3's `desktop_resize` command always fails as written.**
   - File: docs/LIVE_TEST_CHECKLIST.md:92-95.
   - What is wrong: the snippet calls `server.desktop_resize(1280, 720)` in a fresh Python process without `session.ensure_session_env()`, so no nested desktop exists in that process.
   - Evidence: ran it: `hypranium.session.NestedError: no nested desktop is running in this process` (require_nested, session.py:552-560). The expected "refused (a normal error, not a traceback)" also does not hold for the raw call.
   - Why it matters: this is the owner's live-test checklist; a step that cannot work wastes a live-test session, and the nested path is precisely the one that is supposed to be testable before the Hyprland switch.
   - Suggested fix: add `from hypranium import session; session.ensure_session_env()` before the call (or run the check inside a serving MCP process), and wrap it if a clean refusal message is expected.

### Minor

3. **`anyio` is imported directly but not declared** - src/hypranium/server.py:6336 (`import anyio.to_thread`) vs pyproject.toml:22 (only `mcp`). It is guaranteed today only because mcp depends on anyio (uv.lock line 339). Fix: declare `anyio>=4` or use the SDK's own thread helper.

4. **ci.yml has no explicit `permissions:` block** - .github/workflows/ci.yml:1-16. The token gets the repository default (possibly write) instead of minimal access; hyprland-ci.yml:13-14 does set `contents: read`. Fix: add `permissions: contents: read`.

5. **Waybar README overstates the beacon's lifetime** - waybar/README.md:45-46 says a robot shows "while a server or verb is running". Only the MCP server (server.py:6437) and `replay --execute` (cli.py:919-933) write beacon.json; ordinary verbs call `safety.arm()` only (safety.py:66-73). Fix: say "while a server or replay is running".

6. **Broken internal link** - docs/hypruse-CHANGELOG.md:847 `[Nix](README.md#nix)`: docs/README.md does not exist and the root README has no Nix section. Fix: relink to the upstream README or drop the link.

7. **Inherited docs describe the base project, not this tree** - docs/hypruse-ARCHITECTURE.md:8 (`src/hypruse/`), :11 ("the 15 tools"), :41 (`HYPRUSE_BACKGROUND`); 24 hypruse mentions, 0 hypranium. Fix: update the paths/names or move them under docs/base/ with a note.

8. **Install/registration docs point at an unpublished package** - README.md:55-67 and server.json:12-21 describe PyPI package `hypranium` 0.1.0, but pypi.org/pypi/hypranium/json is 404 and the registry search returns "Not Found". Additionally the registry needs the ownership token `mcp-name: io.github.emilegend450/hypranium` in the README, which it does not carry (tests/test_cli.py:56-68 skips that check with this reason). Fix: publish before claiming the commands, or mark them "not yet published"; add the token when registering.

9. **waybar/README.md is not shipped although the wheel force-includes waybar** - pyproject.toml:41 maps the whole `waybar` dir into the wheel, but pyproject.toml:48 lists only the two scripts for the sdist, and `uv build` builds the wheel from the sdist, so the README reaches neither artifact (verified: wheel has only hypranium/waybar/*.sh). Fix: add `"/waybar/README.md"` (or `"/waybar"`) to the sdist include list.

10. **PRD and Waybar module id disagree** - docs/PRD.md:130 says `custom/ultron`; waybar/README.md:26,49 use `custom/hypranium` (rename documented in docs/BUILD_LEDGER.md:38). Fix: update the PRD.

## Unverifiable in this environment (UNVERIFIED)

- Python 3.11-3.13 support (classifiers): only 3.14 is installed here; the suite ran on 3.14.
- The hyprland-integration workflow's runtime behavior on a GitHub runner (vkms load, docker/seatd, `hyprctl output create headless TEST-1`, `Hyprland -c <lua>`, grim on vkms): never run for Hypranium; recipe claims verified only against the research doc and public run metadata.
- `SEATD_VTBOUND`: not found in seatd's current source; harmless if ignored, but unverified.
- docs/research/headless-hyprland-ci.md's protocol-version measurements (Weston/sway/KWin), Ubuntu 24.04 packaging, and the `ubuntu-latest` migration claim: not re-measured here.
- Live Hyprland/AT-SPI/browser/Waybar behavior of every tool (no Hyprland session, no browser): covered only by the fake-based suite (2684 passed).

2684 passed / 6 skipped / 20 deselected on the checkout (2 failed from the sdist); 10 findings: 0 Critical, 2 Important, 8 Minor; top 3: sdist missing .claude-plugin, broken desktop_resize checklist command, undeclared anyio import. Verdict: PASS with fixes - packaging, registry metadata, CI safety, notices and links are otherwise sound.
