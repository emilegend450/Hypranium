"""The nested agent desktop: the private environment, the compositor command,
teardown, stale cleanup, helpers and resize - with fake processes and
sockets, never a real compositor (unit tests never start one)."""

import os
import signal
import subprocess
from pathlib import Path

import pytest

from hypranium import session


class FakeProc:
    """What start() and stop() need from a Popen: a pid, a poll, and the
    kill calls (with os.getpgid patched away, stop() uses these)."""

    def __init__(self, pid: int) -> None:
        self.pid = pid
        self.returncode = None
        self.terminated = False
        self.killed = False

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = -15

    def kill(self):
        self.killed = True
        self.returncode = -9

    def wait(self, timeout=None):
        return self.returncode


@pytest.fixture(autouse=True)
def no_real_process_groups(monkeypatch):
    """The fake pids must never resolve to a real process group here: a
    killpg on this machine's group would kill the test run itself."""
    def gone(pid):
        raise ProcessLookupError(pid)

    monkeypatch.setattr(session.os, "getpgid", gone)


@pytest.fixture(autouse=True)
def clean_nested_state(monkeypatch):
    monkeypatch.setattr(session, "_nested", None)
    monkeypatch.setattr(session, "_hooks_registered", False)


@pytest.fixture(autouse=True)
def fake_outputs(monkeypatch):
    """hyprctl's monitor/output requests answered by a fake Wayland output,
    unless a test says otherwise: the nested compositor draws in a host
    window, so its one output is aquamarine's WAYLAND-1. Nothing here
    touches a real compositor."""
    from hypranium import hyprctl

    monitors: list[dict] = [{"name": "WAYLAND-1", "width": 1280, "height": 720}]

    def query(what):
        return list(monitors) if what == "monitors" else []

    def create(name, kind="headless"):
        monitors.append({"name": name, "width": 1280, "height": 720})

    def remove(name):
        monitors[:] = [m for m in monitors if m["name"] != name]

    monkeypatch.setattr(hyprctl, "query", query)
    monkeypatch.setattr(hyprctl, "output_create", create)
    monkeypatch.setattr(hyprctl, "output_remove", remove)


@pytest.fixture(autouse=True)
def fake_host_wayland(monkeypatch, tmp_path):
    """A host Wayland session for the nested window to be drawn in, unless a
    test says otherwise. Both nested modes need one (a compositor with no
    DRM device has no allocator without it), so without this fixture a test
    that starts a session would pass only on a machine that happens to run
    one. Tests of the refusal delete WAYLAND_DISPLAY themselves."""
    host = tmp_path / "host"
    host.mkdir(exist_ok=True)
    (host / "wayland-0").touch()
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(host))
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")


@pytest.fixture(autouse=True)
def fake_host_session(monkeypatch):
    """The host Hyprland around a hidden desktop: one aquamarine window (the
    nested compositor's), a host active window, and recorded host calls.
    Tests of the parking itself configure the state or override the fakes."""
    calls: list[tuple] = []
    state = {
        "clients": [{"class": "aquamarine", "title": "aquamarine - WAYLAND-1",
                     "address": "0xnestedwin", "pid": 40002}],
        "active": "0xhostwin",
        "active_after_move": "0xhostwin",  # Hyprland hands focus to the next window
    }

    def query(command):
        calls.append(("query", command))
        if command == "clients":
            return [dict(c) for c in state["clients"]]
        if command == "activewindow":
            return {"address": state["active"]}
        return []

    def dispatch(name, *args):
        calls.append(("dispatch", name, *args))
        if name == "movetoworkspacesilent":
            state["active"] = state["active_after_move"]

    monkeypatch.setattr(session.NestedSession, "_host_query", lambda self, c: query(c))
    monkeypatch.setattr(session.NestedSession, "_host_dispatch",
                        lambda self, n, *a: dispatch(n, *a))
    return calls, state


@pytest.fixture(autouse=True)
def no_installed_compositor(monkeypatch):
    """The dialect probe runs `Hyprland --version` when the host has the
    binary: pin it away so fake Popens see only the spawns they model."""
    monkeypatch.setattr(session.shutil, "which", lambda name: None)


@pytest.fixture
def spawned(tmp_path, monkeypatch):
    """Fake dbus-daemon and Hyprland processes: every Popen call is recorded
    with its env, and leaves the sockets start() waits for on disk."""
    calls = []

    def fake_popen(argv, **kwargs):
        calls.append((argv, kwargs))
        runtime = Path(kwargs["env"]["XDG_RUNTIME_DIR"])
        if argv[0] == "dbus-daemon":
            (runtime / "bus").touch()
            return FakeProc(40001)
        instance = runtime / "hypr" / f"nested_{len(calls)}_1"
        instance.mkdir(parents=True)
        (instance / ".socket.sock").touch()
        (runtime / "wayland-1").touch()
        return FakeProc(40002)

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    monkeypatch.setattr(session, "_runtime_root", lambda: tmp_path)
    return calls


def compositor_calls(spawned):
    return [(argv, kwargs) for argv, kwargs in spawned if not argv[0].startswith("dbus")]


def started(tmp_path, monkeypatch, mode="nested"):
    host = tmp_path / "host"
    host.mkdir(exist_ok=True)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(host))
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/host/bus")
    monkeypatch.setenv("AT_SPI_BUS_ADDRESS", "unix:path=/host/atspi")
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "GNOME")
    monkeypatch.delenv("HYPRLAND_INSTANCE_SIGNATURE", raising=False)
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    (host / "wayland-0").touch()
    desktop = session.NestedSession(mode)
    desktop.start()
    return desktop, host


# --- the config and the command line -------------------------------------------


def test_config_is_explicit_and_starts_nothing(monkeypatch):
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    conf = session.NestedSession("nested", 800, 600).config_text()
    assert "monitor = WAYLAND-1, 800x600@60, 0x0, 1" in conf  # the Wayland output
    assert "HEADLESS" not in conf  # the desktop is a parked host window now
    assert "WL-1" not in conf  # wlroots' name, not aquamarine's
    assert "preferred" not in conf
    assert not [ln for ln in conf.splitlines() if ln.strip().startswith("exec")]


