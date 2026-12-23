"""Session discovery and the nested agent desktop.

Desktop apps launched via dbus/systemd activation often run their MCP
servers without the session variables a terminal has, notably
HYPRLAND_INSTANCE_SIGNATURE and WAYLAND_DISPLAY. Both are
recoverable from the filesystem, because the sockets they point at live
in deterministic places:

    $XDG_RUNTIME_DIR/hypr/<instance-signature>/.socket.sock
    $XDG_RUNTIME_DIR/wayland-<n>

ensure_session_env() fills any missing variable from what it finds
(preferring the most recently started Hyprland instance when several
linger), so hypranium works no matter how its host process was launched.

HYPRANIUM_SESSION picks which desktop those variables name (PRD section 6):

    nested         the default: an agent-owned Hyprland, drawn in a host
                   window that is parked out of sight
    nested-window  the same, but the window stays where a human can watch
    live           the human's own desktop, when explicitly attached to it

In nested mode NestedSession starts a private XDG_RUNTIME_DIR, a private
session bus, and Hyprland nested inside them, then points this process's
environment at it: every hyprctl, input, capture and accessibility call
targets the agent's desktop, and the human's pointer, focus and workspace
are never involved. Both nested modes draw the desktop in a window of the
host Wayland session (a compositor needs an allocator, and the headless
backend has none); hidden mode then parks that window on a special
workspace nobody sees. Its teardown mirrors the wayland-computer-use-mcp
reference: process groups, helpers still bound to the runtime dir, and the
runtime dir itself.
"""

from __future__ import annotations

import atexit
import contextlib
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from hypranium import env

MODES = ("nested", "nested-window", "live")
_NESTED_MODES = ("nested", "nested-window")

# The compositor binary: upstream installs `Hyprland`, a package may spell it
# lowercase. Tried in this order.
_COMPOSITORS = ("Hyprland", "hyprland")
# `Hyprland --version` starts "Hyprland 0.57.2 built from branch ..." and never
# touches a display, so the dialect can be known before the compositor starts.
_VERSION = re.compile(r"Hyprland\s+v?(\d+)\.(\d+)")
# Hyprland 0.57 parses every config file as Lua (the hyprlang manager is gone);
# 0.56 still had both and picked by extension, 0.53 only spoke hyprlang.
LUA_CONFIG_SINCE = (0, 57)


