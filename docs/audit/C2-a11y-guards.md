# C2 - Accessibility and semantic guards audit

- Repo: `/home/emiligend450/hypranium`, branch `main`, HEAD `85cce8d`
- Environment: Ubuntu 26.04 / GNOME session, no Hyprland. A live AT-SPI bus exists but
  no live compositor tests were run; unit tests and fixtures are the ceiling.
- Method: every file in scope read at HEAD; AT-SPI calls checked one by one against the
  D-Bus interface XML from at-spi2-core (`https://raw.githubusercontent.com/GNOME/at-spi2-core/main/xml/*.xml`,
  fetched during the audit) and against the local `Atspi-2.0.gir`
  (`/var/lib/flatpak/runtime/org.gnome.Sdk/x86_64/50/.../share/gir-1.0/Atspi-2.0.gir`) for the
  `Role` and `StateType` enums; compared with the fork origin
  (`~/.cache/hypruse-base`) and deskwright (`~/.cache/deskwright/deskwright/atspi.py`, `atspi_ui.py`,
  `semantic.py`).
- Test run: `TMPDIR=/dev/shm uv run pytest -q` -> **2684 passed, 6 skipped, 20 deselected**
  (skips: MCP registry token 1, no Lua interpreter 4, no imagemagick 1).

## Per-file table

| File | Verdict | Evidence |
|---|---|---|
| `src/hypranium/a11y.py` | SUSPECT | Every D-Bus interface, method, signature, property, role number and state bit matches the spec; one heuristic gap in `modal_dialog` (`_MODAL_ROLES`, a11y.py:1633) and one deprecated property (`Application.Version`, a11y.py:1556). |
| `src/hypranium/trust.py` (a11y-facing) | OK | `guard_auth_client` (trust.py:925) is positive-detection by class only; `guard_password_field` (trust.py:960) is opt-in, fail-open on an unreadable tree and refuses on a positive password role; both use only real a11y calls (`a11y.connect`, `app_for_pid`, `focused_role`, `PASSWORD_ROLE`). |
| `src/hypranium/server.py` (ui tools) | SUSPECT | Interfaces/calls all real; identity checks are live; password read-back is gated by role number and text is digested. Modal scope starts from one frame (I1) and the foreground pointer press ignores `_unsure` (I2). |
| `~/.cache/deskwright/deskwright/atspi.py`, `atspi_ui.py`, `semantic.py` (comparison) | OK | Its path model is "resolve fresh every call, never cache"; `_check_identity` (atspi.py:604) refuses on expected-name/role mismatch; `_write_text` (atspi.py:760) loops for the exact intended text; password text access is refused (semantic.py:558); modal is judged from the compositor window list (semantic.py:159). |

## AT-SPI spec verification (what the code calls)

All names are from the at-spi2-core XML for the `org.a11y.atspi.*` interfaces, which is the
normative D-Bus description.

| Interface | Call in code | Spec | Verdict |
|---|---|---|---|
| `Accessible` | `GetChildren` (a11y.py:411, 632) | `a(so)` | OK |
| `Accessible` | `GetRole` (a11y.py:611) | `() -> u` | OK |
| `Accessible` | `GetRoleName` (a11y.py:618) | `() -> s`, optional | OK, with number fallback |
| `Accessible` | `GetState` (a11y.py:674) | `() -> au` | OK |
| `Accessible` | `GetInterfaces` (a11y.py:689) | `() -> as` | OK |
| `Accessible` | `GetAttributes` (a11y.py:990) | `() -> a{ss}` | OK |
| `Accessible` | `GetRelationSet` (a11y.py:1424) | `() -> a(ua(so))` | OK |
| `Accessible` | props `Name`, `Parent`, `ChildCount` | `s`, `(so)`, `i` | OK |
| `Component` | `GetExtents(u)` with `COORD_WINDOW=1` (a11y.py:656) | `u -> (iiii)`, 1 = toplevel window | OK |
| `Component` | `GrabFocus` (a11y.py:1539) | `() -> b` | OK |
| `Action` | `DoAction(i)` (a11y.py:1786) | `i -> b` | OK |
| `Action` | `GetName(i)` (a11y.py:1514, 1313) | `i -> s` | OK |
| `Action` | property `NActions` (a11y.py:1529, 1307) | `i` read | OK |
| `Text` | property `CharacterCount` (a11y.py:725, 1387, 1547) | `i` | OK |
| `Text` | `GetText(ii)` (a11y.py:723) | `ii -> s` | OK |
| `Text` | property `CaretOffset` (a11y.py:1576) | `i` | OK |
| `Value` | props `CurrentValue` (rw), `MinimumValue`, `MaximumValue` (a11y.py:731-733, 1716) | `d` | OK |
| `EditableText` | `InsertText(isi)` (a11y.py:1583) | `isi -> b` | OK |
| `EditableText` | `SetTextContents(s)` (a11y.py:1850) | `s -> b` | OK |
| `Application` | props `ToolkitName`, `Version` (a11y.py:1556-1557) | `s`; `Version` is deprecated in favour of `ToolkitVersion` (M3) | OK with caveat |
| `Document` | `GetAttributes` (a11y.py:1191) | `() -> a{ss}` | OK |
| `Registry`/desktop root | `Accessible.GetChildren` at `/org/a11y/atspi/accessible/root` (a11y.py:416) | root object documented in `Accessible.xml` | OK |
| `org.freedesktop.DBus` | `GetConnectionUnixProcessID(s)` (a11y.py:377) | `s -> u` | OK |
| `Properties` | `Get` / `Set` via `org.freedesktop.DBus.Properties` (a11y.py:362, 373) | standard | OK |