def test_the_lua_config_is_the_same_rules():
    # Hyprland 0.57+ parses every config as Lua: the same rules, in hl.* form
    lua = session.NestedSession("nested", 800, 600).lua_config_text()
    assert 'hl.monitor({ output = "WAYLAND-1", mode = "800x600@60", position = "0x0"' in lua
    assert "HEADLESS" not in lua
    assert 'input = { kb_layout = "us" }' in lua
    assert "hl.dsp.exec" not in lua
    assert "preferred" not in lua


def test_the_dialect_follows_the_installed_version():
    assert session.config_dialect((0, 57)) == "lua"
    assert session.config_dialect((1, 0)) == "lua"
    assert session.config_dialect((0, 53)) == "hyprlang"
    assert session.config_dialect(None) == "hyprlang"  # unknown: every pre-Lua release


def test_compositor_version_reads_the_version_line(monkeypatch):
    class Done:
        stdout = ("Hyprland 0.57.2 built from branch main at commit abc123 (fix: x).\n"
                  "Tag: v0.57.2, commits: 42\n")
        stderr = ""

    monkeypatch.setattr(session.subprocess, "run", lambda *a, **k: Done())
    assert session.compositor_version("Hyprland") == (0, 57)
    Done.stdout = "something else entirely"
    assert session.compositor_version("Hyprland") is None


def test_the_command_runs_our_own_config(monkeypatch):
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    desktop = session.NestedSession("nested")
    desktop.runtime_dir = Path("/run/hypranium-test")
    assert desktop.command() == [
        "Hyprland", "--config", "/run/hypranium-test/config/hypr/hyprland.conf",
    ]


# --- start ---------------------------------------------------------------------


def test_the_runtime_dir_leaves_room_for_hyprlands_longest_socket(monkeypatch):
    # sun_path is 108 bytes (107 of content): a runtime dir too long makes
    # Hyprland bind a truncated name ('.socket.s') and discovery waits for
    # '.socket.sock' forever. The longest signature is hash_time_pid.
    longest = "f" * 40 + "_" + "9" * 10 + "_" + "9" * 10
    monkeypatch.setattr(session.tempfile, "gettempdir", lambda: "/tmp")
    root = session._runtime_root()
    socket_path = f"{root}/{session.NESTED_PREFIX}{'x' * 8}/hypr/{longest}/.socket2.sock"
    assert len(socket_path) <= 107
    # a TMPDIR that would not fit is not used at all
    monkeypatch.setattr(session.tempfile, "gettempdir", lambda: "/tmp/" + "deep/" * 20)
    assert session._runtime_root() == Path("/tmp")


def test_a_truncated_ipc_socket_is_reported_honestly(tmp_path, monkeypatch):
    # Hyprland silently binds '.socket.s' when the path is too long: the
    # failure must name that, not just time out
    monkeypatch.setattr(session, "_runtime_root", lambda: tmp_path)

    def fake_popen(argv, **kwargs):
        runtime = Path(kwargs["env"]["XDG_RUNTIME_DIR"])
        if argv[0] == "dbus-daemon":
            (runtime / "bus").touch()
            return FakeProc(40001)
        instance = runtime / "hypr" / "nested_2_1"
        instance.mkdir(parents=True)
        (instance / ".socket.s").touch()  # the truncated name
        (runtime / "wayland-1").touch()
        return FakeProc(40002)

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    desktop = session.NestedSession("nested")
    with pytest.raises(session.NestedError, match="truncated"):
        desktop.start()
    assert desktop.runtime_dir is None
    assert list(tmp_path.glob(f"{session.NESTED_PREFIX}*")) == []


def test_start_builds_a_private_session(tmp_path, monkeypatch, spawned):
    host_config = tmp_path / "host-config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(host_config))
    monkeypatch.setenv("DISPLAY", ":1")
    desktop, host = started(tmp_path, monkeypatch)
    try:
        runtime = desktop.runtime_dir
        assert runtime is not None and runtime.parent == tmp_path
        assert runtime.stat().st_mode & 0o777 == 0o700
        assert (runtime / ".pid").read_text() == str(os.getpid())
        # this process targets the nested instance, never the host's
        assert os.environ["XDG_RUNTIME_DIR"] == str(runtime)
        assert os.environ["HYPRLAND_INSTANCE_SIGNATURE"] == "nested_2_1"
        assert os.environ["WAYLAND_DISPLAY"] == "wayland-1"
        assert os.environ["DBUS_SESSION_BUS_ADDRESS"] == f"unix:path={runtime / 'bus'}"
        assert "AT_SPI_BUS_ADDRESS" not in os.environ
        assert "DISPLAY" not in os.environ  # Wayland only, no X11 fallback
        assert os.environ["XDG_CURRENT_DESKTOP"] == "Hyprland"  # the nested one, not GNOME
        assert os.environ["XDG_SESSION_TYPE"] == "wayland"
        # the private session bus sees the private runtime dir but keeps the
        # owner's config home, and never the host's display
        dbus_argv, dbus_kwargs = spawned[0]
        assert dbus_argv[0] == "dbus-daemon"
        assert dbus_kwargs["env"]["XDG_RUNTIME_DIR"] == str(runtime)
        assert dbus_kwargs["env"]["XDG_CONFIG_HOME"] == str(host_config)
        assert "WAYLAND_DISPLAY" not in dbus_kwargs["env"]
        assert "DISPLAY" not in dbus_kwargs["env"]
        # hidden draws in a host window (a compositor needs an allocator, and
        # the headless backend has none), with the private bus; its config
        # is the --config argument, so nested apps keep the owner's config home
        argv, kwargs = compositor_calls(spawned)[0]
        assert argv == ["Hyprland", "--config", str(runtime / "config" / "hypr" / "hyprland.conf")]
        assert kwargs["env"]["XDG_RUNTIME_DIR"] == str(runtime)
        assert kwargs["env"]["XDG_CONFIG_HOME"] == str(host_config)
        assert kwargs["env"]["XDG_CACHE_HOME"] == str(runtime / "cache")  # not the owner's
        assert kwargs["env"]["DBUS_SESSION_BUS_ADDRESS"] == f"unix:path={runtime / 'bus'}"
        assert kwargs["env"]["WAYLAND_DISPLAY"] == "host-wayland-0"
        assert "DISPLAY" not in kwargs["env"]
        assert "AT_SPI_BUS_ADDRESS" not in kwargs["env"]
        assert "HYPRLAND_INSTANCE_SIGNATURE" not in kwargs["env"]
        assert kwargs["env"]["XDG_CURRENT_DESKTOP"] == "Hyprland"
        assert kwargs["env"]["XDG_SESSION_TYPE"] == "wayland"
        assert (runtime / "host-wayland-0").is_symlink()  # the host socket, drawn in
        assert kwargs["env"]["HOME"] == os.environ.get("HOME")  # shared: real documents
    finally:
        desktop.stop()
    assert not runtime.exists()
    assert os.environ["XDG_RUNTIME_DIR"] == str(host)
    assert os.environ["AT_SPI_BUS_ADDRESS"] == "unix:path=/host/atspi"
    assert os.environ["DISPLAY"] == ":1"
    assert os.environ["XDG_CURRENT_DESKTOP"] == "GNOME"  # the host's, back


