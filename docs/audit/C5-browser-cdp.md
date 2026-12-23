# C5 - Browser bridge, CDP and Chromium integration

- Date: 2026-12-22
- Repo: `/home/emiligend450/hypranium`, branch `main`, HEAD `85cce8d`
- Environment: Ubuntu 26.04 / GNOME, no browser and no Hyprland session; unit tests
  and fixtures are the ceiling. Nothing here was live-tested against a browser.
- Test run: `TMPDIR=/dev/shm uv run pytest -q` -> **2684 passed, 6 skipped,
  20 deselected** (27.33 s).

## Scope and sources read

Files audited, read in full:

- `src/hypranium/browser.py` (676 lines)
- `src/hypranium/cdp.py` (706 lines)
- `src/hypranium/chromium.py` (141 lines)
- `browser_act` and `browser_eval` with their helpers in `src/hypranium/server.py`
  (`_browser_client`, `_remember_snapshot`, `_snapshot_view`, `_browser_failed`,
  `_BROWSER_PLAN` at 4812-5077, `_with_a11y_env` at 4353-4368, registration at
  6386-6388)
- Tests: `tests/test_browser.py` (43), `tests/test_cdp.py` (25),
  `tests/test_chromium.py` (11)

Compared against:

- `~/.cache/hypruse-browser` (connorhet's fork of hypruse): `src/hypruse/browser/`
  `framing.py`, `host.py`, `client.py`, `install.py`, `chromium.py`, and the
  `browser` tool in `src/hypruse/server.py`; `tests/test_browser.py`.
- `~/.cache/deskwright`: `deskwright/browser.py` (`browser_devtools`),
  `deskwright/agent_browser.py`.
- Specs actually fetched and read for this audit:
  - Chrome native messaging:
    <https://developer.chrome.com/docs/extensions/develop/concepts/native-messaging>
  - CDP HTTP endpoints and security notes:
    <https://chromedevtools.github.io/devtools-protocol/>
  - RFC 6455: <https://www.rfc-editor.org/rfc/rfc6455>
  - Protocol schemas (to verify every method and field used):
    <https://raw.githubusercontent.com/ChromeDevTools/devtools-protocol/master/json/js_protocol.json>
    and `.../browser_protocol.json`

## Per-file table

| file | verdict | evidence |
|---|---|---|
| `src/hypranium/browser.py` | OK | Framing is a 4-byte length + UTF-8 JSON with the documented 1 MB / 64 MiB caps; relay, id swapping, socket 0600 in a 0700 dir and manifest layout match `~/.cache/hypruse-browser/src/hypruse/browser/`; 43 tests pass. |
| `src/hypranium/cdp.py` | SUSPECT | RFC 6455 client (masking, fragmentation, ping/pong, close) and `/json/list` discovery (loopback-only, proxy bypass, redirect guard) are correct, but `navigate` accepts any URL scheme, `file://` included (finding 1); 25 tests pass. |
| `src/hypranium/chromium.py` | OK | File-based Chromium detection and the shell-safe rewrite match the fork's `chromium.py`; the glob expansion at 132-140 has a quoting caveat (finding 8); 11 tests pass. |
| `server.py` `browser_act` / `browser_eval` | OK | Guards, dry-run plans, snapshot bookkeeping and acting-only registration follow the surrounding tool style; seat re-arm and read-only gating gaps are findings 2 and 3. |

## Findings

### Important

**1. `navigate` accepts any URL scheme, so a page can be pointed at local files.**
`cdp.py:653-663` (`check`) only requires a non-empty `url`, and `cdp.py:620-643`
(`_navigate`) hands it straight to `Page.navigate`. `browser_act`'s `open`
refuses everything but http(s) (`server.py:4956-4961`, and the extension
refuses the rest), but `browser_eval navigate` accepts `file://`, `data:` and
`javascript:`. `Page.navigate` is browser-initiated, so `file:///home/<user>/.ssh/id_rsa`
can be displayed, and the very next `evaluate` can read `document.body.innerText`:
a local-file read that a page's injected instructions can steer an agent into.
Why it matters: page content is untrusted input, and this is the one path that
turns "read the page" into "read the disk". Suggested fix: in `check`, require
`urllib.parse.urlsplit(url).scheme in ("http", "https", "about")` (or allow
`about:blank` only), mirroring `browser_act`'s open.

### Minor

**2. `browser_act` does not re-arm the seat baseline after most acting actions.**
`server.py:4983-5011`: `click`, `type`, `open`, `close`, `back` and `forward`
act, but only `activate` calls `trust.remember_seat()` (`server.py:4999`).
Under `HYPRANIUM_STRICT`, a click that opens a popup or window changes the
focus, and the next action is then refused with "the seat moved" - caused by
the agent's own action. Fix: call `trust.remember_seat()` after every
successful acting action.

**3. Read-only mode hides the observation half of the browser tools.**
`server.py:6386-6388` registers `browser_act` and `browser_eval` only as
acting tools, so `HYPRANIUM_READONLY=1` exposes neither `tabs`, `snapshot`,
`targets`, `console` nor `screenshot` (verified: 15 tools listed, no browser
one). Read-only mode is exactly where observation-only work belongs. Fix:
register both in both modes and refuse the acting actions when `READONLY`
(`browser_act`: `click`, `type`, `scroll`, `open`, `activate`, `close`, `back`,
`forward`; `browser_eval`: `evaluate`, `navigate`), or split the observation
actions into their own tool.

**4. `seconds=0` silently listens for 2 seconds.** `cdp.py:646-650`:
`raw = default if value in (None, 0) else value` treats an explicit 0 as
unset, and `seconds`'s documented range starts at 0 (`cdp.py:675`). Verified:
`_number(0, "seconds", 2.0, 0.0, 30.0) == 2.0`. Fix: only `None` means the
default (`raw = default if value is None else value`), and let `timeout=0`
keep its "unset" meaning in the tool layer.

**5. A dry run validates less than the real call.** `cdp.py:653-663` (`check`)
checks port, action, expression and url, while `run()` also validates `host`
(`_host`, 673), `timeout` and `seconds` (`_number`, 674-675) and `target` at
discovery. `server.py:5062-5070` rehearses through `check` only, so
`browser_eval("evaluate", 9222, host="evil.com", expression="1")` prints a plan
the real call refuses - against the contract stated at `cdp.py:654-655`
("a rehearsal must refuse exactly what the real call refuses").

**6. The native-message length is hardcoded little-endian.** `browser.py:42`
`_LENGTH = struct.Struct("<I")`; the protocol is "32-bit message length in
native byte order" (Chrome native messaging doc). Hyprland targets
little-endian machines, so this is theoretical, but the docstring claim of
"native byte order" would be false on a big-endian host; say "little-endian,
as every Hyprland target is" or use `"="` in the struct format.

**7. The WebSocket client is lenient where RFC 6455 requires failing.**
`cdp.py:132-145` validates the status line and `Sec-WebSocket-Accept` but not
the `Upgrade`/`Connection` response headers (RFC 6455 §4.1 requires the client
to fail the connection when they are missing or wrong), and `cdp.py:212-215`
accepts masked server frames (RFC 6455 §5.1: a client MUST fail the connection
on a masked frame from the server). Not exploitable here - the peer is loopback
Chrome - but the checks are one line each.

**8. The Chromium rewrite glob-expands arguments that were quoted.**
`chromium.py:132-140`: `shlex.split` loses quoting, then every argument goes
through `glob.glob`, so `--path='*.png'` is expanded where the shell would keep
it literal. `~` and glob expansion were added to preserve what a shell would
do, but quoted tokens lose their meaning. Fix: expand only tokens that were
unquoted (keep the raw token alongside the split one) or drop globbing and keep
`expanduser` only.

**9. Two hosts starting at once can take the same socket slot.**
`browser.py:488-498`: the free-slot list is computed, then `_bind` unlinks and
binds; a second host starting in the same window picks the same slot and its
`_bind` unlinks the first host's live socket, leaving that profile unreachable
while its host runs. Inherited from `~/.cache/hypruse-browser/src/hypruse/browser/host.py:253-262`.
Fix: bind with an exclusive lock (or retry the next slot on failure).

**10. `browser status` can crash on a malformed host.** `browser.py:615-622`
catches only `BrowserUnavailable`; a host that answers with invalid JSON makes
`_read_wire_line` raise `ValueError`, which escapes through `status()` into the
doctor. Fix: catch `(BrowserUnavailable, BrowserError, ValueError)` and skip
that slot.

**11. `BrowserClient.call` connects before taking the client lock.**
`browser.py:220-221`; upstream (`client.py:145-149` of the fork) acquires the
lock first. Two threads sharing one client could each create a socket, one
leaked and both reading the same host stream. The tools create one client per
call and the server serializes tool calls, so this is theoretical.

**12. A stuck client can stall the relay.** `browser.py:297-305` sends to
clients with a plain blocking `sendall`, and client sockets are set blocking
(`browser.py:507`), from the thread that reads the browser pipe: one client
that stops reading blocks events for every client and for the pipe. Inherited
from upstream `host.py:61-68`. Fix: a per-client send timeout, dropping a
client that times out.

**13. WebSocket test gaps.** `test_the_mask_is_its_own_inverse` passes for any
deterministic XOR stream, so a wrong mask would not be caught (a
known-answer test would; the implementation is correct - verified by hand
against a per-byte XOR). Untested branches: RSV bits, masked server frames,
oversized frames, continuation-without-start, 126/127-bit send lengths, and
the handshake's Upgrade/Connection checks (which do not exist, finding 7).

## Comparison notes (deltas from the references)

- `browser.py` vs `~/.cache/hypruse-browser/src/hypruse/browser/`: the same
  protocol, id swapping, event fan-out, slot scheme, `umask(0o177)` bind and
  manifest fields. Intentional deltas: the host is silent on stderr (upstream
  logs), `serve_host` returns 0/1 instead of the three-way enum, the
  `upload`/`top_sites` client ops are not ported (the tool surface is trimmed),
  and `call` keeps a whole-call deadline rather than upstream's lock-acquisition
  deadline. The host name stays `dev.hypruse.browser` because the external
  extension connects to it by name (`browser.py:44`).
- `cdp.py` vs `deskwright/browser.py`: same WebSocket/session/discovery design
  and the same stdlib-only rationale; trimmed to five actions and to the
  server's PNG packaging, and hypranium added the loopback redirect guard and
  the `/proc` port-owner report, which deskwright lacks.
- `chromium.py` vs the fork's `chromium.py`: identical detection and rewrite,
  plus the `~`/glob expansion from a review round (finding 8).
- Attribution: MIT headers on `browser.py` and `chromium.py` (Ilyas Khallouki,
  via connorhet's fork), Apache-2.0 header on `cdp.py` (deskwright
  contributors), and both full license texts in `THIRD_PARTY_NOTICES.md`
  (lines 7 and 33). The upstream deskwright LICENSE's appendix names
  "Copyright 2026 deskwright contributors", which the header matches.
- No invented flag, field, endpoint or API was found: `--force-renderer-accessibility`,
  `--remote-debugging-port`, `--user-data-dir` are real Chromium switches (the
  first as used by the fork and `cli.py`), `/json/list` and its descriptor fields
  are in the fetched CDP doc, and every CDP method/parameter used
  (`Runtime.evaluate` with `returnByValue`/`awaitPromise`/`timeout`,
  `Page.navigate` with `url` -> `loaderId`/`errorText`, `Page.captureScreenshot`
  -> `data`, `Page.enable`, `Page.loadEventFired`, `Runtime.enable`,
  `Log.enable`) exists in the fetched protocol schemas.

## Verdict

The bridge is a faithful port of a working design and the CDP client is
correct at the wire level; the main gap is a missing scheme check on
`navigate` (finding 1), which is a small, local fix.

Counts: 0 Critical, 1 Important, 12 Minor.
Top 3: 1) `navigate` accepts `file://` and other schemes (cdp.py:653-663, 620-643); 2) no seat re-arm after `browser_act` clicks/types (server.py:4983-5011); 3) read-only mode hides the observation actions (server.py:6386-6388).
Verdict: ACCEPT after fixing finding 1; the rest are hardening and test gaps, none of which break the shipped paths.
