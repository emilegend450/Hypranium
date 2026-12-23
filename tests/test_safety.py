import json
import os
from types import SimpleNamespace

import pytest

from hypranium import safety


def test_beacon_lifecycle(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    safety.init()
    path = tmp_path / "hypranium" / "beacon.json"
    state = json.loads(path.read_text())
    assert state["pid"] == os.getpid()
    assert state["started"] > 0

    safety.touch("pointer:click")
    state = json.loads(path.read_text())
    assert state["last_action"] == "pointer:click"
    assert state["last_ts"] >= state["started"]

    safety.shutdown()
    assert not path.exists()


def test_touch_without_init_is_noop(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    safety.shutdown()  # ensure clean module state
    safety.touch("anything")
    assert not (tmp_path / "hypranium" / "beacon.json").exists()


def test_touch_sanitizes_agent_controlled_action(tmp_path, monkeypatch):
    # tool arguments reach touch() before validation, and consumers like the
    # Waybar module re-embed last_action in JSON they build: a crafted
    # action string must never carry quotes or structure into the beacon
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    safety.init()
    safety.touch('x","class":"idle","text":"')
    state = json.loads((tmp_path / "hypranium" / "beacon.json").read_text())
    assert state["last_action"] == "xclass:idletext:"
    safety.touch("a" * 200)
    state = json.loads((tmp_path / "hypranium" / "beacon.json").read_text())
    assert len(state["last_action"]) == 64
    safety.touch("pointer:click")  # the legitimate vocabulary passes untouched
    state = json.loads((tmp_path / "hypranium" / "beacon.json").read_text())
    assert state["last_action"] == "pointer:click"
    safety.shutdown()


def test_server_main_registers_drag_release_cleanup(tmp_path, monkeypatch):
    # the glue that arms the kill-switch-mid-drag cleanup: main() must
    # register input.release_held, or shutdown() releases nothing
    from hypranium import server as srv

    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(srv.session, "ensure_session_env", lambda: None)
    monkeypatch.setattr(srv.mcp, "run", lambda: None)
    monkeypatch.setattr(srv.sys, "argv", ["hypranium"])

    class Pipe:
        def isatty(self):
            return False

    monkeypatch.setattr(srv.sys, "stdin", Pipe())
    srv.main()
    assert srv.hinput.release_held in safety._cleanups
    safety.shutdown()


def test_the_beacon_stays_in_the_host_runtime_dir(tmp_path, monkeypatch):
    # a nested desktop swaps XDG_RUNTIME_DIR in this process; the beacon is
    # what the human's `hypranium stop` and the Waybar module read, so it
    # must stay where they look
    from hypranium import session

    host, nested = tmp_path / "host", tmp_path / "nested"
    host.mkdir()
    nested.mkdir()
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(host))
    monkeypatch.setattr(
        session, "_nested", SimpleNamespace(_saved_env={"XDG_RUNTIME_DIR": str(host)}))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(nested))  # after the swap
    assert safety.state_path() == host / "hypranium" / "beacon.json"


def test_server_main_reports_a_nested_start_failure_in_one_line(tmp_path, monkeypatch, capsys):
    from hypranium import server as srv

    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))

    def broken():
        raise srv.session.NestedError("Hyprland not found: install it")

    monkeypatch.setattr(srv.session, "ensure_session_env", broken)
    monkeypatch.setattr(srv.sys, "argv", ["hypranium"])

    class Pipe:
        def isatty(self):
            return False

    monkeypatch.setattr(srv.sys, "stdin", Pipe())
    with pytest.raises(SystemExit) as exc:
        srv.main()
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert err == "hypranium: error: Hyprland not found: install it\n"
    assert "Traceback" not in err


def test_shutdown_runs_registered_cleanups(tmp_path, monkeypatch):
    # the SIGTERM kill switch runs shutdown(); a drag's held button must be
    # released by a registered cleanup before the process dies
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    calls = []
    safety.init()
    safety.on_shutdown(lambda: calls.append("released"))
    safety.on_shutdown(lambda: (_ for _ in ()).throw(RuntimeError("boom")))
    safety.shutdown()  # a failing cleanup must not block the others
    assert calls == ["released"]
    safety.shutdown()  # cleanups are drained: no double release
    assert calls == ["released"]


def test_two_owners_share_the_beacon(tmp_path, monkeypatch):
    # a nested server beside a live one: both stay in the beacon, and one
    # exit never makes the other invisible
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(safety, "_armed", True)
    monkeypatch.setattr(safety, "_alive", lambda pid: pid in (4242, os.getpid()))
    path = safety.state_path()
    path.write_text(json.dumps({"pid": 4242, "started": 1, "pids": [4242]}))
    safety.init()
    state = json.loads(path.read_text())
    assert state["pid"] == os.getpid()
    assert state["pids"] == [os.getpid(), 4242]
    safety.shutdown()
    state = json.loads(path.read_text())
    assert state["pid"] == 4242 and state["pids"] == [4242]


@pytest.mark.parametrize(("readonly", "dry"), [(True, False), (False, True), (False, False)])
def test_marking_is_installed_only_when_it_may_change_the_config(
    tmp_path, monkeypatch, readonly, dry
):
    # HYPRANIUM_MARK installs a runtime windowrule, a compositor config
    # write: a read-only session and a dry run must not make it
    from hypranium import server as srv

    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(srv.session, "ensure_session_env", lambda: None)
    monkeypatch.setattr(srv.mcp, "run", lambda: None)
    monkeypatch.setattr(srv.sys, "argv", ["hypranium"])
    monkeypatch.setattr(srv, "READONLY", readonly)
    monkeypatch.setattr(srv.journal, "dry_run", lambda: dry)
    calls = []
    monkeypatch.setattr(srv.trust, "init_marking", lambda: calls.append(True))

    class Pipe:
        def isatty(self):
            return False

    monkeypatch.setattr(srv.sys, "stdin", Pipe())
    srv.main()
    assert calls == ([] if readonly or dry else [True])
    safety.shutdown()


_CHILD_TOUCH = """
import sys
from pathlib import Path
from hypranium import safety

safety._state_path = Path(sys.argv[1])
safety._started = 1.0
Path(sys.argv[2]).write_text("ready")  # the parent knows we are up
safety.touch("child:click")  # then blocks on the cross-process lock
"""


def test_two_processes_merge_the_beacon_under_a_cross_process_lock(tmp_path, monkeypatch):
    # two servers write one beacon (a nested one beside a live one): with
    # only a per-process lock, both could read the same owners and one would
    # write over the other, dropping a pid until the next touch
    import subprocess
    import sys
    import time
    from pathlib import Path

    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(safety, "_armed", True)
    safety.init()
    path = safety.state_path()
    ready = tmp_path / "ready"
    src = Path(safety.__file__).resolve().parents[2] / "src"
    with safety._cross_process_lock():  # this process holds the beacon lock
        child = subprocess.Popen(
            [sys.executable, "-c", _CHILD_TOUCH, str(path), str(ready)],
            env={**os.environ, "PYTHONPATH": str(src)},
        )
        deadline = time.monotonic() + 30
        while not ready.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert ready.exists(), "the child never started"
        time.sleep(0.3)  # it has reached the lock by now, and is blocked on it
        assert json.loads(path.read_text())["pids"] == [os.getpid()]
    assert child.wait(timeout=30) == 0
    assert child.pid in json.loads(path.read_text())["pids"]
    safety.shutdown()