def test_nested_window_links_the_host_socket(tmp_path, monkeypatch, spawned):
    desktop, host = started(tmp_path, monkeypatch, mode="nested-window")
    try:
        link = desktop.runtime_dir / "host-wayland-0"
        assert link.is_symlink()
        assert link.resolve() == (host / "wayland-0").resolve()
        _argv, kwargs = compositor_calls(spawned)[0]
        assert kwargs["env"]["WAYLAND_DISPLAY"] == "host-wayland-0"
        # the process itself targets the nested compositor, not the host
        assert os.environ["WAYLAND_DISPLAY"] == "wayland-1"
    finally:
        desktop.stop()


@pytest.mark.parametrize("mode", ["nested", "nested-window"])
def test_a_nested_mode_without_a_host_session_refuses(tmp_path, monkeypatch, spawned, mode):
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    desktop = session.NestedSession(mode)
    with pytest.raises(session.NestedError, match=mode):
        desktop.start()
    assert desktop.runtime_dir is None
    assert list(tmp_path.glob(f"{session.NESTED_PREFIX}*")) == []


# --- parking the hidden window --------------------------------------------------


def parking_desktop():
    """A NestedSession in the state _park_host_window sees: a running
    compositor with an output."""
    desktop = session.NestedSession("nested")
    desktop.wayland_display = "wayland-1"
    desktop.compositor_proc = FakeProc(40002)
    return desktop


def nested_window(address="0xnested", pid=40002, title="aquamarine - WAYLAND-1",
                  klass="aquamarine"):
    return {"class": klass, "title": title, "address": address, "pid": pid}


def test_hidden_start_parks_its_window_and_gives_focus_back(tmp_path, monkeypatch, spawned,
                                                            fake_host_session):
    calls, state = fake_host_session
    state["active_after_move"] = "0xnext"
    desktop, _host = started(tmp_path, monkeypatch)
    try:
        assert ("dispatch", "movetoworkspacesilent",
                f"special:hypranium-nested,address:{state['clients'][0]['address']}") in calls
        assert ("dispatch", "focuswindow", "address:0xhostwin") in calls
    finally:
        desktop.stop()


def test_nested_window_is_not_parked(tmp_path, monkeypatch, spawned, fake_host_session):
    calls, _state = fake_host_session
    desktop, _host = started(tmp_path, monkeypatch, mode="nested-window")
    try:
        assert [c for c in calls if c[0] == "dispatch"] == []
    finally:
        desktop.stop()


def test_parking_moves_the_host_window_to_the_special_workspace(monkeypatch):
    desktop = parking_desktop()
    calls = []
    monkeypatch.setattr(desktop, "_host_query", lambda command: (
        [nested_window()] if command == "clients" else {"address": "0xprev"}))
    monkeypatch.setattr(desktop, "_host_dispatch",
                        lambda name, *args: calls.append((name, *args)))
    desktop._park_host_window("0xprev")
    assert calls == [
        # the invisible window must keep being presented, or the nested
        # compositor stalls once its buffers are exhausted
        ("setprop", "address:0xnested", "render_unfocused", "1"),
        ("movetoworkspacesilent", "special:hypranium-nested,address:0xnested"),
    ]


@pytest.mark.parametrize("active, want", [
    ("0xprev", []),  # Hyprland already gave the focus back: nothing to do
    ("0xother", [("focuswindow", "address:0xprev")]),
])
def test_parking_restores_the_previous_focus_only_when_changed(monkeypatch, active, want):
    desktop = parking_desktop()
    calls = []
    monkeypatch.setattr(desktop, "_host_query", lambda command: (
        [nested_window()] if command == "clients" else {"address": active}))
    monkeypatch.setattr(desktop, "_host_dispatch",
                        lambda name, *args: calls.append((name, *args)))
    desktop._park_host_window("0xprev")
    assert calls[2:] == want


def test_parking_waits_for_the_host_window_to_appear(monkeypatch):
    desktop = parking_desktop()
    answers = [[], [], [nested_window()]]
    polls, dispatched = [], []

    def query(command):
        if command != "clients":
            return {"address": ""}
        polls.append(command)
        return answers.pop(0) if answers else [nested_window()]

    monkeypatch.setattr(desktop, "_host_query", query)
    monkeypatch.setattr(desktop, "_host_dispatch",
                        lambda name, *args: dispatched.append(name))
    desktop._park_host_window("")
    assert len(polls) == 3  # two misses, then the window
    assert dispatched == ["setprop", "movetoworkspacesilent"]


def test_parking_gives_up_honestly_when_the_window_never_appears(monkeypatch):
    monkeypatch.setattr(session, "_PARK_TIMEOUT", 0.05)
    monkeypatch.setattr(session, "_PARK_POLL", 0.005)
    desktop = parking_desktop()
    dispatched = []
    monkeypatch.setattr(desktop, "_host_query", lambda command: [] if command == "clients" else {})
    monkeypatch.setattr(desktop, "_host_dispatch",
                        lambda name, *args: dispatched.append(name))
    with pytest.raises(session.NestedError, match="did not appear"):
        desktop._park_host_window("")
    assert dispatched == []


