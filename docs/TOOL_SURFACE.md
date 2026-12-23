# Tool surface

The PRD's §7 table against what `server.py` actually registers (MCP names),
plus the CLI verb each one maps to (`hypranium <verb>`). Kept here so a
missing name is visible instead of living in a merge report.

| PRD §7 name | Registered tool | CLI verb | Notes |
|---|---|---|---|
| `desktop_state` | `desktop_state` | `desktop` | |
| `screen_shot` | `screen_shot` | `screenshot` | |
| `screen_zoom` | `screen_zoom` | `zoom` | |
| `text_find` | `text_find` | `text_find` | OCR (M3) |
| `ui_tree` | `ui_tree` | `ui` | |
| `ui_find` | `ui_find` | `ui_find` | M3 |
| `ui_act` | `ui_act` | `click_ui` | guarded (M3) |
| `ui_read` | - | - | no separate tool: `ui_tree` returns each element's value; `click_ui --value/--text` sets one |
| `ui_wait` | `ui_wait` | `wait_for` | |
| `pointer_act` | `pointer_act` | `pointer` | |
| `key_act` | `key_act` | `keyboard` | |
| `window_act` | `window_act` | `hypr` | |
| `workspace_act` | `workspace_act` | `hypr` | |
| `app_launch` | `app_launch` | `launch` | |
| `clipboard_io` | `clipboard_io` | `clipboard` | opt-in: `HYPRANIUM_CLIPBOARD=1` |
| `browser_act` | `browser_act` | - | MCP only; `browser` manages the bridge (M4) |
| `browser_eval` | `browser_eval` | - | MCP only (M4) |
| `screen_record` | `screen_record` | - | MCP only (M5) |
| `frame_diff` | `frame_diff` | `frame_diff` | M5 |
| `file_picker` | `file_picker` | `file_picker` | M5 |
| `desktop_resize` | `desktop_resize` | - | MCP only (M2) |
| `health_check` | `health_check` | `doctor` | |

Tools beyond the table (from the hypruse base or later milestones):
`marks`, `binds`, `use_bind`, `sequence`, `assert_state` (M3), `session_status`
(M2), `window_layout` and `region_changed` (M5), plus the opt-in
`clipboard_io`.

Read-only mode (`HYPRANIUM_READONLY=1`) registers the observation tools and
the browser tools' observation subset: `desktop_state`, `window_layout`,
`screen_shot`, `screen_zoom`, `region_changed`, `frame_diff`, `text_find`,
`ui_tree`, `ui_find`, `marks`, `binds`, `ui_wait`, `assert_state`,
`health_check`, `session_status`, `browser_act`, `browser_eval` - the same
list `server.json` documents. `browser_act` and `browser_eval` refuse their
acting actions themselves in this mode.
