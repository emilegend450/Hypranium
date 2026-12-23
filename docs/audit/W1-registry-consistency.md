# W1 - Tool registry consistency across every surface

- Date: 2026-12-22
- Repo: `/home/emiligend450/hypranium`, branch `main`, HEAD `85cce8d`
- Environment: Ubuntu 26.04 / GNOME, no Hyprland session. Unit tests and in-process registry
  dumps only; nothing here was live-tested against a compositor.
- Test run: `TMPDIR=/dev/shm uv run pytest -q` -> **2684 passed, 6 skipped, 20 deselected**
  (26.28 s).

## Scope and sources read

- `docs/PRD.md` (all of it, especially §7 tool surface and §8 indicator)
- `src/hypranium/server.py` - `_TOOL_NAMES` (59-70), `_TITLES`, `_OBSERVE_TOOLS`, the acting
  list in `build_app`, `_READONLY_DOCS`, every tool description (scanned in-process)
- `server.json` (all 104 lines)
- `skills/hypranium/SKILL.md`, `skills/hypranium/references/verbs.md`,
  `skills/hypranium/references/recipes.md`, `skills/hypranium/agents/openai.yaml`
- `src/hypranium/cli.py` (`_USAGE`, aliases, owner verbs) and `src/hypranium/verbs.py`
  (`OBSERVE`/`ACT`/`OWNER`, parser, `exit_for`, `render`)
- `docs/TOOL_SURFACE.md`, `README.md`, `docs/LIVE_TEST_CHECKLIST.md`, `waybar/README.md`
- Test pins: `tests/test_readonly.py`, `tests/test_results.py`, `tests/test_then_first.py`,
  `tests/test_verbs.py`, `tests/test_screenshot_mode.py`, `tests/test_cli.py`
- How the sets were obtained: built the MCP app in-process in three subprocesses (default,
  `HYPRANIUM_CLIPBOARD=1`, `HYPRANIUM_READONLY=1`) and parsed each surface with scripts -
  never by eyeballing.

## The source of truth

`src/hypranium/server.py` registers **29 tools with clipboard on** (28 with it off; clipboard
is opt-in) and **15 of them in read-only mode**. The PRD §7 table names 22 tools; 21 of them
are registered - `ui_read` is the only PRD name with no tool of its own, and
`docs/TOOL_SURFACE.md` says why (`ui_tree` returns values, `ui_act --value/--text` sets them).
Beyond the PRD table: `marks`, `binds`, `use_bind`, `sequence`, `assert_state`,
`session_status`, `window_layout`, `region_changed`.

No tool is registered twice, `_TOOL_NAMES` has no entry for an unregistered function, `_TITLES`
has no entry for an unregistered tool and every registered tool has a title (checked
in-process against the built app).

## Matrix

Legend: **ro** = named in the read-only env description (server.json documents only the
read-only set); **sec** = has its own section in `references/verbs.md`; **MCP-only** = listed
in verbs.md's "MCP-only tools"; **pin** = covered by a test set/count. All 29 are registered,
all are named in TOOL_SURFACE.md, and all are pinned by tests.