def test_parking_picks_our_window_not_another_nested_session(monkeypatch):
    desktop = parking_desktop()
    calls = []
    clients = [
        nested_window(address="0xother_session", pid=1234),  # another session's
        nested_window(address="0xkitty", pid=40002, title="WAYLAND-1 in a title",
                      klass="kitty"),
        nested_window(address="0xours"),
    ]
    monkeypatch.setattr(desktop, "_host_query", lambda command: (
        list(clients) if command == "clients" else {"address": ""}))
    monkeypatch.setattr(desktop, "_host_dispatch",
                        lambda name, *args: calls.append((name, *args)))
    desktop._park_host_window("")
    assert calls == [
        ("setprop", "address:0xours", "render_unfocused", "1"),
        ("movetoworkspacesilent", "special:hypranium-nested,address:0xours"),
    ]


def test_host_env_puts_the_host_variables_back_and_restores_the_nested_ones(
    monkeypatch, tmp_path
):
    desktop = session.NestedSession("nested")
    desktop._saved_env = {
        "XDG_RUNTIME_DIR": str(tmp_path / "host-run"),
        "HYPRLAND_INSTANCE_SIGNATURE": "host_sig",
        "WAYLAND_DISPLAY": "wayland-0",
    }
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "nested-run"))
    monkeypatch.setenv("HYPRLAND_INSTANCE_SIGNATURE", "nested_sig")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-1")
    with desktop._host_env():
        # the host's own session, never the nested instance signature
        assert os.environ["HYPRLAND_INSTANCE_SIGNATURE"] == "host_sig"
        assert os.environ["XDG_RUNTIME_DIR"] == str(tmp_path / "host-run")
        assert os.environ["WAYLAND_DISPLAY"] == "wayland-0"
    assert os.environ["HYPRLAND_INSTANCE_SIGNATURE"] == "nested_sig"
    assert os.environ["XDG_RUNTIME_DIR"] == str(tmp_path / "nested-run")
    assert os.environ["WAYLAND_DISPLAY"] == "wayland-1"


def test_a_start_whose_window_is_never_parked_is_torn_down(tmp_path, monkeypatch, spawned):
    host = tmp_path / "host"  # the fake host session's runtime dir
    monkeypatch.setattr(session, "_PARK_TIMEOUT", 0.05)
    monkeypatch.setattr(session, "_PARK_POLL", 0.005)
    monkeypatch.setattr(session.NestedSession, "_host_query",
                        lambda self, command: [] if command == "clients" else {})
    with pytest.raises(session.NestedError, match="did not appear"):
        session.NestedSession("nested").start()
    assert list(tmp_path.glob(f"{session.NESTED_PREFIX}*")) == []
    assert os.environ["XDG_RUNTIME_DIR"] == str(host)  # host env back


def test_no_compositor_installed_is_an_honest_error(tmp_path, monkeypatch):
    monkeypatch.setattr(session, "_runtime_root", lambda: tmp_path)

    def fake_popen(argv, **kwargs):
        if argv[0] == "dbus-daemon":
            Path(kwargs["env"]["XDG_RUNTIME_DIR"], "bus").touch()
            return FakeProc(40001)
        raise FileNotFoundError(argv[0])

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    desktop = session.NestedSession("nested")
    with pytest.raises(session.NestedError, match="Hyprland"):
        desktop.start()
    assert desktop.runtime_dir is None


def test_a_lowercase_compositor_binary_is_tried(tmp_path, monkeypatch):
    monkeypatch.setattr(session, "_runtime_root", lambda: tmp_path)
    tried = []

    def fake_popen(argv, **kwargs):
        tried.append(argv[0])
        runtime = Path(kwargs["env"]["XDG_RUNTIME_DIR"])
        if argv[0] == "dbus-daemon":
            (runtime / "bus").touch()
            return FakeProc(40001)
        if argv[0] == "Hyprland":
            raise FileNotFoundError(argv[0])
        instance = runtime / "hypr" / "nested_1_1"
        instance.mkdir(parents=True)
        (instance / ".socket.sock").touch()
        (runtime / "wayland-1").touch()
        return FakeProc(40002)

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    desktop = session.NestedSession("nested")
    try:
        desktop.start()
        assert tried[-2:] == ["Hyprland", "hyprland"]
    finally:
        desktop.stop()


def test_a_compositor_that_never_comes_up_is_cleaned_up(tmp_path, monkeypatch):
    monkeypatch.setattr(session, "_runtime_root", lambda: tmp_path)
    monkeypatch.setattr(session, "_START_TIMEOUT", 0.0)

    def fake_popen(argv, **kwargs):
        if argv[0] == "dbus-daemon":
            Path(kwargs["env"]["XDG_RUNTIME_DIR"], "bus").touch()
            return FakeProc(40001)
        return FakeProc(40002)  # alive, but it never makes its sockets

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    desktop = session.NestedSession("nested")
    with pytest.raises(session.NestedError, match="did not come up"):
        desktop.start()
    assert desktop.runtime_dir is None
    assert list(tmp_path.glob(f"{session.NESTED_PREFIX}*")) == []


def test_a_compositor_that_exits_is_reported_with_its_code(tmp_path, monkeypatch):
    monkeypatch.setattr(session, "_runtime_root", lambda: tmp_path)

    def fake_popen(argv, **kwargs):
        if argv[0] == "dbus-daemon":
            Path(kwargs["env"]["XDG_RUNTIME_DIR"], "bus").touch()
            return FakeProc(40001)
        proc = FakeProc(40002)
        proc.returncode = 1
        return proc

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    desktop = session.NestedSession("nested")
    with pytest.raises(session.NestedError, match="exited during startup"):
        desktop.start()
    assert desktop.runtime_dir is None


