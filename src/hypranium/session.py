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

    nested         the default: an agent-owned Hyprland, hidden behind a
                   virtual output
    nested-window  the same, drawn as a window in the host session so a
                   human can watch
    live           the human's own desktop, when explicitly attached to it

In nested mode NestedSession starts a private XDG_RUNTIME_DIR, a private
session bus, and Hyprland nested inside them, then points this process's
environment at it: every hyprctl, input, capture and accessibility call
targets the agent's desktop, and the human's pointer, focus and workspace
are never involved. Its teardown mirrors the wayland-computer-use-mcp
reference: process groups, helpers still bound to the runtime dir, and the
runtime dir itself.
"""

from __future__ import annotations

import atexit
import contextlib
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from hypranium import env

MODES = ("nested", "nested-window", "live")
_NESTED_MODES = ("nested", "nested-window")

# The compositor binary: upstream installs `Hyprland`, a package may spell it
# lowercase. Tried in this order.
_COMPOSITORS = ("Hyprland", "hyprland")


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

NESTED_PREFIX = "hypranium-nested-"
DEFAULT_WIDTH, DEFAULT_HEIGHT = 1280, 720
_START_TIMEOUT = 10.0
_STOP_TIMEOUT = 1.5
# What a session is, as environment variables. start() replaces them and
# stop() puts the host's back.
_SESSION_VARS = (
    "XDG_RUNTIME_DIR",
    "HYPRLAND_INSTANCE_SIGNATURE",
    "WAYLAND_DISPLAY",
    "DBUS_SESSION_BUS_ADDRESS",
    "AT_SPI_BUS_ADDRESS",
    "DISPLAY",
)

# Hyprland reads its config from $XDG_CONFIG_HOME/hypr, so the nested session
# gets a private config home: the owner's hyprland.conf (exec-once, monitor
# rules for the real displays, autostart) never runs in here. The output size
# is explicit, never `preferred`, so captures and coordinates are predictable.
# HEADLESS-1 is aquamarine's headless output (hidden mode); WL-1 is its
# Wayland output (nested-window draws one in the host). The rule that matches
# nothing is kept by Hyprland for if the output appears, so both are written.
_CONFIG = """\
# Hypranium's nested desktop (PRD section 6), generated at startup: a
# private Hyprland with its own config, never the owner's. No exec-once or
# exec lines, so nothing of theirs starts in here.
monitor = HEADLESS-1, {w}x{h}@60, 0x0, 1
monitor = WL-1, {w}x{h}@60, 0x0, 1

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


class NestedError(RuntimeError):
    """The nested desktop could not start, is not running, or refused."""


def host_wayland_socket() -> Path | None:
    """The host compositor's Wayland socket, which nested-window draws in."""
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

    def bus_path(self) -> Path:
        return self._require_runtime() / "bus"

    def config_text(self) -> str:
        """The nested Hyprland's whole config: an explicit output size and no
        autostart."""
        return _CONFIG.format(w=self.width, h=self.height)

    def command(self, binary: str = _COMPOSITORS[0]) -> list[str]:
        """How the nested compositor starts: our own config, never the
        owner's."""
        return [binary, "--config", str(self.config_path())]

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
            self._write_config()
            self.dbus_proc = self._start_dbus()
            self._start_compositor()
            self._wait_ready()
            self._enter_env()
        except BaseException:
            self.stop()
            raise

    def _write_config(self) -> None:
        path = self.config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.config_text())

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
        the host's Wayland socket only in nested-window, where its window is
        drawn in the host session. Its config is the --config argument, so
        XDG_CONFIG_HOME stays the owner's for the apps it starts."""
        e = self._sandbox_env()
        if self.mode == "nested-window":
            host = self._host_wayland
            if host is None:
                raise NestedError(
                    "nested-window draws its window in the host session, and there is "
                    "none here (WAYLAND_DISPLAY is unset)"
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
            if self.compositor_proc is not None and self.compositor_proc.poll() is not None:
                raise NestedError(
                    "the nested Hyprland exited during startup "
                    f"(code {self.compositor_proc.returncode}){self._log_tail()}"
                )
            time.sleep(0.05)
        raise NestedError(
            f"the nested Hyprland did not come up within {_START_TIMEOUT:g}s{self._log_tail()}"
        )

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

    def resize(self, width: int, height: int, dry: bool = False) -> str:
        """Restart the nested output at another resolution, and say so.
        Refused while windows are open: the restart closes them, as
        deskwright refuses. With `dry`, every check runs and the plan comes
        back instead of the restart."""
        if not self.running:
            raise NestedError("no nested desktop is running to resize")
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
        self._stop_compositor()
        self.width, self.height = width, height
        try:
            self._write_config()
            self._start_compositor()
            self._wait_ready()
            os.environ["HYPRLAND_INSTANCE_SIGNATURE"] = self.instance
            os.environ["WAYLAND_DISPLAY"] = self.wayland_display
            self._verify_output(width, height)
        except BaseException:
            # The server keeps serving after this raises: restoring the host
            # environment here would point the next tool at the human's
            # desktop. Tear the desktop down, keep the process pinned to the
            # dead nested session (fail closed), and refuse everything.
            self.broken = True
            self.stop(keep_env=True)
            raise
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


def ensure_nested() -> NestedSession:
    """This process's nested desktop, started if it is not running yet.
    Teardown is registered with atexit, and with the kill switch when safety
    is armed, so a short-lived CLI verb leaves no compositor behind."""
    global _nested
    if _nested is not None and _nested.running:
        return _nested
    if _nested is not None:
        _nested.stop()
    _nested = NestedSession(mode=requested_mode())
    _nested.start()
    atexit.register(stop_nested)
    from hypranium import safety  # local: only the nested start needs it

    safety.on_shutdown(stop_nested)  # SIGTERM skips atexit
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
    return Path(tempfile.gettempdir())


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
