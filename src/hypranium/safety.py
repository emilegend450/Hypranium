"""Activity beacon and kill-switch support.

The seat, cursor, keyboard focus, is shared between the agent and the
human at the desk. hypranium therefore keeps a runtime beacon at
$XDG_RUNTIME_DIR/hypranium/beacon.json (state.json is the activity
indicator's, indicator.py):

    {"pid": 1234, "started": 1789...,
     "last_action": "pointer:click", "last_ts": 1789...}

written at startup, updated on every acting tool call, removed on clean
shutdown. Anything can watch it, the shipped Waybar module (waybar/)
shows a red indicator while an agent has hands on the desktop, and its
click action (or a Hyprland keybind) runs `pkill -f hypranium`: the
process dies mid-action at worst, never holding a button down, because
the SIGTERM path runs registered cleanups (on_shutdown) that release
anything hypranium still holds: a drag's button, a `pointer down` waiting
for its `up`, or modifier keys held through a click.
"""

from __future__ import annotations

import atexit
import contextlib
import fcntl
import json
import os
import re
import signal
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

_state_path: Path | None = None
_started: float = 0.0
_cleanups: list[Callable[[], None]] = []
_write_lock = threading.Lock()  # concurrent tool calls share one tmp file


@contextlib.contextmanager
def _cross_process_lock() -> Iterator[None]:
    """Serialize the beacon's read-merge-write across processes: two servers
    (a nested one beside a live one) share the file, and the threading lock
    only orders calls inside one process - without this they can read the
    same owners, merge, and write one over the other, dropping a pid until
    the next touch.

    A sibling `.lock` file, flocked. It is never removed: unlinking it would
    let a third process lock a new inode while another still holds the old
    one.
    """
    if _state_path is None:
        yield
        return
    with open(_state_path.with_suffix(".lock"), "a+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)

# last_action is interpolated from tool arguments BEFORE they are
# validated, and beacon consumers (the Waybar module) re-embed it in
# output they build themselves: whitelist it down to a plain token so a
# crafted argument can never forge or break that output.
_ACTION_JUNK = re.compile(r"[^A-Za-z0-9:_.-]+")


def state_path() -> Path:
    from hypranium import session  # local: the beacon stays in the HOST runtime dir

    d = session.host_runtime_dir() / "hypranium"
    d.mkdir(parents=True, exist_ok=True)
    return d / "beacon.json"


def _beacon(path: Path) -> dict | None:
    """The beacon's record, or None when it is missing or unreadable."""
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _alive(pid: int) -> bool:
    """Whether a pid is running: signal 0, where PermissionError means
    another user's process, which is alive. Best effort, like the Waybar
    module's own check."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def _pids(data: dict) -> list[int]:
    """Every pid the beacon names, `pid` first, deduped: several servers can
    share one host runtime dir, and each must stay visible to the kill
    switch. The first stays in `pid` for readers that only know that field."""
    out: list[int] = []
    for raw in (data.get("pid"), *(data.get("pids") or [])):
        try:
            pid = int(raw)
        except (TypeError, ValueError):
            continue
        if pid not in out:
            out.append(pid)
    return out


def _write(payload: dict) -> None:
    if _state_path is None:
        return
    with _write_lock, _cross_process_lock():
        # another server (a nested one beside a live one) may own the beacon
        # too: keep every owner, its pid first, so one server's exit or touch
        # never makes another invisible to `hypranium stop`
        owners = [p for p in _pids(_beacon(_state_path) or {}) if _alive(p)]
        mine = int(payload.get("pid", 0))
        if mine:
            payload = {**payload, "pids": [mine, *(p for p in owners if p != mine)]}
        tmp = _state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload))
        tmp.replace(_state_path)


_armed = False


def arm() -> None:
    """Install the shutdown path (atexit + SIGTERM) without raising the
    beacon. A CLI verb running beside a live server must leave the server's
    beacon alone, but `pkill -f hypranium` matches the verb too, and a verb
    killed mid-drag must still release the button it holds: the cleanups
    are what make the kill switch safe, the beacon is only what makes the
    agent visible."""
    global _armed
    if _armed:
        return
    _armed = True
    atexit.register(shutdown)
    # SIGTERM (what the kill switch's `pkill` sends) has no default cleanup,
    # so remove the beacon then let the default disposition terminate us.
    # We deliberately do NOT touch SIGINT: the MCP/anyio runtime handles
    # Ctrl+C gracefully, and overriding it with sys.exit() deadlocks the
    # interpreter against the stdin-reader thread at shutdown ("could not
    # acquire lock for stdin"). A lingering beacon after SIGTERM is harmless
    #, the Waybar module liveness-checks the pid.
    with contextlib.suppress(ValueError):  # signal() only works on the main thread
        signal.signal(signal.SIGTERM, _on_sigterm)


def init() -> None:
    """Start the beacon; safe to call once at server startup."""
    global _state_path, _started
    _state_path = state_path()
    _started = time.time()
    _write({"pid": os.getpid(), "started": _started, "last_action": "", "last_ts": 0})
    arm()


def touch(action: str) -> None:
    """Record an acting tool call (no-op if init() was never called)."""
    if _state_path is None:
        return
    _write(
        {
            "pid": os.getpid(),
            "started": _started,
            "last_action": _ACTION_JUNK.sub("", action)[:64],
            "last_ts": time.time(),
        }
    )


def on_shutdown(fn: Callable[[], None]) -> None:
    """Register a best-effort cleanup to run before the process dies,
    whether by the SIGTERM kill switch or a normal shutdown; e.g. releasing
    a pointer button an in-flight drag is holding."""
    _cleanups.append(fn)


def shutdown() -> None:
    global _state_path
    while _cleanups:
        with contextlib.suppress(Exception):
            _cleanups.pop()()
    if _state_path is not None:
        # only our own pid leaves the beacon: another server sharing this
        # runtime dir keeps it (and stays stoppable) after we go. The
        # read-rewrite is under the cross-process lock, so it never races a
        # touch from the other server.
        with contextlib.suppress(OSError, ValueError, TypeError), _cross_process_lock():
            data = _beacon(_state_path)
            if data is not None:
                left = [p for p in _pids(data) if p != os.getpid() and _alive(p)]
                if int(data.get("pid") or 0) == os.getpid():
                    if left:
                        data.update(pid=left[0], pids=left)
                        _state_path.write_text(json.dumps(data))
                    else:
                        _state_path.unlink(missing_ok=True)
                elif os.getpid() in _pids(data):
                    data.update(pids=left)
                    _state_path.write_text(json.dumps(data))
        _state_path = None


def _on_sigterm(signum: int, _frame: object) -> None:
    shutdown()
    signal.signal(signum, signal.SIG_DFL)
    os.kill(os.getpid(), signum)