def test_no_dbus_daemon_is_an_honest_error(tmp_path, monkeypatch):
    monkeypatch.setattr(session, "_runtime_root", lambda: tmp_path)

    def fake_popen(argv, **kwargs):
        raise FileNotFoundError(argv[0])

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    desktop = session.NestedSession("nested")
    with pytest.raises(session.NestedError, match="dbus"):
        desktop.start()
    assert desktop.runtime_dir is None


# --- teardown ------------------------------------------------------------------


def test_stop_terminates_the_group_and_removes_the_dir(tmp_path, monkeypatch, spawned):
    desktop, _host = started(tmp_path, monkeypatch)
    compositor, dbus = desktop.compositor_proc, desktop.dbus_proc
    runtime = desktop.runtime_dir
    desktop.stop()
    assert compositor.terminated and dbus.terminated
    assert compositor.killed is False  # a clean exit needs no SIGKILL
    assert not runtime.exists()
    assert desktop.compositor_proc is None and desktop.dbus_proc is None


def test_stop_terminates_helpers_bound_to_the_dir(tmp_path, monkeypatch, spawned):
    desktop, _host = started(tmp_path, monkeypatch)
    monkeypatch.setattr(session, "_bound_pids", lambda runtime, **kwargs: [4242])
    killed = []

    def fake_kill(pid, sig):
        killed.append((pid, sig))
        if sig == 0:  # gone right after the SIGTERM
            raise ProcessLookupError

    monkeypatch.setattr(session.os, "kill", fake_kill)
    desktop.stop()
    assert (4242, signal.SIGTERM) in killed
    assert (4242, signal.SIGKILL) not in killed


def test_a_helper_that_lingers_is_killed(tmp_path, monkeypatch, spawned):
    desktop, _host = started(tmp_path, monkeypatch)
    monkeypatch.setattr(session, "_bound_pids", lambda runtime, **kwargs: [4242])
    monkeypatch.setattr(session, "_STOP_TIMEOUT", 0.0)
    killed = []
    monkeypatch.setattr(session.os, "kill", lambda pid, sig: killed.append((pid, sig)))
    desktop.stop()
    assert (4242, signal.SIGTERM) in killed
    assert (4242, signal.SIGKILL) in killed