No invented API was found.

## State and role constants

Verified against `Accessible.xml`'s StateType and Role lists (and the GIR Role enum):

- States used (a11y.py:54-58, 99, 1634, 1708): busy 3, checked 4, editable 7, enabled 8,
  focused 12, modal 16, pressed 20, sensitive 24, showing 25, vertical 29, visible 30,
  manages-descendants 31 - all match.
- Roles used: password text 40, label 29, document web 95, application 75, file chooser 19,
  combo box 11, toggle button 62, scroll bar 48, push button 43, and the sets
  `_CHECKABLE_ROLES {7,8,44,45,62}`, `_TEXT_ROLES {61,79}`, `_VALUE_ROLES {51,52}` - all match.
- `_ROLE_NAMES` (131 entries, 0-130) matches the documented role names 0-130. (The C enum in
  the local GIR spells 43 `push_button` and adds the `last_defined` sentinel at 131; the
  D-Bus XML documents 43 as `ATSPI_ROLE_BUTTON`, which is what the table says.)
- Relation types `LABEL_FOR=1`, `LABELLED_BY=2` match.
- `COORD_WINDOW=1` matches Component.xml.

## Divergences from the fork origin (hypruse 0.17.0)

Only the package rename, plus these intentional additions, all verified correct:

| Change | Where | Verdict |
|---|---|---|
| `_STATE_MODAL` (16) | a11y.py:58 | Correct per spec |
| `role_label()` | a11y.py:604 | Correct; bounds-checked |
| `flags()` | a11y.py:756 | Agrees with `element_value` on checked (PRESSED for checkable roles) |
| `role=` filter in `find_elements` | a11y.py:1079-1103 | Correct; applies to the field a label expands to, not the label |
| `_role` on element records | a11y.py:1255, 1474 | Private key, filtered from public output |
| `modal_dialog()`, `is_descendant()` | a11y.py:1632-1670 | Structurally correct; heuristic limits in M1 |
| `confirm_button()` / `CONFIRM_NAMES` (M5) | a11y.py:1706-1735 | Reads only role/states/name; presses only the one showing, sensitive confirm button |

## Comparison with deskwright semantics

| Concern | deskwright | hypranium | Note |
|---|---|---|---|
| expected identity | mandatory on a path press (`atspi.py:656`), checked live (`:604`) | optional `expect_name`/`expect_role` on `ui_act`, checked live (`server.py:2557`) | hypranium targets by a name resolved live, so the check is an extra proof, not the only guard (M4) |
| read-back | loops until the exact intended text appears, else refuses (`atspi.py:760`) | one read after 50 ms; a mismatch is reported, not refused (`server.py:3443`) | honest, but weaker than desk (M5) |
| password fields | excluded from text access (`semantic.py:558`), text-bearing args redacted in the journal (`journal.py:105`) | `element_value` gated by role number; set refused without `allow_auth`; never read back (`server.py:3390-3411`) | equivalent protection |
| modal | compositor window list: `modal` + `transient_for` (`semantic.py:159`) | AT-SPI `MODAL`+`SHOWING` state under the window frame (`server.py:2583`) | AT-SPI approach cannot see a modal in a sibling toplevel (I1) |
| find semantics | `ui_find` returns index paths, valid only while the tree is unchanged (`atspi.py:431`) | `ui_find` returns `(service, path)` refs plus a listing index (`server.py:1143`) | hypranium refs are object references; still re-checked live before acting |

## Ranked findings

### Important

