"""The live-desktop activity indicator, which the bar reads.

$XDG_RUNTIME_DIR/hypranium/state.json:

    {"mode": "live|nested", "state": "idle|observing|controlling|waiting",
     "tool": "...", "pid": 1234, "since": "<ISO8601>"}

`pid` is the server's, so the bar can tell a live state from what an
unclean exit left behind (the module hides a dead one).

Only a live session writes it. A nested session (HYPRANIUM_SESSION=nested,
PRD section 6) is an agent-owned desktop the human is not looking at, so
claiming activity on their bar would be a lie; and a CLI verb is a short
process the beacon already covers (safety.py), so this file belongs to the
MCP server's tool dispatch alone (server._one_at_a_time).

The Waybar module (waybar/hypranium-status.sh) reads it: hidden when idle,
a dot and ULTRA while the agent observes, controls, or waits.
"""

from __future__ import annotations

import contextlib
import json
import os
import threading
from datetime import UTC, datetime
from pathlib import Path

from hypranium import session

STATES = ("idle", "observing", "controlling", "waiting")

# reentrant: the SIGTERM kill switch runs stop() from the thread that may
# already be inside update(), and a plain lock would hang the shutdown
_lock = threading.RLock()
_enabled = False  # only a serving MCP server writes: never a test or a verb
_last_state = ""  # the state last written, for keeping `since`
_since = ""


def enable() -> None:
    """The MCP server is starting: from here its dispatch writes the file,
    starting idle (a file an unclean exit left mid-action is stale)."""
    global _enabled
    _enabled = True
    update("idle")


def state_path() -> Path:
    # the bar runs in the host session, so the file must stay in the HOST
    # runtime dir even if a nested desktop has swapped this process's
    return session.host_runtime_dir() / "hypranium" / "state.json"


def update(state: str, tool: str = "") -> None:
    """Record what the agent is doing. A no-op outside a live serving
    session; `since` is when the current state began, kept across writes of
    the same state."""
    global _last_state, _since
    if state not in STATES:
        raise ValueError(f"unknown indicator state {state!r}: {'|'.join(STATES)}")
    if not _enabled or session.mode() == "nested":
        return
    with _lock:
        if state != _last_state:
            _last_state = state
            _since = datetime.now(UTC).isoformat(timespec="seconds")
        payload = {"mode": session.mode(), "state": state, "tool": tool,
                   "pid": os.getpid(), "since": _since}
        path = state_path()
        with contextlib.suppress(OSError):
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload))
            tmp.replace(path)


def stop() -> None:
    """Shutdown: leave the bar idle."""
    update("idle")