| Tool | server.py | server.json | skill | CLI verb | TOOL_SURFACE.md | test pin |
|---|---|---|---|---|---|---|
| `app_launch` | registered | - | sec `launch` | `launch` | yes | pin |
| `assert_state` | registered | ro | sec `assert_state` | `assert_state` | yes | pin |
| `binds` | registered | ro | sec `binds` | `binds` | yes | pin |
| `browser_act` | registered | - | MCP-only | - | yes | pin |
| `browser_eval` | registered | - | MCP-only | - | yes | pin |
| `clipboard_io` | opt-in | - | sec `clipboard` | `clipboard` | yes | pin |
| `desktop_resize` | registered | - | MCP-only | - | yes | pin |
| `desktop_state` | registered | ro | sec `desktop` | `desktop` | yes | pin |
| `file_picker` | registered | - | sec `file_picker` | `file_picker` | yes | pin |
| `frame_diff` | registered | ro | sec `frame_diff` | `frame_diff` | yes | pin |
| `health_check` | registered | ro | sec `doctor` | `doctor` | yes | pin |
| `key_act` | registered | - | sec `keyboard` | `keyboard` | yes | pin |
| `marks` | registered | ro | sec `marks` | `marks` | yes | pin |
| `pointer_act` | registered | - | sec `pointer` | `pointer` | yes | pin |
| `region_changed` | registered | ro | sec `region_changed` | `region_changed` | yes | pin |
| `screen_record` | registered | - | MCP-only | - | yes | pin |
| `screen_shot` | registered | ro | sec `screenshot` | `screenshot` | yes | pin |
| `screen_zoom` | registered | ro | sec `zoom` | `zoom` | yes | pin |
| `sequence` | registered | - | sec `sequence` | `sequence` | yes | pin |
| `session_status` | registered | ro | MCP-only | - | yes | pin |
| `text_find` | registered | ro | sec `text_find` | `text_find` | yes | pin |
| `ui_act` | registered | - | sec `click_ui` | `click_ui` | yes | pin |
| `ui_find` | registered | ro | sec `ui_find` | `ui_find` | yes | pin |
| `ui_tree` | registered | ro | sec `ui` | `ui` | yes | pin |
| `ui_wait` | registered | ro | sec `wait_for` | `wait_for` | yes | pin |
| `use_bind` | registered | - | sec `use_bind` | `use_bind` | yes | pin |
| `window_act` | registered | - | sec `hypr` | `hypr` | yes | pin |
| `window_layout` | registered | ro | sec `window_layout` | `window_layout` | yes | pin |
| `workspace_act` | registered | - | sec `hypr` | `hypr` | yes | pin |
| `ui_read` (PRD only) | absent | - | absent | - | yes (documented as "-") | - |

The read-only set agrees exactly across all four places that carry it: the registry (15),
`server.json:37`, `docs/TOOL_SURFACE.md:37-42` and `tests/test_readonly.py:9-11` (set
difference empty in each check). `_OBSERVE_TOOLS` order also matches `server.json`'s list
order. The CLI parser has 32 canonical verbs; `_USAGE` lists every one except `browser-host`,
which is the native-messaging entry point Chrome starts and which verbs.md tells the user
never to run. Every CLI flag in the parser is documented in its verb section or in
Conventions, and every `--flag` a verb section names belongs to that verb or to another one
being referenced.

## Findings

### Critical

None.

### Important

**1. `region_changed` exits 0 on a timeout, but the skill documents exit 4.**
- `src/hypranium/verbs.py:700-741` (`exit_for`) has no `region_changed` branch; a timeout
  result is a dict, so it falls through to `return EXIT_OK` at 741. Verified:
  `exit_for("region_changed", {"changed": False, ...}) == 0`.
- `skills/hypranium/references/verbs.md:502` says "on a timeout it prints the largest change
  seen and exits 4".
- Why it matters: this is the same "ran but produced no result" contract the project applies
  to `wait_for`, `ui`, `marks`, `text_find` and `assert_state` (all exit 4). A shell caller or
  agent harness that trusts the exit code treats "nothing changed before the timeout" as a
  successful observation and can act on a screen that never changed.
- Suggested fix: add a `region_changed` branch returning `EXIT_NORESULT` when the result is a
  dict with `changed` false (and keep 0 on a change).

### Minor

**2. `SKILL.md` allowed-tools covers one acting verb but not the acting verbs the skill
teaches.**
- `skills/hypranium/SKILL.md:17` allows `file_picker` (acting: it presses Return and a
  confirm button) but not `click_ui`, `keyboard`, `pointer`, `hypr`, `launch`, `use_bind`,
  `sequence` or `clipboard`, all of which the same file tells the agent to run
  (`SKILL.md:41-63`, `92-110`).
- Why it matters: `allowed-tools` is the skill's capability list; either it is
  observation-only (then `file_picker` does not belong) or it should cover what the skill
  instructs. As is, the one acting verb that is pre-approved is the one that can press a
  dialog's Save/Open button.
- Suggested fix: decide the intent - drop `file_picker`, or add the other acting verbs (and
  `clipboard` if the skill may use it).

**3. `server.json` documents 15 of the 19 `HYPRANIUM_*` variables the code reads.**
- `server.json:22-101` lists SESSION, SCREENSHOT_MODE, READONLY, CHROMIUM_A11Y, CONFINE,
  BACKGROUND, AGENT_WORKSPACES, AUTH_GUARD, STRICT, MARK, CLIPBOARD, JOURNAL,
  JOURNAL_MAX_BYTES, JOURNAL_TEXT, DRYRUN.
