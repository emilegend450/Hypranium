# Tool surface

How the registered MCP tools map to CLI verbs. `server.py` is the source of
truth; this table mirrors it for readers and checks that no tool or verb is
missing from the docs.

| MCP tool | CLI verb | Notes |
|---|---|---|
| `desktop_state` | `desktop` | |
| `window_layout` | `window_layout` | read-only layout report |
| `screen_shot` | `screenshot` | |
| `screen_zoom` | `zoom` | |
| `region_changed` | `region_changed` | |
| `frame_diff` | `frame_diff` | |
| `text_find` | `text_find` | OCR |
| `ui_tree` | `ui` | |
| `ui_find` | `ui_find` | |
| `ui_act` | `click_ui` | guarded |
| `ui_wait` | `wait_for` | also `wait-for` |
| `assert_state` | `assert_state` | |
| `marks` | `marks` | |
| `binds` | `binds` | |
| `pointer_act` | `pointer` | |
| `key_act` | `keyboard` | |
| `window_act` | `hypr` | window actions |
| `workspace_act` | `hypr` | workspace actions |
| `app_launch` | `launch` | |
| `use_bind` | `use_bind` | also `use-bind` |
| `sequence` | `sequence` | |
| `clipboard_io` | `clipboard` | opt-in: `HYPRANIUM_CLIPBOARD=1` |
| `browser_act` | - | MCP only; `browser` manages the bridge |
| `browser_eval` | - | MCP only |
| `screen_record` | - | MCP only |
| `file_picker` | `file_picker` | |
| `desktop_resize` | - | MCP only; hidden nested mode |
| `session_status` | - | MCP only |
| `health_check` | `doctor` | |

`ui_read` from the PRD §7 table has no separate tool: `ui_tree` returns
each element's value and `click_ui --value/--text` sets one.

Read-only mode (`HYPRANIUM_READONLY=1`) registers the observation tools and
the browser tools' observation subset: `desktop_state`, `window_layout`,
`screen_shot`, `screen_zoom`, `region_changed`, `frame_diff`, `text_find`,
`ui_tree`, `ui_find`, `marks`, `binds`, `ui_wait`, `assert_state`,
`health_check`, `session_status`, `browser_act`, `browser_eval` - the same
list `server.json` documents. `browser_act` and `browser_eval` refuse their
acting actions themselves in this mode.