def compositor_version(binary: str = _COMPOSITORS[0]) -> tuple[int, int] | None:
    """The installed compositor's (major, minor), or None when it cannot be
    read (not installed, or an output this version does not know)."""
    try:
        done = subprocess.run(
            [binary, "--version"], capture_output=True, text=True, timeout=10, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = _VERSION.search((done.stdout or "") + (done.stderr or ""))
    return (int(m.group(1)), int(m.group(2))) if m else None


def config_dialect(version: tuple[int, int] | None) -> str:
    """'lua' on Hyprland 0.57+, which reads every config file as Lua;
    'hyprlang' otherwise - including an unreadable version, the dialect every
    release before Lua reads."""
    return "lua" if version is not None and version >= LUA_CONFIG_SINCE else "hyprlang"


def requested_mode() -> str:
    """HYPRANIUM_SESSION: nested (the default), nested-window or live. An
    unknown value counts as nested, the default: a typo must never attach the
    agent to the human's desktop, and a nested failure stays inside the
    agent's own session."""
    what = env.get("SESSION", "nested").strip().lower()
    return what if what in MODES else "nested"


def mode() -> str:
    """'nested' or 'live', the two-valued view the indicator uses, where
    both nested modes count as nested (PRD section 8)."""
    return "live" if requested_mode() == "live" else "nested"


def _runtime_dir() -> Path:
    return Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")


def host_runtime_dir() -> Path:
    """The runtime dir of the process that started this one: the human's,
    even while a nested desktop has replaced XDG_RUNTIME_DIR. What must stay
    visible to them (the activity beacon, `hypranium stop`, the browser
    bridge's socket) lives there."""
    if _nested is not None and _nested._saved_env:
        saved = _nested._saved_env.get("XDG_RUNTIME_DIR")
        # the host may have had none: fall back to where a session's is,
        # never to the nested value now in os.environ
        return Path(saved) if saved else Path(f"/run/user/{os.getuid()}")
    return _runtime_dir()


def discover_hyprland_instance(runtime: Path) -> str | None:
    hypr = runtime / "hypr"
    if not hypr.is_dir():
        return None
    live = [d for d in hypr.iterdir() if d.is_dir() and (d / ".socket.sock").exists()]
    if not live:
        return None
    live.sort(key=lambda d: d.stat().st_mtime, reverse=True)
    return live[0].name


def discover_wayland_display(runtime: Path) -> str | None:
    socks = [
        p.name
        for p in runtime.glob("wayland-*")
        if not p.name.endswith(".lock")
    ]
    return sorted(socks)[0] if socks else None


def truncated_socket(runtime: Path) -> str | None:
    """The IPC socket name Hyprland had to truncate, when the runtime dir is
    too long for sun_path: the bind silently succeeds under a shortened name
    ('.socket.s'), so waiting for '.socket.sock' would only ever time out."""
    hypr = runtime / "hypr"
    if not hypr.is_dir():
        return None
    for entry in hypr.glob("*/*"):
        if (entry.name.startswith(".socket") and entry.name != ".socket.sock"
                and ".socket.sock".startswith(entry.name)):
            return entry.name
    return None


def ensure_session_env() -> None:
    """Make this process's session ready before its first tool: in nested
    mode, point the environment at the nested desktop (starting it if it is
    not running); in live mode, fill missing host variables in-place and
    never override existing ones."""
    if requested_mode() != "live":
        ensure_nested()
        return
    runtime = _runtime_dir()
    os.environ.setdefault("XDG_RUNTIME_DIR", str(runtime))
    if not os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        sig = discover_hyprland_instance(runtime)
        if sig:
            os.environ["HYPRLAND_INSTANCE_SIGNATURE"] = sig
    if not os.environ.get("WAYLAND_DISPLAY"):
        disp = discover_wayland_display(runtime)
        if disp:
            os.environ["WAYLAND_DISPLAY"] = disp


# --- the nested desktop (PRD section 6) ---------------------------------------

# Short on purpose: Hyprland's IPC sockets live under the runtime dir
# ($XDG_RUNTIME_DIR/hypr/<instance signature>/.socket.sock), and sun_path is
# 108 bytes (107 of content). The signature is at most 62 bytes (40-char
# hash, 10-digit time, 10-digit pid), "/hypr/" 6 and "/.socket2.sock" 14,
# leaving 25 for the runtime dir. An over-long path is silently truncated by
# the bind, and the compositor looks healthy while nothing can reach it.
NESTED_PREFIX = "hpn-"
_MKDTEMP_SUFFIX = 8  # tempfile's random name length
_SIGNATURE_MAX = 62  # hash_time_pid
_MAX_RUNTIME_PATH = 107 - len("/hypr/") - _SIGNATURE_MAX - len("/.socket2.sock")
DEFAULT_WIDTH, DEFAULT_HEIGHT = 1280, 720
_START_TIMEOUT = 10.0
_STOP_TIMEOUT = 1.5
# Where the hidden nested desktop's host window is parked: a named special
# workspace no monitor shows, so the human never sees the window, and it is
# gone with the window at teardown.
_PARK_WORKSPACE = "special:hypranium-nested"
_PARK_POLL = 0.04  # the host hyprctl poll while waiting for the window
_PARK_TIMEOUT = 5.0
# What a session is, as environment variables. start() replaces them and
# stop() puts the host's back.
_SESSION_VARS = (
    "XDG_RUNTIME_DIR",
    "HYPRLAND_INSTANCE_SIGNATURE",
    "WAYLAND_DISPLAY",
    "DBUS_SESSION_BUS_ADDRESS",
    "AT_SPI_BUS_ADDRESS",
    "DISPLAY",
    "XDG_CURRENT_DESKTOP",
    "XDG_SESSION_TYPE",
)

# The compositor's config is ours, never the owner's (their hyprland.conf,
# with exec-once, monitor rules for the real displays and autostart, must not
# run in here): it is written into the private runtime dir and passed with
# --config, so XDG_CONFIG_HOME stays the owner's for the apps inside. The
# output size is explicit, never `preferred`, so captures and coordinates are
# predictable. WAYLAND-1 is aquamarine's Wayland output: both nested modes
# draw the desktop in a window of the host session (hidden parks it). A rule
# that matches nothing is kept by Hyprland for if the output appears.
#
# Two dialects: Hyprland 0.57+ parses every config as Lua (the same rules as
# hl.monitor/hl.config), older releases only speak hyprlang. Both texts are
# written and the version picks the file (config_dialect).
_CONFIG = """\
# Hypranium's nested desktop (PRD section 6), generated at startup: a
# private Hyprland with its own config, never the owner's. No exec-once or
# exec lines, so nothing of theirs starts in here.
monitor = WAYLAND-1, {w}x{h}@60, 0x0, 1

general {{
    gaps_in = 5
    gaps_out = 10
    border_size = 2
}}

decoration {{
    rounding = 4
}}

input {{
    kb_layout = us
}}

misc {{
    disable_hyprland_logo = true
    disable_splash_rendering = true
    force_default_wallpaper = 0
    focus_on_activate = false
    render_unfocused_fps = 30
}}
"""

# The same config in Lua, which Hyprland 0.57+ reads (the CI smoke's
# tests/ci/hyprland.lua is the grounded example).
_CONFIG_LUA = """\
-- Hypranium's nested desktop (PRD section 6), generated at startup: a
-- private Hyprland with its own config, never the owner's. No exec-once or
-- exec lines, so nothing of theirs starts in here.
hl.monitor({{ output = "WAYLAND-1", mode = "{w}x{h}@60", position = "0x0", scale = 1 }})
hl.config({{
    general = {{ gaps_in = 5, gaps_out = 10, border_size = 2 }},
    decoration = {{ rounding = 4 }},
    input = {{ kb_layout = "us" }},
    misc = {{
        disable_hyprland_logo = true,
        disable_splash_rendering = true,
        force_default_wallpaper = 0,
        focus_on_activate = false,
        render_unfocused_fps = 30,
    }},
}})
"""


class NestedError(RuntimeError):
    """The nested desktop could not start, is not running, or refused."""


def host_wayland_socket() -> Path | None:
    """The host compositor's Wayland socket, which both nested modes draw
    their window in (hidden parks that window afterwards)."""
    display = os.environ.get("WAYLAND_DISPLAY")
    if not display:
        return None
    path = Path(display) if os.path.isabs(display) else _runtime_dir() / display
    return path if path.exists() else None


class NestedSession:
    """An agent-owned Hyprland desktop: a private XDG_RUNTIME_DIR (0700), a
    private session bus, and Hyprland nested inside them, hidden on a
    virtual output or shown as a window in the host session. HOME is shared,
    so apps open the owner's real documents.

    start() points this process's environment at it and stop() gives the
    host's back; nothing acts on the host while it runs.
    """

    def __init__(self, mode: str = "nested", width: int = DEFAULT_WIDTH,
                 height: int = DEFAULT_HEIGHT) -> None:
        if mode not in _NESTED_MODES:
            raise ValueError(f"a nested session is 'nested' or 'nested-window', not {mode!r}")
        self.mode = mode
        self.width, self.height = width, height
        self.runtime_dir: Path | None = None
        self.instance = ""
        self.wayland_display = ""
        self.dbus_address = ""
        self.compositor_proc: subprocess.Popen[Any] | None = None
        self.dbus_proc: subprocess.Popen[Any] | None = None
        self._saved_env: dict[str, str | None] = {}
        self._host_wayland = host_wayland_socket()
        self._log_path: Path | None = None
        # which config dialect the installed compositor reads (start() sets it
        # from its version; hyprlang is the historical default)
        self.dialect = "hyprlang"
        # set when the desktop was torn down under a still-serving process
        # (a failed resize): every tool must refuse from then on
        self.broken = False

    @property
    def running(self) -> bool:
        return self.compositor_proc is not None and self.compositor_proc.poll() is None

    def _require_runtime(self) -> Path:
        if self.runtime_dir is None:
            raise NestedError("the nested desktop is not running")
        return self.runtime_dir

    def config_home(self) -> Path:
        return self._require_runtime() / "config"

    def config_path(self) -> Path:
        return self.config_home() / "hypr" / "hyprland.conf"

    def lua_config_path(self) -> Path:
        return self.config_home() / "hypr" / "hyprland.lua"

    def active_config_path(self) -> Path:
        """The config file this session's dialect reads."""
        return self.lua_config_path() if self.dialect == "lua" else self.config_path()

    def bus_path(self) -> Path:
        return self._require_runtime() / "bus"

    def config_text(self) -> str:
        """The hyprlang config: an explicit output size and no autostart."""
        return _CONFIG.format(w=self.width, h=self.height)

    def lua_config_text(self) -> str:
        """The same config in Lua, for Hyprland 0.57+."""
        return _CONFIG_LUA.format(w=self.width, h=self.height)

    def command(self, binary: str = _COMPOSITORS[0]) -> list[str]:
        """How the nested compositor starts: our own config, never the
        owner's, in the dialect its version reads."""
        return [binary, "--config", str(self.active_config_path())]

    def start(self) -> None:
        """Bring the nested desktop up once: private runtime dir, session
        bus, compositor, then point this process at it. Any failure cleans
        up what was started and changes nothing in the environment."""
        if self.running:
            return
        cleanup_stale()
        runtime = Path(tempfile.mkdtemp(prefix=NESTED_PREFIX, dir=_runtime_root()))
        with contextlib.suppress(OSError):
            os.chmod(runtime, 0o700)
        self.runtime_dir = runtime
        try:
            (runtime / ".pid").write_text(str(os.getpid()))
            # the nested window takes the host's focus when it maps: remember
            # what had it, to give it back once the window is parked
            previous = self._host_active_window() if self.mode == "nested" else ""
            # the dialect is read from the binary's own version line, before
            # any config file is written or the compositor starts
            self.dialect = config_dialect(self._installed_version())
            self._write_config()
            self.dbus_proc = self._start_dbus()
            self._start_compositor()
            self._wait_ready()
            self._enter_env()
            if self.mode == "nested":
                self._park_host_window(previous)
            self._ensure_output()
            if self.mode == "nested":  # the monitor rule must have applied to it
                self._verify_output(self.width, self.height)
        except BaseException:
            self.stop()
            raise

    def _installed_version(self) -> tuple[int, int] | None:
        for binary in _COMPOSITORS:
            if shutil.which(binary):
                return compositor_version(binary)
        return None

    def _write_config(self) -> None:
        path = self.config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.config_text())
        # both dialects are written: the version picked one file to pass, and
        # a later Hyprland reading the other dir still finds a sane config
        self.lua_config_path().write_text(self.lua_config_text())

    def _start_dbus(self) -> subprocess.Popen[Any]:
        """The nested session's own bus. Its socket is named here instead of
        read from --print-address, so the address is known before the
        process answers."""
        self.dbus_address = f"unix:path={self.bus_path()}"
        try:
            proc = subprocess.Popen(
                ["dbus-daemon", "--session", "--nofork", f"--address={self.dbus_address}"],
                env=self._sandbox_env(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except FileNotFoundError:
            raise NestedError(
                "dbus-daemon not found: a nested desktop needs its own session bus "
                "(install dbus)"
            ) from None
        self._wait_path(self.bus_path(), proc, "the nested session bus")
        return proc

    def _start_compositor(self) -> None:
        # the child keeps its own copy of the fd, so the handle closes here
        # and the log stays readable for _log_tail
        self._log_path = self._require_runtime() / "hyprland.log"
        with open(self._log_path, "wb") as log:
            for binary in _COMPOSITORS:
                try:
                    self.compositor_proc = subprocess.Popen(
                        self.command(binary),
                        env=self._compositor_env(),
                        stdin=subprocess.DEVNULL,
                        stdout=log,
                        stderr=log,
                        start_new_session=True,
                    )
                except FileNotFoundError:
                    continue
                return
        raise NestedError(
            f"{' or '.join(_COMPOSITORS)} not found: a nested desktop needs Hyprland "
            "installed; set HYPRANIUM_SESSION=live to use the desktop you are on instead"
        )

    def _sandbox_env(self) -> dict[str, str]:
        """The private session every nested process shares: its own runtime
        dir and session bus, none of the host's compositor identity or
        display (a D-Bus-activated service must not reach the human's), and
        none of the host's accessibility bus. HOME and XDG_CONFIG_HOME stay
        the owner's, so apps keep their real settings."""
        e = os.environ.copy()
        e["XDG_RUNTIME_DIR"] = str(self._require_runtime())
        # the nested session is Hyprland on Wayland whatever the host is (an
        # X11 host leaves XDG_SESSION_TYPE=x11 behind while DISPLAY is gone)
        e["XDG_CURRENT_DESKTOP"] = "Hyprland"
        e["XDG_SESSION_TYPE"] = "wayland"
        # Hyprland writes its crash reports to $XDG_CACHE_HOME/hyprland: a
        # nested compositor's crashes are not the owner's, so keep them out of
        # the shared HOME cache (they go with the runtime dir at teardown)
        e["XDG_CACHE_HOME"] = str(self._require_runtime() / "cache")
        e.pop("AT_SPI_BUS_ADDRESS", None)  # resolved from the private bus instead
        e.pop("NO_AT_BRIDGE", None)
        for name in ("HYPRLAND_INSTANCE_SIGNATURE", "WAYLAND_DISPLAY", "DISPLAY"):
            e.pop(name, None)
        if self.dbus_address:
            e["DBUS_SESSION_BUS_ADDRESS"] = self.dbus_address
        else:
            e.pop("DBUS_SESSION_BUS_ADDRESS", None)
        return e

    def _compositor_env(self) -> dict[str, str]:
        """What the nested compositor runs with: the sandbox environment and
        the host's Wayland socket, which it draws its window in (hidden mode
        parks that window afterwards). Its config is the --config argument,
        so XDG_CONFIG_HOME stays the owner's for the apps it starts."""
        e = self._sandbox_env()
        host = self._host_wayland
        if host is None:
            raise NestedError(
                f"the {self.mode} session draws the nested desktop in a window of the "
                "host session, and there is none here (WAYLAND_DISPLAY is unset)"
            )
        link = self._require_runtime() / f"host-{host.name}"
        if not link.is_symlink():
            os.symlink(host, link)
        e["WAYLAND_DISPLAY"] = link.name
        return e

    def _wait_path(self, path: Path, proc: subprocess.Popen[Any], what: str) -> None:
        deadline = time.monotonic() + _START_TIMEOUT
        while time.monotonic() < deadline:
            if path.exists():
                return
            if proc.poll() is not None:
                raise NestedError(f"{what} exited during startup (code {proc.returncode})")
            time.sleep(0.05)
        raise NestedError(f"{what} did not come up within {_START_TIMEOUT:g}s")

    def _wait_ready(self) -> None:
        """Wait for the nested compositor's sockets, then remember its
        instance signature and Wayland display."""
        runtime = self._require_runtime()
        deadline = time.monotonic() + _START_TIMEOUT
        while time.monotonic() < deadline:
            instance = discover_hyprland_instance(runtime)
            display = discover_wayland_display(runtime)
            if instance and display:
                self.instance, self.wayland_display = instance, display
                return
            truncated = truncated_socket(runtime)
            if truncated:
                raise NestedError(
                    f"the nested compositor's IPC socket was bound as {truncated!r}, "
                    f"not '.socket.sock': {runtime}/hypr/<signature>/.socket.sock is "
                    "over the 107-byte Unix socket limit, so Hyprland silently "
                    "truncated it. Set TMPDIR to a shorter directory."
                )
            if self.compositor_proc is not None and self.compositor_proc.poll() is not None:
                raise NestedError(
                    "the nested Hyprland exited during startup "
                    f"(code {self.compositor_proc.returncode}){self._log_tail()}"
                )
            time.sleep(0.05)
        raise NestedError(
            f"the nested Hyprland did not come up within {_START_TIMEOUT:g}s{self._log_tail()}"
        )

    def _ensure_output(self) -> None:
        """Make sure the desktop has the output the config targets, and no
        other. Both nested modes draw the desktop in a window of the host
        session, so aquamarine's Wayland output (WAYLAND-*) is the one; a
        non-Wayland output would be the host's own GPU, which a nested
        session must never draw on or target. Hyprland's emergency output
        (FALLBACK, what it makes when no output exists) is removed."""
        from hypranium import hyprctl

        names = [str(m.get("name") or "") for m in hyprctl.query("monitors") or []]
        foreign = [n for n in names if not n.startswith("WAYLAND-") and n != "FALLBACK"]
        if foreign:
            raise NestedError(
                f"the nested desktop is showing {', '.join(foreign)}, not a WAYLAND-* "
                "output: that is the host's own display, so this session refuses to "
                "drive it"
            )
        if "FALLBACK" in names:
            hyprctl.output_remove("FALLBACK")  # Hyprland's emergency output; ours is real

    def _enter_env(self) -> None:
        """Point this process at the nested desktop: from here every hyprctl,
        input, capture and a11y call targets it, never the host's."""
        if not self._saved_env:
            self._saved_env = {name: os.environ.get(name) for name in _SESSION_VARS}
        os.environ.update({
            "XDG_RUNTIME_DIR": str(self._require_runtime()),
            "HYPRLAND_INSTANCE_SIGNATURE": self.instance,
            "WAYLAND_DISPLAY": self.wayland_display,
            "DBUS_SESSION_BUS_ADDRESS": self.dbus_address,
            "XDG_CURRENT_DESKTOP": "Hyprland",
            "XDG_SESSION_TYPE": "wayland",
        })
        os.environ.pop("AT_SPI_BUS_ADDRESS", None)
        os.environ.pop("DISPLAY", None)  # Wayland only: no X11 fallback in the agent's session

    def _leave_env(self) -> None:
        for name, value in self._saved_env.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        self._saved_env = {}

    # --- the host session the hidden window is parked in ---------------------

    @contextlib.contextmanager
    def _host_env(self) -> Iterator[None]:
        """Temporarily put the HOST session's variables back. After
        _enter_env this process's environment names the nested desktop, and
        a host IPC call (to park the nested window) must never reach it
        instead; before it, the environment already is the host's."""
        if not self._saved_env:
            yield
            return
        names = ("XDG_RUNTIME_DIR", "HYPRLAND_INSTANCE_SIGNATURE", "WAYLAND_DISPLAY")
        current = {name: os.environ.get(name) for name in names}
        for name in names:
            value = self._saved_env.get(name)
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        try:
            yield
        finally:
            for name, value in current.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value

    def _host_query(self, command: str) -> Any:
        from hypranium import hyprctl

        with self._host_env():
            return hyprctl.query(command)

    def _host_dispatch(self, name: str, *args: str) -> None:
        from hypranium import hyprctl

        with self._host_env():
            hyprctl.dispatch(name, *args)

    def _host_active_window(self) -> str:
        return str((self._host_query("activewindow") or {}).get("address") or "")

    def _host_window(self) -> dict[str, Any] | None:
        """The host client that is this nested compositor's window: class
        aquamarine, a title naming our output, and our compositor's pid
        (another nested session's window is the same class and title)."""
        output = self.wayland_display.upper()
        pid = self.compositor_proc.pid if self.compositor_proc else None
        for client in self._host_query("clients") or []:
            if client.get("class") != "aquamarine":
                continue
            if output and output not in str(client.get("title") or "").upper():
                continue
            if pid is not None and client.get("pid") not in (None, pid):
                continue
            return client
        return None

    def _park_host_window(self, previous: str) -> None:
        """Move the nested compositor's host window to a special workspace
        nobody sees, and give the host's focus back: mapping took it.
        The window is polled for (it appears a moment after the compositor
        starts); one that never appears is an error, not a silently visible
        desktop. The host's cursor and workspace are never touched."""
        deadline = time.monotonic() + _PARK_TIMEOUT
        window = self._host_window()
        while window is None and time.monotonic() < deadline:
            time.sleep(_PARK_POLL)
            window = self._host_window()
        if window is None:
            raise NestedError(
                "the nested compositor's window did not appear in the host session "
                f"within {_PARK_TIMEOUT:g}s"
            )
        address = f"address:{window.get('address') or ''}"
        # a hidden host window gets no frame callbacks, and the nested compositor
        # then stalls once its buffers are exhausted (captures hang, apps freeze):
        # render_unfocused keeps the host presenting it while nobody sees it
        self._host_dispatch("setprop", address, "render_unfocused", "1")
        self._host_dispatch("movetoworkspacesilent", f"{_PARK_WORKSPACE},{address}")
        active = self._host_active_window()
        if previous and active != previous:
            from hypranium import hyprctl

            # best effort: the host window may have closed meanwhile, and a
            # failed restore must not take the nested desktop down with it
            with contextlib.suppress(hyprctl.HyprctlError):
                self._host_dispatch("focuswindow", f"address:{previous}")

    def resize(self, width: int, height: int, dry: bool = False) -> str:
        """Restart the nested output at another resolution, and say so.
        Refused while windows are open: the restart closes them, as
        deskwright refuses. With `dry`, every check runs and the plan comes
        back instead of the restart."""
        if not self.running:
            raise NestedError("no nested desktop is running to resize")
        if self.mode == "nested-window":
            raise NestedError(
                "desktop_resize is only for the hidden nested desktop: in nested-window "
                "the desktop is drawn in a window of the host session and its size "
                "follows that window, so a monitor rule cannot resize it (resize the "
                "Hyprland window in the host instead)"
            )
        if (width, height) == (self.width, self.height):
            return f"the nested desktop is already {width}x{height}"
        open_windows = _nested_clients()
        if open_windows:
            raise NestedError(
                f"{len(open_windows)} window(s) are open in the nested desktop, and resizing "
                "restarts its compositor, which closes them: close them first "
                "(window_act close_window)"
            )
        if dry:
            return (
                f"DRY RUN, nothing was delivered: would restart the nested output at "
                f"{width}x{height}"
            )
        previous = self._host_active_window()  # the restarted window takes focus
        self._stop_compositor()
        self.width, self.height = width, height
        try:
            self._write_config()
            self._start_compositor()
            self._wait_ready()
            os.environ["HYPRLAND_INSTANCE_SIGNATURE"] = self.instance
            os.environ["WAYLAND_DISPLAY"] = self.wayland_display
            self._park_host_window(previous)
            self._ensure_output()
            self._verify_output(width, height)
        except BaseException as exc:
            # The server keeps serving after this raises: restoring the host
            # environment here would point the next tool at the human's
            # desktop. Tear the desktop down, keep the process pinned to the
            # dead nested session (fail closed), and refuse everything.
            self.broken = True
            self.stop(keep_env=True)
            if not isinstance(exc, Exception):
                raise
            raise NestedError(
                f"{exc}; the nested desktop is now gone and every tool will refuse "
                "until the hypranium process is restarted") from exc
        return f"the nested desktop is now {width}x{height}"

    def _verify_output(self, width: int, height: int) -> None:
        """Hyprland keeps a monitor rule for an output that does not exist and
        ignores one whose name matches nothing: a resize that silently kept
        the old size would be a phantom success."""
        from hypranium import hyprctl

        sizes = [
            (int(m.get("width") or 0), int(m.get("height") or 0))
            for m in hyprctl.query("monitors") or []
        ]
        if (width, height) not in sizes:
            shown = ", ".join(f"{w}x{h}" for w, h in sizes) or "no monitor"
            raise NestedError(
                f"the nested output came up at {shown}, not {width}x{height}: Hyprland "
                "did not take the monitor rule"
            )

    def _stop_compositor(self) -> None:
        """Stop the compositor alone, keeping the bus and runtime dir, and
        forget its sockets: a new instance gets a new signature, and a
        leftover socket would look like the new one."""
        _terminate_group(self.compositor_proc)
        self.compositor_proc = None
        runtime = self._require_runtime()
        if self.instance:
            shutil.rmtree(runtime / "hypr" / self.instance, ignore_errors=True)
        if self.wayland_display:
            for name in (self.wayland_display, f"{self.wayland_display}.lock"):
                (runtime / name).unlink(missing_ok=True)
        self.instance = self.wayland_display = ""

    def _log_tail(self, lines: int = 4) -> str:
        if self._log_path is None:
            return ""
        with contextlib.suppress(OSError):
            text = self._log_path.read_text(errors="replace")
        tail = [ln.strip() for ln in text.splitlines() if ln.strip()][-lines:]
        return f": {' | '.join(tail)}" if tail else ""

    def stop(self, keep_env: bool = False) -> None:
        """Tear it down: the compositor and the bus (their whole process
        groups), helpers still bound to the runtime dir, the runtime dir
        itself, and this process's host environment back.

        `keep_env` leaves the environment pointed at the dead nested session
        instead of restoring the host's: a desktop torn down under a process
        that keeps serving (a failed resize, which marks itself broken) must
        never hand the next tool the human's desktop."""
        _terminate_group(self.compositor_proc)
        self.compositor_proc = None
        _terminate_group(self.dbus_proc)
        self.dbus_proc = None
        self._log_path = None
        if self.runtime_dir is not None:
            if not _cleanup_runtime(self.runtime_dir):
                print(
                    f"hypranium: warning: left {self.runtime_dir} in place: it could not "
                    "be removed safely (a document portal mount or a file it could not "
                    "delete)",
                    file=sys.stderr,
                )
            self.runtime_dir = None
        self.dbus_address = self.instance = self.wayland_display = ""
        if not keep_env:
            self._leave_env()
        from hypranium import hyprctl  # local: session is imported by light paths

        hyprctl.forget_provider()  # the cached dialect belonged to the dead instance


def _nested_clients() -> list[dict[str, Any]]:
    """The windows open in the instance this process targets."""
    from hypranium import hyprctl

    return hyprctl.query("clients") or []


_nested: NestedSession | None = None
_hooks_registered = False


def ensure_nested() -> NestedSession:
    """This process's nested desktop, started if it is not running yet.
    Teardown is registered with atexit, and with the kill switch when safety
    is armed, so a short-lived CLI verb leaves no compositor behind."""
    global _nested, _hooks_registered
    if _nested is not None and _nested.running:
        return _nested
    if _nested is not None:
        _nested.stop()
    _nested = NestedSession(mode=requested_mode())
    _nested.start()
    if not _hooks_registered:  # once: every start would register another pair
        atexit.register(stop_nested)
        from hypranium import safety  # local: only the nested start needs it

        safety.on_shutdown(stop_nested)  # SIGTERM skips atexit
        _hooks_registered = True
    return _nested


def nested() -> NestedSession | None:
    """The nested desktop this process started, if any."""
    return _nested


def broken() -> bool:
    """Whether this process's nested desktop was torn down mid-serve (a
    failed resize): every tool refuses from then on, so nothing can fall
    through to the host's desktop."""
    return _nested is not None and getattr(_nested, "broken", False)


def stop_nested() -> None:
    """Tear down this process's nested desktop, if one is running."""
    global _nested
    if _nested is not None:
        _nested.stop()
        _nested = None


def require_nested() -> NestedSession:
    """The running nested desktop, for a tool that only means something there."""
    if requested_mode() == "live":
        raise NestedError(
            "this is a live session (HYPRANIUM_SESSION=live): there is no nested desktop to act on"
        )
    if _nested is None or not _nested.running:
        raise NestedError("no nested desktop is running in this process")
    return _nested


def status() -> dict[str, Any]:
    """What this session is: its mode, its compositor, the instance every
    action targets, and the apps hypranium opened in it."""
    requested = requested_mode()
    desktop = _nested if _nested is not None and _nested.running else None
    clients: list[dict[str, Any]] = []
    error = ""
    if requested == "live" or desktop is not None:
        # never read the host's desktop in nested mode without a nested session
        from hypranium import hyprctl

        try:
            clients = _nested_clients()
        except hyprctl.HyprctlError as exc:  # unreachable is a status, not a crash
            error = str(exc)
    if requested == "live":
        compositor: dict[str, Any] = {
            "kind": "hyprland", "nested": False, "running": not error
        }
    elif desktop is not None:
        compositor = {
            "kind": "hyprland",
            "nested": True,
            "running": True,
            "pid": desktop.compositor_proc.pid if desktop.compositor_proc else None,
            "resolution": f"{desktop.width}x{desktop.height}",
        }
    else:
        compositor = {"kind": "hyprland", "nested": True, "running": False}
    if error:
        compositor["error"] = error
    apps: list[dict[str, Any]] = []
    if clients:
        from hypranium import hyprctl, trust

        owned = trust.owned()
        apps = [
            {
                "class": c.get("class", ""),
                "pid": c.get("pid"),
                "workspace": hyprctl.workspace_ref(c.get("workspace")),
            }
            for c in clients
            if c.get("address") in owned
        ]
    # None when nested and nothing is running: the host's variables are not
    # a target there, every action is refused instead
    target: dict[str, Any] | None = None
    if requested == "live" or desktop is not None:
        target = {
            "runtime_dir": os.environ.get("XDG_RUNTIME_DIR", ""),
            "instance": os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", ""),
            "wayland_display": os.environ.get("WAYLAND_DISPLAY", ""),
        }
    return {
        "mode": requested,
        "compositor": compositor,
        "target": target,
        "managed_apps": apps,
    }


# --- private runtime dir lifecycle --------------------------------------------


def _runtime_root() -> Path:
    """Where the private runtime dirs live: TMPDIR when its path leaves room
    for the socket path, /tmp otherwise. A runtime dir too long for sun_path
    makes Hyprland bind a truncated socket name nothing can find."""
    root = Path(tempfile.gettempdir())
    if len(str(root)) + len(NESTED_PREFIX) + _MKDTEMP_SUFFIX <= _MAX_RUNTIME_PATH:
        return root
    return Path("/tmp")


def _marker_pid(runtime: Path) -> int | None:
    try:
        return int((runtime / ".pid").read_text().strip())
    except (OSError, ValueError):
        return None


def cleanup_stale(root: Path | None = None) -> list[Path]:
    """Remove nested runtime dirs whose owner process is gone: a server
    killed with SIGKILL or a verb that crashed leaves its whole private
    session behind. A dir with no pid marker, a malformed one, or one whose
    pid is alive (or another user's) is left alone. Returns what it removed."""
    root = _runtime_root() if root is None else root
    removed: list[Path] = []
    for candidate in sorted(root.glob(f"{NESTED_PREFIX}*")):
        try:
            if candidate.is_symlink() or not candidate.is_dir():
                continue
            if candidate.stat().st_uid != os.geteuid():
                continue
        except OSError:
            continue
        pid = _marker_pid(candidate)
        if pid is None or pid <= 1 or pid == os.getpid():
            continue
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            if _cleanup_runtime(candidate):
                removed.append(candidate)
        except OSError:
            pass  # alive, or another user's: not ours to remove
    return removed


def _cleanup_runtime(runtime: Path) -> bool:
    """Remove a nested runtime dir safely: unmount any document portal mount
    (deleting through it could touch the owner's real documents), terminate
    helpers still bound to it, then delete it. False, and nothing deleted,
    when the mount could not be unmounted: a stale dir is the lesser evil.
    False too when the deletion itself failed, so no caller reports a dir
    removed that is still there."""
    unmounted = _unmount_doc_portal(runtime)
    _terminate_bound(runtime)
    if not (unmounted or _unmount_doc_portal(runtime)):
        return False
    try:
        shutil.rmtree(runtime)
    except OSError:
        return False
    return True


def _unmount_doc_portal(runtime: Path) -> bool:
    """Unmount the document portal's FUSE mount inside the runtime dir.
    True when nothing is mounted there afterwards.

    A successful unmount leaves the mountpoint DIRECTORY behind, so what is
    checked is the mount, not the path: a second call after a success must
    not report a failure."""
    doc = runtime / "doc"  # the xdg-document-portal's FUSE mount
    if not os.path.ismount(doc):
        return True
    for tool in ("fusermount3", "fusermount", "umount"):
        if shutil.which(tool) is None:
            continue
        argv = [tool, "-l", str(doc)] if tool == "umount" else [tool, "-u", "-z", str(doc)]
        try:
            done = subprocess.run(
                argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=_STOP_TIMEOUT, check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if done.returncode == 0:
            return True
    return not os.path.ismount(doc)


def _bound_pids(runtime: Path, proc_root: Path = Path("/proc")) -> list[int]:
    """This user's processes whose environment or command line names
    `runtime`: detached helpers (a11y registries, dbus-activated services,
    apps) that outlive the compositor."""
    marker = os.fsencode(str(runtime))
    own, uid = os.getpid(), os.geteuid()
    found: list[int] = []
    try:
        entries = list(proc_root.iterdir())
    except OSError:
        return found
    for entry in entries:
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        if pid <= 1 or pid == own:
            continue
        try:
            if entry.stat().st_uid != uid:
                continue
            for name in ("environ", "cmdline"):
                try:
                    if marker in (entry / name).read_bytes():
                        found.append(pid)
                        break
                except OSError:
                    continue
        except OSError:
            continue
    return found


def _terminate_bound(runtime: Path) -> None:
    """Terminate, then kill, helpers still bound to a runtime dir."""
    victims = _bound_pids(runtime)
    for pid in victims:
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGTERM)
    if not victims:
        return
    deadline = time.monotonic() + _STOP_TIMEOUT
    remaining = set(victims)
    while remaining and time.monotonic() < deadline:
        for pid in list(remaining):
            try:
                os.kill(pid, 0)
            except OSError:
                remaining.discard(pid)
        if remaining:
            time.sleep(0.05)
    for pid in remaining:
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGKILL)


def _terminate_group(proc: subprocess.Popen[Any] | None) -> None:
    """Terminate a spawned process and its whole group (start_new_session
    made it a session leader), then kill it if it lingers. Never signals
    this process's own group."""
    if proc is None:
        return
    pgid: int | None = None
    try:
        candidate = os.getpgid(proc.pid)
        if candidate > 1 and candidate != os.getpgid(0):
            pgid = candidate
    except OSError:
        pgid = None
    try:
        if pgid is not None:
            os.killpg(pgid, signal.SIGTERM)
        else:
            proc.terminate()
    except OSError:
        pass
    try:
        proc.wait(timeout=_STOP_TIMEOUT)
        return
    except subprocess.TimeoutExpired:
        pass
    except OSError:
        return
    try:
        if pgid is not None:
            os.killpg(pgid, signal.SIGKILL)
        else:
            proc.kill()
    except OSError:
        pass
    with contextlib.suppress(Exception):
        proc.wait(timeout=_STOP_TIMEOUT)