- The code also reads `HYPRANIUM_LAUNCH_A11Y` (`src/hypranium/server.py:4325,4357`, printed by
  `hypranium a11y` at `src/hypranium/cli.py:452`, documented in `SKILL.md:248` and
  `verbs.md:1188`), `HYPRANIUM_MAX_IMAGE_BYTES` / `HYPRANIUM_MAX_IMAGE_EDGE`
  (`server.py:372-373`), `HYPRANIUM_BROWSER_DIR` (`src/hypranium/browser.py:101`) and
  `HYPRANIUM_AGENT_FILL` (`src/hypranium/background.py:110`, documented at
  `verbs.md:111,989`).
- Why it matters: registry metadata is the only place a directory user reads the server's
  settings from; `LAUNCH_A11Y` in particular is a user-facing setting with no registry entry.
- Suggested fix: add at least `HYPRANIUM_LAUNCH_A11Y` (and decide on the tuning/debug ones).

**4. Nothing ties the read-only lists in `server.json` / `TOOL_SURFACE.md` to the registry.**
- The code sets are pinned (`tests/test_readonly.py:9-14`, `tests/test_results.py:62`), but the
  two prose lists are not read by any test. They were wrong in several milestones and were
  only caught by review.
- Why it matters: the same list is copied in four places; a test comparing them would make a
  future drift fail instead of being merged.
- Suggested fix: one test that parses both lists and asserts equality with the registered
  read-only names.

**5. PRD §8 names the Waybar module and the state schema differently from what ships.**
- `docs/PRD.md:128-130` names the module `custom/ultron` and the state object without `pid`;
  the shipped module is `custom/hypranium` (`waybar/README.md:26`) and
  `src/hypranium/indicator.py:6-8,68` also writes `pid`.
- Why it matters: the PRD is the source of truth for the registry audit, and a reader
  following §8 configures a module name that does not exist. The PRD itself calls these
  "proposals to refine", so this is documentation drift rather than a code bug.
- Suggested fix: update PRD §8 to the shipped names/schema (or record the ruling next to it).

**6. The `_USAGE` test does not cover the `browser` verb.**
- `tests/test_verbs.py:97-100` iterates `verbs.OBSERVE + verbs.ACT + verbs.OWNER +
  ("clipboard", "serve")`; `browser` is in `_USAGE` (`src/hypranium/cli.py:1111`) but not in
  any of those tuples, so a dropped `browser` line would not fail the test.
- Why it matters: the pin exists to stop exactly that drift, and it already has a hole.
- Suggested fix: add `"browser"` (and decide about the internal `browser-host`).

## What is consistent (checked, no finding)

- Read-only set: registry = `server.json` = `TOOL_SURFACE.md` = test pin, all 15, same order.
- Full set: 29 with clipboard; count pinned (`tests/test_results.py:62`) and union pinned
  (`tests/test_readonly.py:142`).
- Tool descriptions and INSTRUCTIONS/READONLY/BACKGROUND text name no tool that is not
  registered (scanned in-process for old call-style names).
- `_TOOL_NAMES`, `_TITLES`: no dead or missing entries.
- CLI parser dests map to the tool parameters (only the documented normalize rewrites:
  `--all`, `--at/--dx/--dy`, `--wait`, `--no-stop`).
- Every parser flag is documented in its section or Conventions.
- No doc names a tool that does not exist, except `ui_read` in the PRD, which
  `docs/TOOL_SURFACE.md:19` reconciles.
- Versions agree everywhere: `pyproject.toml:3`, `src/hypranium/__init__.py:3`,
  `server.json:6,17`, `.claude-plugin/plugin.json:3`, pinned by `tests/test_cli.py:17-38`.
- Browser tools are registered only outside read-only mode, but that is consistent across
  every surface (they are in the acting set, not the read-only list) - a conservative choice,
  not a gating hole.

Counts: 29 registered tools (15 read-only; clipboard opt-in) across 6 surfaces, 0 Critical, 1 Important, 5 Minor.
Top 3: region_changed timeout exits 0 while verbs.md promises 4; SKILL.md allowed-tools covers file_picker but not the acting verbs it teaches; server.json omits HYPRANIUM_LAUNCH_A11Y (and 3 tuning/debug vars) that the code reads.
Verdict: CHANGES NEEDED