**I1. Modal scope starts at one window frame, so a modal in a sibling toplevel is missed.**
`server.py:2583-2610` (`_guard_modal`), `server.py:3088-3093` (`_chooser_modal`), with
`server.py:982-999` (`_tree_frame`) and `a11y.py:536-560` (`window_frame`).
*What:* the modal scan starts at the one frame `window_frame` picked for the target
window. A separate dialog window of the same app (a `GtkMessageDialog`, the "replace
file?" prompt) is a second FRAME under the application root - `Accessible.xml` documents
role 75 APPLICATION as "may contain ATSPI_ROLE_FRAME objects", and 23 FRAME as "A top
level window with a title bar". A scan rooted at the target's frame never reaches it.
*Why it matters:* the guard would not fire exactly when a modal is up, and the press
would land in the dialog while the result names the control that was asked for. The
file-picker's "never answer replace?" promise depends on the same scan.
*Fix:* when `_guard_modal` sees no modal under the frame, scan the application root (the
frame's top ancestor) and refuse unless the target is inside the modal found there; or
check every frame of the app. Keep it bounded.
*Confidence:* the tree structure is from the spec; that a GTK message dialog is a
separate toplevel frame is UNVERIFIED here (no live app).

**I2. The foreground pointer press never checks `_unsure`.**
`server.py:1065-1069` sets `_unsure` on handles when the frame is not proven to be this
window's; `server.py:3254` (`_click_in_background`) and `server.py:3346` (`_set_control`)
refuse it, but the foreground path (`server.py:2464-2522`) clicks the computed point
regardless.
*Why it matters:* an unproven frame can belong to a same-titled other window of the app;
its window-relative extent then maps to a wrong global point that may still fall inside
this window's rect, so the click can press a different control than the one named.
*Fix:* refuse `_unsure` in the foreground path too, or say it in the result and require
`expect_name`/`expect_role` to proceed.
*Note:* inherited from the base; the same `_UNSURE` note is what `ui` prints.

### Minor

**M1. `_MODAL_ROLES` is a role allow-list.** `a11y.py:1633` reads MODAL only on roles
{2,16,23,69,101,102}. A modal exposed with another role (a panel popover, or a toolkit that
puts MODAL on the file-chooser widget, role 19) is invisible to the scan. The trade-off is
documented (one state read per object); extending the set costs little.

**M2. Modal guard fails open when the tree read raises.** `server.py:2591-2598` returns on
`A11yError` instead of refusing or saying so. The action then proceeds unscoped while the
mark/action path may still work by object reference. Prefer refusing when the scope cannot
be read, or at least note it in the result.

**M3. `Application.Version` is deprecated.** `a11y.py:1556` reads it; `Application.xml`
says to use `ToolkitVersion`. `Version` is still implemented by toolkits, but a read of
`ToolkitVersion` first, falling back to `Version`, is what the spec asks.

**M4. `_element()` is dead code.** `a11y.py:1444` is never called (only its behaviour is
mirrored by `_elements`). Harmless, but it is an untested second implementation of the
record shape.

**M5. Exact text read-back is reported, not refused.** `server.py:3443-3451`: a field that
does not hold the requested text still returns normally ("the field holds other text than
given"). deskwright refuses in that case. The result is honest, but a caller that only
reads exit status sees success.

**M6. `assert_state("window_focused")` with no `target` is a tautology.**
`server.py:4683-4688` resolves "" to the active window and then asserts it is active. It
proves "some window is active", not the window the caller meant. Require a target, or
assert something specific (a class/title) when it is empty.

**M7. `expect_name`/`expect_role` are optional.** `server.py:2465`. deskwright makes them
mandatory before pressing a path-addressed widget because a path alone is stale. Here the
target is resolved live by name, but a `ref` is path-addressed like deskwright's and gets
no automatic identity from `ui_find`'s result. Consider carrying the identity in the ref
or requiring `expect_*` for `ref=` presses.

**M8. `_after_state` swallows every exception.** `server.py:2625`. Deliberate
("a report only"), but it means a broken a11y connection after a click is silent. A note
in the result would keep it honest.

## Verified strengths (for balance)

- Password protection is enforced by role NUMBER in `element_value` (`a11y.py:713`),
  not by a name string: password text never enters `ui`, `ui_find`, `marks`,
  `assert_state`, `wait_for` hits or the journal. `_set_control` refuses before any read
  (`server.py:3390`), and `_shown()` digests every string before a result line
  (`server.py:2632`).
- Identity checks are live reads (`a11y.element_now`, server.py:2568), never cached; the
  recalled-control fast path re-reads name, role, states and extents (`server.py:855-907`).
- Every a11y D-Bus name, method, signature, property, role and state used is real.
- Dry runs and trust guards run before any AT-SPI write in every acting path.

## Not verified (UNVERIFIED)

- Live behaviour against real GTK/Qt/Chromium trees (no Hyprland session here).
- Whether a specific toolkit puts MODAL on a sibling toplevel vs. embedding dialogs
  (I1's practical frequency).
- Toolkit-specific text length units in `InsertText` (GTK bytes, Qt UTF-16 units,
  a11y.py:1585-1590) - the code's comments claim field-tested behaviour; the D-Bus spec
  says bytes.
- Chromium web-subtree scale calibration (`_document_transform`).

9 findings (0 critical, 2 important, 7 minor); top 3: I1 modal scope from one frame, I2 foreground press ignores `_unsure`, M3 deprecated Application.Version
Verdict: the a11y layer is spec-clean and the password/identity guards are sound; modal scoping has a structural blind spot worth fixing before trusting it.
Confidence: high on the spec checks and the code-level findings; medium on how often I1 occurs in real apps.