def test_a_document_portal_mount_is_unmounted_before_removal(tmp_path, monkeypatch):
    # deleting through the FUSE mount could touch the owner's real documents
    runtime = tmp_path / "runtime"
    (runtime / "doc").mkdir(parents=True)
    ran = []

    class Done:
        returncode = 0

    monkeypatch.setattr(session.os.path, "ismount", lambda path: True)
    monkeypatch.setattr(session.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(session.subprocess, "run",
                        lambda argv, **kwargs: (ran.append(argv), Done())[1])
    assert session._unmount_doc_portal(runtime) is True
    assert ran and ran[0][:3] == ["fusermount3", "-u", "-z"] and ran[0][3] == str(runtime / "doc")


def test_a_successful_unmount_lets_the_dir_be_removed(tmp_path, monkeypatch):
    # fusermount -u leaves the mountpoint directory behind, and a second
    # attempt on it fails: only keeping the first success avoids leaking
    # the dir with a false warning
    runtime = tmp_path / "runtime"
    (runtime / "doc").mkdir(parents=True)
    mounted = {"doc": True}
    attempts = []

    class Done:
        def __init__(self, returncode):
            self.returncode = returncode

    def fake_run(argv, **kwargs):
        attempts.append(argv)
        if not mounted["doc"]:
            return Done(1)  # nothing is mounted any more: fusermount fails
        mounted["doc"] = False  # the unmount worked; the directory survives
        return Done(0)

    monkeypatch.setattr(session.os.path, "ismount", lambda path: mounted["doc"])
    monkeypatch.setattr(session.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(session.subprocess, "run", fake_run)
    monkeypatch.setattr(session, "_terminate_bound", lambda runtime: None)
    assert session._cleanup_runtime(runtime) is True
    assert len(attempts) == 1  # the second check saw the mount gone
    assert not runtime.exists()


def test_a_mount_that_will_not_unmount_is_not_deleted_through(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    (runtime / "doc").mkdir(parents=True)
    monkeypatch.setattr(session, "_unmount_doc_portal", lambda runtime: False)
    monkeypatch.setattr(session, "_terminate_bound", lambda runtime: None)
    removed = []
    monkeypatch.setattr(session.shutil, "rmtree", lambda path, **kw: removed.append(path))
    assert session._cleanup_runtime(runtime) is False
    assert removed == [] and runtime.exists()


def test_bound_pids_read_environ_and_cmdline(tmp_path):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    proc_root = tmp_path / "proc"

    def fake_pid(pid, environ=b"", cmdline=b""):
        d = proc_root / str(pid)
        d.mkdir(parents=True)
        (d / "environ").write_bytes(environ)
        (d / "cmdline").write_bytes(cmdline)

    fake_pid(101, environ=f"XDG_RUNTIME_DIR={runtime}\0FOO=1".encode())
    fake_pid(102, cmdline=f"dbus-daemon --address=unix:path={runtime}/bus".encode())
    fake_pid(103, environ=b"UNRELATED=1")
    fake_pid(os.getpid(), environ=f"XDG_RUNTIME_DIR={runtime}".encode())
    (proc_root / "self").mkdir()  # not a pid
    assert sorted(session._bound_pids(runtime, proc_root)) == [101, 102]


# --- process groups ------------------------------------------------------------


def test_terminate_group_signals_the_whole_group_first(monkeypatch):
    proc = FakeProc(41000)
    signals = []
    monkeypatch.setattr(session.os, "getpgid",
                        lambda pid: 41000 if pid == proc.pid else 999)
    monkeypatch.setattr(session.os, "killpg",
                        lambda pgid, sig: signals.append((pgid, sig)))
    session._terminate_group(proc)
    assert signals == [(41000, signal.SIGTERM)]
    assert proc.terminated is False  # the group got it, not just the leader


def test_terminate_group_kills_a_group_that_lingers(monkeypatch):
    proc = FakeProc(41000)
    signals = []
    monkeypatch.setattr(session.os, "getpgid",
                        lambda pid: 41000 if pid == proc.pid else 999)
    monkeypatch.setattr(session.os, "killpg",
                        lambda pgid, sig: signals.append((pgid, sig)))

    def wait(timeout=None):
        if (41000, signal.SIGKILL) not in signals:
            raise subprocess.TimeoutExpired("nested", timeout)
        return -9

    proc.wait = wait
    session._terminate_group(proc)
    assert signals == [(41000, signal.SIGTERM), (41000, signal.SIGKILL)]


def test_terminate_group_never_signals_its_own_group(monkeypatch):
    proc = FakeProc(41000)
    monkeypatch.setattr(session.os, "getpgid", lambda pid: 1234)  # pid 0's too

    def never(*args):
        raise AssertionError("killpg on a process group from a unit test")

    monkeypatch.setattr(session.os, "killpg", never)
    session._terminate_group(proc)
    assert proc.terminated is True


# --- stale dirs ----------------------------------------------------------------


def test_cleanup_stale_removes_only_dead_owners(tmp_path, monkeypatch):
    def make(name, pid):
        d = tmp_path / f"{session.NESTED_PREFIX}{name}"
        d.mkdir()
        if pid is not None:
            (d / ".pid").write_text(str(pid))
        (d / "wayland-1").touch()
        return d

    dead = make("dead", 999999)
    live = make("live", os.getpid())
    unmarked = make("unmarked", None)
    junk = make("junk", "not-a-pid")

    def fake_kill(pid, sig):
        if pid == 999999:
            raise ProcessLookupError

    monkeypatch.setattr(session.os, "kill", fake_kill)
    monkeypatch.setattr(session, "_bound_pids", lambda runtime, **kwargs: [])
    assert session.cleanup_stale(tmp_path) == [dead]
    assert not dead.exists()
    assert live.exists() and unmarked.exists() and junk.exists()


def test_cleanup_stale_leaves_a_live_owner_alone(tmp_path, monkeypatch):
    d = tmp_path / f"{session.NESTED_PREFIX}live"
    d.mkdir()
    (d / ".pid").write_text(str(os.getpid()))
    assert session.cleanup_stale(tmp_path) == []
    assert d.exists()


# --- process-wide session ------------------------------------------------------


def test_ensure_session_env_in_nested_mode_never_adopts_the_host(tmp_path, monkeypatch):
    host = tmp_path / "hypr" / "host_sig"
    host.mkdir(parents=True)
    (host / ".socket.sock").touch()
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.delenv("HYPRANIUM_SESSION", raising=False)  # the default: nested
    monkeypatch.delenv("HYPRLAND_INSTANCE_SIGNATURE", raising=False)
    called = []
    monkeypatch.setattr(session, "ensure_nested", lambda: called.append(True))
    session.ensure_session_env()
    assert called == [True]
    assert "HYPRLAND_INSTANCE_SIGNATURE" not in os.environ


def test_host_runtime_dir_falls_back_when_the_host_had_none(tmp_path, monkeypatch):
    desktop = session.NestedSession("nested")
    desktop._saved_env = {"XDG_RUNTIME_DIR": None}  # the host had none

    monkeypatch.setattr(session, "_nested", desktop)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "nested"))  # after the swap
    assert session.host_runtime_dir() == Path(f"/run/user/{os.getuid()}")


def test_ensure_nested_starts_one_desktop(monkeypatch):
    starts = []

    class FakeNested:
        def __init__(self, mode="nested", width=None, height=None):
            self.mode = mode
            self.running = True

        def start(self):
            starts.append(self.mode)

    registered = []
    monkeypatch.setattr(session, "NestedSession", FakeNested)
    monkeypatch.setattr(session.atexit, "register", registered.append)
    monkeypatch.setattr("hypranium.safety.on_shutdown", lambda fn: None)
    monkeypatch.setenv("HYPRANIUM_SESSION", "nested-window")
    first = session.ensure_nested()
    assert session.ensure_nested() is first  # one desktop per process
    assert starts == ["nested-window"]
    assert registered == [session.stop_nested]


def test_require_nested_refuses_outside_a_nested_session(monkeypatch):
    with pytest.raises(session.NestedError, match="no nested desktop"):
        session.require_nested()
    monkeypatch.setenv("HYPRANIUM_SESSION", "live")
    with pytest.raises(session.NestedError, match="live"):
        session.require_nested()


def test_status_names_the_target(tmp_path, monkeypatch, spawned):
    desktop, _host = started(tmp_path, monkeypatch)
    monkeypatch.setenv("HYPRANIUM_SESSION", "nested")
    monkeypatch.setattr(session, "_nested", desktop)
    try:
        monkeypatch.setattr(session, "_nested_clients", lambda: [])
        status = session.status()
        assert status["mode"] == "nested"
        assert status["compositor"]["nested"] is True
        assert status["compositor"]["running"] is True
        assert status["compositor"]["resolution"] == "1280x720"
        assert status["target"]["instance"] == os.environ["HYPRLAND_INSTANCE_SIGNATURE"]
        assert status["target"]["runtime_dir"] == str(desktop.runtime_dir)
        assert status["managed_apps"] == []
    finally:
        desktop.stop()


def test_status_in_a_live_session_lists_managed_apps(monkeypatch):
    monkeypatch.setenv("HYPRANIUM_SESSION", "live")
    monkeypatch.setattr(session, "_nested_clients", lambda: [
        {"address": "0x1", "class": "kitty", "pid": 7, "workspace": {"id": 3, "name": "3"}},
        {"address": "0x2", "class": "firefox", "pid": 8, "workspace": {"id": 1, "name": "1"}},
    ])
    from hypranium import trust
    monkeypatch.setattr(trust, "owned", lambda: {"0x1"})
    status = session.status()
    assert status["mode"] == "live"
    assert status["compositor"] == {"kind": "hyprland", "nested": False, "running": True}
    assert status["managed_apps"] == [{"class": "kitty", "pid": 7, "workspace": 3}]


def test_status_in_a_live_session_reports_an_unreachable_compositor(monkeypatch):
    from hypranium import hyprctl

    monkeypatch.setenv("HYPRANIUM_SESSION", "live")

    def unreachable():
        raise hyprctl.HyprctlError("no compositor in unit tests")

    monkeypatch.setattr(session, "_nested_clients", unreachable)
    status = session.status()
    assert status["compositor"]["running"] is False
    assert "no compositor" in status["compositor"]["error"]
    assert status["managed_apps"] == []


def test_status_without_a_nested_desktop_does_not_read_the_host(monkeypatch):
    monkeypatch.setenv("HYPRANIUM_SESSION", "nested")
    monkeypatch.setattr(session, "_nested_clients", _boom)
    status = session.status()
    assert status["compositor"]["running"] is False
    assert status["target"] is None  # the host's variables are not a target here
    assert status["managed_apps"] == []


def _boom():
    raise AssertionError("the host desktop was read in nested mode")


# --- resize --------------------------------------------------------------------


def test_resize_in_nested_window_refuses_without_tearing_down(tmp_path, monkeypatch,
                                                              spawned):
    # the output follows the host toplevel window there: a monitor rule can
    # never resize it, and a refusal must not destroy the session
    desktop, _host = started(tmp_path, monkeypatch, mode="nested-window")
    try:
        monkeypatch.setattr(session, "_nested_clients", lambda: [])
        with pytest.raises(session.NestedError, match="follows that window"):
            desktop.resize(800, 600)
        assert desktop.running and not desktop.broken
        assert (desktop.width, desktop.height) == (1280, 720)
        assert len(compositor_calls(spawned)) == 1  # no restart
        assert desktop.runtime_dir is not None and desktop.runtime_dir.exists()
    finally:
        desktop.stop()


def test_resize_refuses_while_windows_are_open(tmp_path, monkeypatch, spawned):
    desktop, _host = started(tmp_path, monkeypatch)
    try:
        monkeypatch.setattr(session, "_nested_clients", lambda: [{"address": "0x1"}])
        with pytest.raises(session.NestedError, match="window"):
            desktop.resize(800, 600)
        assert (desktop.width, desktop.height) == (1280, 720)
        assert len(compositor_calls(spawned)) == 1  # not restarted
    finally:
        desktop.stop()


def test_resize_restarts_the_output_and_verifies_it(tmp_path, monkeypatch, spawned):
    desktop, _host = started(tmp_path, monkeypatch)
    try:
        old_instance = desktop.instance
        monkeypatch.setattr(session, "_nested_clients", lambda: [])
        from hypranium import hyprctl
        monkeypatch.setattr(hyprctl, "query",
                            lambda what: [{"name": "WAYLAND-1", "width": 800,
                                          "height": 600}])
        assert "now 800x600" in desktop.resize(800, 600)
        assert (desktop.width, desktop.height) == (800, 600)
        assert "monitor = WAYLAND-1, 800x600@60" in desktop.config_text()
        assert len(compositor_calls(spawned)) == 2
        assert desktop.instance != old_instance
        assert os.environ["HYPRLAND_INSTANCE_SIGNATURE"] == desktop.instance
        assert os.environ["WAYLAND_DISPLAY"] == desktop.wayland_display
    finally:
        desktop.stop()


def test_resize_reports_an_output_that_kept_the_old_size(tmp_path, monkeypatch, spawned):
    desktop, _host = started(tmp_path, monkeypatch)
    monkeypatch.setattr(session, "_nested_clients", lambda: [])
    from hypranium import hyprctl
    monkeypatch.setattr(hyprctl, "query",
                        lambda what: [{"name": "WAYLAND-1", "width": 1280,
                                      "height": 720}])
    with pytest.raises(session.NestedError, match="1280x720"):
        desktop.resize(800, 600)
    assert desktop.runtime_dir is None  # dropped rather than left half-alive


def test_resize_in_dry_run_changes_nothing(tmp_path, monkeypatch, spawned):
    desktop, _host = started(tmp_path, monkeypatch)
    try:
        monkeypatch.setattr(session, "_nested_clients", lambda: [])
        plan = desktop.resize(800, 600, dry=True)
        assert plan.startswith("DRY RUN")
        assert (desktop.width, desktop.height) == (1280, 720)
        assert len(compositor_calls(spawned)) == 1
    finally:
        desktop.stop()


# --- the tools over it ---------------------------------------------------------


def test_desktop_resize_validates_the_size(monkeypatch):
    from hypranium import server as srv

    def never():
        raise AssertionError("a bad size reached the nested desktop")

    monkeypatch.setattr(session, "require_nested", never)
    for width, height in ((0, 600), (800, 0), (8193, 600), (800, 8193)):
        with pytest.raises(ValueError, match="1 to 8192"):
            srv.desktop_resize(width, height)


def test_desktop_resize_tool_passes_the_dry_run(monkeypatch):
    from hypranium import server as srv

    calls = []

    class FakeNested:
        def resize(self, width, height, dry=False):
            calls.append((width, height, dry))
            return f"would resize to {width}x{height}"

    monkeypatch.setattr(session, "require_nested", lambda: FakeNested())
    monkeypatch.setenv("HYPRANIUM_DRYRUN", "1")
    assert srv.desktop_resize(800, 600) == "would resize to 800x600"
    assert calls == [(800, 600, True)]


def test_session_status_tool_is_the_session_view(monkeypatch):
    from hypranium import server as srv

    monkeypatch.setattr(session, "status", lambda: {"mode": "nested"})
    assert srv.session_status() == {"mode": "nested"}


# --- a failed resize must never re-point the process at the host ---------------


def test_a_failed_resize_keeps_the_session_pinned_to_the_nested_desktop(
    tmp_path, monkeypatch, spawned
):
    desktop, host = started(tmp_path, monkeypatch)
    monkeypatch.setattr(session, "_nested", desktop)
    nested_runtime = str(desktop.runtime_dir)
    monkeypatch.setattr(session, "_nested_clients", lambda: [])
    from hypranium import hyprctl

    # the restarted output came back at the old size: resize fails after the
    # compositor was stopped
    monkeypatch.setattr(hyprctl, "query",
                        lambda what: [{"name": "WAYLAND-1", "width": 1280,
                                      "height": 720}])
    with pytest.raises(session.NestedError, match="1280x720"):
        desktop.resize(800, 600)
    # the desktop is gone, but the environment must still name it: the next
    # tool may never resolve to the human's desktop
    assert desktop.runtime_dir is None
    assert desktop.broken and session.broken()
    assert os.environ["XDG_RUNTIME_DIR"] == nested_runtime
    assert os.environ["WAYLAND_DISPLAY"] == "wayland-1"
    assert hyprctl._socket_path() is None  # no socket: every request fails closed
    # and what must stay reachable from the host still is
    assert session.host_runtime_dir() == host
    desktop.stop()  # the real shutdown restores the host environment


def test_a_failed_removal_is_not_reported_as_removed(tmp_path, monkeypatch):
    runtime = tmp_path / f"{session.NESTED_PREFIX}fail"
    runtime.mkdir()
    monkeypatch.setattr(session, "_bound_pids", lambda runtime, **kwargs: [])

    def refuse(path):
        raise OSError("busy")

    monkeypatch.setattr(session.shutil, "rmtree", refuse)
    assert session._cleanup_runtime(runtime) is False
    assert runtime.exists()


# --- the output and the config dialect the compositor really reads -------------


def test_start_passes_the_dialect_the_installed_version_reads(tmp_path, monkeypatch,
                                                              spawned):
    monkeypatch.setattr(session.NestedSession, "_installed_version", lambda self: (0, 57))
    desktop, _host = started(tmp_path, monkeypatch)
    try:
        argv, _kwargs = compositor_calls(spawned)[0]
        assert argv[-1] == str(desktop.lua_config_path())
        assert desktop.lua_config_path().is_file() and desktop.config_path().is_file()
    finally:
        desktop.stop()
    monkeypatch.setattr(session.NestedSession, "_installed_version", lambda self: (0, 53))
    desktop, _host = started(tmp_path, monkeypatch)
    try:
        assert compositor_calls(spawned)[-1][0][-1] == str(desktop.config_path())
    finally:
        desktop.stop()


def test_hidden_mode_uses_the_output_of_its_host_window(tmp_path, monkeypatch, spawned):
    # the Wayland backend already made the output the monitor rule targets:
    # nothing to create, and captures have something to capture
    from hypranium import hyprctl

    created = []
    monkeypatch.setattr(hyprctl, "output_create",
                        lambda name, kind="headless": created.append(name))
    desktop, _host = started(tmp_path, monkeypatch)
    try:
        assert created == []
        assert [m["name"] for m in hyprctl.query("monitors")] == ["WAYLAND-1"]
    finally:
        desktop.stop()


def test_hidden_mode_replaces_hyprlands_fallback_output(tmp_path, monkeypatch, spawned):
    from hypranium import hyprctl

    state = {"monitors": [{"name": "WAYLAND-1", "width": 1280, "height": 720},
                          {"name": "FALLBACK", "width": 1920, "height": 1080}]}
    created, removed = [], []

    def query(what):
        return list(state["monitors"]) if what == "monitors" else []

    def create(name, kind="headless"):
        created.append(name)
        state["monitors"].append({"name": name, "width": 1280, "height": 720})

    def remove(name):
        removed.append(name)
        state["monitors"][:] = [m for m in state["monitors"] if m["name"] != name]

    monkeypatch.setattr(hyprctl, "query", query)
    monkeypatch.setattr(hyprctl, "output_create", create)
    monkeypatch.setattr(hyprctl, "output_remove", remove)
    desktop, _host = started(tmp_path, monkeypatch)
    try:
        assert created == [] and removed == ["FALLBACK"]
    finally:
        desktop.stop()


def test_a_host_output_in_a_hidden_session_is_refused(tmp_path, monkeypatch, spawned):
    # if the host's own GPU ever shows up as an output of the nested desktop,
    # anything acting through it could land on the human's screen
    from hypranium import hyprctl

    monkeypatch.setattr(hyprctl, "query", lambda what: (
        [{"name": "eDP-1", "width": 1920, "height": 1080}] if what == "monitors" else []))
    with pytest.raises(session.NestedError, match="eDP-1"):
        session.NestedSession("nested").start()
    assert list(tmp_path.glob(f"{session.NESTED_PREFIX}*")) == []  # torn down


def test_shutdown_hooks_register_once(tmp_path, monkeypatch, spawned):
    monkeypatch.setenv("HYPRANIUM_SESSION", "nested")
    registered = []
    monkeypatch.setattr(session.atexit, "register", registered.append)
    monkeypatch.setattr("hypranium.safety.on_shutdown", registered.append)
    first = session.ensure_nested()
    first.stop()  # the desktop is gone but the module still holds it
    session.ensure_nested()  # a second start registers nothing new
    assert registered.count(session.stop_nested) == 2  # atexit + kill switch, once


def test_hidden_mode_verifies_its_output_size(tmp_path, monkeypatch, spawned):
    # an output created after the config was parsed may keep its own default
    # mode: a monitor rule that did not apply must not pass silently
    from hypranium import hyprctl

    monkeypatch.setattr(hyprctl, "query", lambda what: (
        [{"name": "WAYLAND-1", "width": 1920, "height": 1080}] if what == "monitors" else []))
    with pytest.raises(session.NestedError, match="1920x1080"):
        session.NestedSession("nested").start()
    assert list(tmp_path.glob(f"{session.NESTED_PREFIX}*")) == []  # torn down


def test_a_failed_resize_says_the_desktop_is_gone(tmp_path, monkeypatch, spawned):
    # fail-closed is kept, but the agent must learn that nothing will work
    # any more, not only that the size did not take
    desktop, _host = started(tmp_path, monkeypatch)
    monkeypatch.setattr(session, "_nested_clients", lambda: [])
    from hypranium import hyprctl

    monkeypatch.setattr(hyprctl, "query",
                        lambda what: [{"name": "WAYLAND-1", "width": 1280, "height": 720}])
    with pytest.raises(session.NestedError, match="now gone") as exc:
        desktop.resize(800, 600)
    assert "refuse" in str(exc.value) and "restarted" in str(exc.value)
    assert desktop.broken is True
    assert desktop.runtime_dir is None  # the desktop was torn down
