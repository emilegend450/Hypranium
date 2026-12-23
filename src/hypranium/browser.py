"""The browser bridge: hypranium's reach into the human's Chrome, Chromium or
Brave, through the hypruse-browser extension.

Chrome starts `hypranium browser-host` when the extension connects, over
native messaging (`framing`). The host relays between that pipe and a unix
socket only the owner can reach (`host`), and the tools talk to the socket
with `BrowserClient`. `install` writes the manifest that tells Chrome where
the host is; the extension itself lives at
https://github.com/IlyasKhallouki/hypruse-browser and its docs/PROTOCOL.md
is the message format spoken here.

Ported from the hypruse browser bridge as it stands in connorhet's fork
(https://github.com/connorhet/hypruse), MIT, Copyright (c) 2026 Ilyas
Khallouki. Adapted to hypranium's names and runtime directory; the host name
stays dev.hypruse.browser because the extension connects to it by name.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import itertools
import json
import os
import socket
import struct
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO

from hypranium import session

# how many Chrome profiles can each have the extension connected at once
MAX_BROWSERS = 8
# Chrome refuses a message from the host larger than 1 MB and sends the host
# up to 64 MiB
MAX_TO_BROWSER = 1024 * 1024
MAX_FROM_BROWSER = 64 * 1024 * 1024
# native byte order and size, as Chrome reads the length prefix; every
# Hyprland target is little-endian, so this is "<I" in practice
_LENGTH = struct.Struct("=I")

HOST_NAME = "dev.hypruse.browser"  # the extension's connectNative() name
EXTENSION_ID = "pcfjlemgcbbpppclachnobhnnnahpgoj"
# where each browser keeps its per-user configuration, relative to $HOME
BROWSERS: dict[str, str] = {
    "chrome": ".config/google-chrome",
    "chromium": ".config/chromium",
    "brave": ".config/BraveSoftware/Brave-Browser",
}
LAUNCHER = ".local/share/hypranium/browser-host"


# --- native messaging framing -------------------------------------------


class FrameTooLarge(ValueError):
    """A message past what Chrome allows in that direction."""


def encode_frame(message: dict[str, Any]) -> bytes:
    body = json.dumps(message, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(body) > MAX_TO_BROWSER:
        raise FrameTooLarge(f"{len(body)} bytes is over Chrome's {MAX_TO_BROWSER} byte limit")
    return _LENGTH.pack(len(body)) + body


def _exactly(stream: BinaryIO, count: int) -> bytes | None:
    chunks: list[bytes] = []
    while count:
        chunk = stream.read(count)
        if not chunk:
            return None
        chunks.append(chunk)
        count -= len(chunk)
    return b"".join(chunks)


def read_frame(stream: BinaryIO) -> dict[str, Any] | None:
    """The next message, or None at the end of the stream (Chrome closed the pipe)."""
    head = _exactly(stream, _LENGTH.size)
    if head is None:
        return None
    (length,) = _LENGTH.unpack(head)
    if length > MAX_FROM_BROWSER:
        raise FrameTooLarge(f"a frame claiming {length} bytes")
    body = _exactly(stream, length)
    if body is None:
        return None
    message = json.loads(body)
    if not isinstance(message, dict):
        raise ValueError("a native message must be a JSON object")
    return message


# --- where the sockets are ----------------------------------------------


def socket_path() -> Path:
    override = os.environ.get("HYPRANIUM_BROWSER_DIR")
    if override:
        return Path(override) / "browser.sock"
    # the human's Chrome runs in the host session, not a nested one, so the
    # socket is found in the host's runtime dir (session.host_runtime_dir)
    return session.host_runtime_dir() / "hypranium" / "browser.sock"


def slot_paths(first: Path | None = None) -> list[Path]:
    """Every socket a browser may hold: browser.sock, then browser-2.sock and
    on, one per Chrome profile that has the extension."""
    first = Path(first) if first is not None else socket_path()
    rest = [first.with_name(f"{first.stem}-{n}{first.suffix}") for n in range(2, MAX_BROWSERS + 1)]
    return [first, *rest]


def socket_paths(first: Path | None = None) -> list[Path]:
    """The sockets that exist now, in slot order."""
    return [path for path in slot_paths(first) if path.exists()]


class BrowserUnavailable(Exception):
    """No host is listening: Chrome is closed, or the extension is not loaded."""


class BrowserError(Exception):
    """The extension, or the host, answered with an error."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code
        self.message = message


# --- the client the tools use -------------------------------------------


class BrowserClient:
    """A blocking client for the browser host's socket: one request at a time,
    each with a deadline. Events that arrive while a call waits are kept (the
    newest 50). A call that times out closes the connection, because its answer
    may still arrive and would be read as the next call's; the next call
    reconnects."""

    def __init__(self, path: str | Path | None = None, *, timeout: float = 5.0) -> None:
        self.path = Path(path) if path is not None else socket_path()
        self.timeout = timeout
        self.hello: dict[str, Any] = {}
        self.events: list[dict[str, Any]] = []
        self._sock: socket.socket | None = None
        self._buffer = b""
        self._lock = threading.Lock()
        self._ids = itertools.count(1)

    def __enter__(self) -> BrowserClient:
        self.connect()
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def __repr__(self) -> str:
        return f"BrowserClient({str(self.path)!r})"

    def connect(self) -> dict[str, Any]:
        if self._sock is not None:
            return self.hello
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.settimeout(self.timeout)
            sock.connect(str(self.path))
        except OSError as exc:
            sock.close()
            raise BrowserUnavailable(
                f"no browser host at {self.path}: is Chrome running with the "
                "hypruse-browser extension? (hypranium browser status checks it)"
            ) from exc
        self._sock, self._buffer = sock, b""
        try:
            first = self._read_wire_line(time.monotonic() + self.timeout)
        except (BrowserError, ValueError) as exc:
            self.close()
            raise BrowserUnavailable("the browser host did not say hello") from exc
        self.hello = first.get("hello", {}) if isinstance(first, dict) else {}
        return self.hello

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            finally:
                self._sock, self._buffer = None, b""

    def _read_wire_line(self, deadline: float) -> dict[str, Any]:
        """One line from the host, bounded by the call's whole deadline rather
        than a per-recv timeout a trickling host could stretch forever."""
        assert self._sock is not None
        while b"\n" not in self._buffer:
            left = deadline - time.monotonic()
            if left <= 0:
                raise BrowserError("timeout", "no answer in time")
            self._sock.settimeout(left)
            try:
                chunk = self._sock.recv(65536)
            except TimeoutError as exc:
                raise BrowserError("timeout", "no answer in time") from exc
            except OSError as exc:
                raise BrowserError("no_extension", "the browser host went away") from exc
            if not chunk:
                raise BrowserError("no_extension", "the browser host went away")
            self._buffer += chunk
        line, self._buffer = self._buffer.split(b"\n", 1)
        return json.loads(line)

    def call(self, op: str, args: dict[str, Any] | None = None, *,
             timeout: float | None = None) -> dict[str, Any]:
        """One request to the extension, its answer as a dict. Events that
        arrive meanwhile are kept in `events`."""
        deadline = time.monotonic() + (self.timeout if timeout is None else timeout)
        with self._lock:
            self.connect()
            assert self._sock is not None
            ident = f"{os.getpid()}-{next(self._ids)}"
            line = json.dumps({"id": ident, "op": op, "args": args or {}}) + "\n"
            try:
                self._sock.sendall(line.encode())
            except OSError as exc:
                self.close()
                raise BrowserError("no_extension", "the browser host went away") from exc
            try:
                while True:
                    message = self._read_wire_line(deadline)
                    if "event" in message:
                        self.events = (self.events + [message])[-50:]
                        continue
                    if message.get("id") == ident:
                        break
            except BrowserError:
                self.close()
                raise
        if message.get("ok"):
            result = message.get("result")
            return result if isinstance(result, dict) else {}
        error = message.get("error") or {}
        raise BrowserError(str(error.get("code", "internal")), str(error.get("message", "")))

    # the ops the tools use
    def ping(self) -> dict[str, Any]:
        return self.call("ping")

    def tabs(self) -> list[dict[str, Any]]:
        return list(self.call("tabs.list").get("tabs", []))

    def activate(self, tab_id: int) -> None:
        self.call("tabs.activate", {"tab_id": tab_id})

    def open(self, url: str, where: str = "new") -> int:
        return int(self.call("tabs.open", {"url": url, "where": where}).get("tab_id", 0))

    def close_tab(self, tab_id: int) -> None:
        self.call("tabs.close", {"tab_id": tab_id})

    def history(self, tab_id: int, direction: str) -> None:
        self.call("tabs.history", {"tab_id": tab_id, "direction": direction})

    def snapshot(self, tab_id: int | None = None, *, max: int = 120,
                 settle_ms: int = 0) -> dict[str, Any]:
        args: dict[str, Any] = {"max": max, "settle_ms": settle_ms}
        if tab_id is not None:
            args["tab_id"] = tab_id
        # the page settles for settle_ms, so the deadline grows with it
        return self.call("page.snapshot", args, timeout=self.timeout + settle_ms / 1000)

    def click(self, snapshot_id: str, element_id: str) -> None:
        self.call("page.click", {"snapshot_id": snapshot_id, "element_id": element_id})

    def type(self, snapshot_id: str, element_id: str, text: str, *, submit: bool = False) -> None:
        self.call("page.type", {"snapshot_id": snapshot_id, "element_id": element_id,
                                "text": text, "submit": submit})

    def scroll(self, direction: str, tab_id: int | None = None) -> dict[str, Any]:
        args: dict[str, Any] = {"direction": direction}
        if tab_id is not None:
            args["tab_id"] = tab_id
        return self.call("page.scroll", args)


# --- the relay Chrome starts --------------------------------------------


# a client that stops reading must not stall the relay or the browser pipe:
# a send blocks at most this long before that client is dropped
SEND_TIMEOUT_S = 1.0


class _Client:
    def __init__(self, conn: socket.socket, send_timeout: float = SEND_TIMEOUT_S) -> None:
        self.conn = conn
        self.lock = threading.Lock()
        self.alive = True
        # SO_SNDTIMEO, not settimeout: a socket timeout would also time out this
        # client's idle reads on the thread that serves it, closing a healthy one
        secs = int(send_timeout)
        conn.setsockopt(socket.SOL_SOCKET, socket.SO_SNDTIMEO,
                        struct.pack("@ll", secs, int((send_timeout - secs) * 1e6)))

    def send(self, message: dict[str, Any]) -> None:
        line = json.dumps(message, separators=(",", ":"), ensure_ascii=False).encode() + b"\n"
        with self.lock:
            if not self.alive:
                return
            try:
                self.conn.sendall(line)
            except OSError:
                self.alive = False


class _Relay:
    """The host's state: one pipe to the extension, any number of clients.

    A client's request id is swapped for one of the host's own before it
    reaches the extension and swapped back on the way out, so two clients can
    never collide; the extension's events go to every client."""

    def __init__(self, stdin: BinaryIO, stdout: BinaryIO) -> None:
        self.stdin = stdin
        self.stdout = stdout
        self.out_lock = threading.Lock()
        self.state_lock = threading.Lock()
        self.hello: dict[str, Any] = {}
        self.said_hello = threading.Event()
        self.closed = threading.Event()
        self.clients: list[_Client] = []
        self.pending: dict[str, tuple[_Client, Any]] = {}
        self.ids = itertools.count(1)

    def read_browser(self) -> None:
        try:
            while True:
                message = read_frame(self.stdin)
                if message is None:
                    break
                self._from_browser(message)
        except (OSError, ValueError):
            pass
        finally:
            self.closed.set()
            self.said_hello.set()

    def _from_browser(self, message: dict[str, Any]) -> None:
        if "hello" in message and isinstance(message["hello"], dict):
            self.hello = message["hello"]
            self.said_hello.set()
            return
        if "event" in message:
            with self.state_lock:
                clients = list(self.clients)
            for client in clients:
                client.send(message)
            return
        hid = message.get("id")
        with self.state_lock:
            waiting = self.pending.pop(hid, None) if isinstance(hid, str) else None
        if waiting is None:
            return
        client, original = waiting
        client.send({**message, "id": original})

    def to_browser(self, message: dict[str, Any]) -> None:
        frame = encode_frame(message)
        with self.out_lock:
            self.stdout.write(frame)
            self.stdout.flush()

    def greet(self, client: _Client) -> None:
        client.send({"hello": {"protocol": 1,
                               "connected": not self.closed.is_set() and bool(self.hello),
                               "extension": str(self.hello.get("extension", "")),
                               "browser": str(self.hello.get("browser", ""))}})

    def serve_client(self, client: _Client) -> None:
        with self.state_lock:
            self.clients.append(client)
        self.greet(client)
        buffered = b""
        try:
            while client.alive:
                chunk = client.conn.recv(65536)
                if not chunk:
                    break
                buffered += chunk
                if len(buffered) > MAX_TO_BROWSER and b"\n" not in buffered:
                    client.send(_error(None, "bad_request", "a request line is too long"))
                    break
                while b"\n" in buffered:
                    line, buffered = buffered.split(b"\n", 1)
                    if line.strip():
                        self._request(client, line)
        except OSError:
            pass
        finally:
            client.alive = False
            with self.state_lock:
                if client in self.clients:
                    self.clients.remove(client)
                for hid in [h for h, (c, _) in self.pending.items() if c is client]:
                    del self.pending[hid]
            with contextlib.suppress(OSError):
                client.conn.close()

    def _request(self, client: _Client, line: bytes) -> None:
        try:
            request = json.loads(line)
        except ValueError:
            client.send(_error(None, "bad_request", "a request must be one line of JSON"))
            return
        if not isinstance(request, dict):
            client.send(_error(None, "bad_request", "a request must be a JSON object"))
            return
        original = request.get("id")
        op = request.get("op")
        args = request.get("args", {})
        if not isinstance(original, (str, int)) or len(str(original)) > 128:
            client.send(_error(original, "bad_request", "a request needs an id"))
            return
        if not isinstance(op, str) or not op or len(op) > 64:
            client.send(_error(original, "bad_request", "a request needs an op"))
            return
        if not isinstance(args, dict):
            client.send(_error(original, "bad_request", "args must be an object"))
            return
        if self.closed.is_set():
            client.send(_error(original, "no_extension", "the browser has gone away"))
            return
        hid = f"h{next(self.ids)}"
        with self.state_lock:
            self.pending[hid] = (client, original)
        try:
            self.to_browser({"id": hid, "op": op, "args": args})
        except FrameTooLarge:
            with self.state_lock:
                self.pending.pop(hid, None)
            client.send(_error(original, "bad_request", "the request is too large for Chrome"))
        except OSError:
            with self.state_lock:
                self.pending.pop(hid, None)
            client.send(_error(original, "no_extension", "the browser has gone away"))

    def close_clients(self) -> None:
        with self.state_lock:
            clients = list(self.clients)
            self.clients.clear()
        for client in clients:
            client.alive = False
            with contextlib.suppress(OSError):
                client.conn.shutdown(socket.SHUT_RDWR)
            with contextlib.suppress(OSError):
                client.conn.close()


def _error(request_id: Any, code: str, message: str) -> dict[str, Any]:
    return {"id": request_id, "ok": False, "error": {"code": code, "message": message}}


def _live(path: Path) -> bool:
    probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    probe.settimeout(1.0)
    try:
        probe.connect(str(path))
        return True
    except OSError:
        return False
    finally:
        probe.close()


def _bind(path: Path) -> socket.socket:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.parent.stat().st_uid == os.getuid():
        os.chmod(path.parent, 0o700)
    with contextlib.suppress(FileNotFoundError):
        path.unlink()
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    previous = os.umask(0o177)
    try:
        server.bind(str(path))
    finally:
        os.umask(previous)
    os.chmod(path, 0o600)
    server.listen(16)
    server.settimeout(0.2)
    return server


def serve_host(stdin: BinaryIO, stdout: BinaryIO, path: Path | None = None) -> int:
    """Relay until Chrome closes the pipe; the first socket slot no live host
    holds. Returns 0 when it served, 1 when it could not."""
    relay = _Relay(stdin, stdout)
    reader = threading.Thread(target=relay.read_browser, name="browser-pipe", daemon=True)
    reader.start()
    relay.said_hello.wait(5.0)
    if relay.closed.is_set() or not relay.hello:
        return 1
    first = Path(path) if path is not None else socket_path()
    first.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # two profiles' hosts can start at once: the lock makes picking a free
    # slot and binding it one step, so neither unlinks the other's socket
    with open(first.parent / "browser.lock", "a+") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        try:
            free = [slot for slot in slot_paths(first)
                    if not (slot.exists() and _live(slot))]
            if not free:
                return 1
            path = free[0]
            server = _bind(path)
        finally:
            fcntl.flock(held, fcntl.LOCK_UN)
    try:
        while not relay.closed.is_set():
            try:
                conn, _ = server.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            conn.settimeout(None)
            client = _Client(conn)
            threading.Thread(target=relay.serve_client, args=(client,),
                             name="browser-client", daemon=True).start()
    finally:
        server.close()
        with contextlib.suppress(FileNotFoundError):
            path.unlink()
        relay.close_clients()
    return 0


# --- install: tell Chrome where the host is ------------------------------


class InstallError(Exception):
    """Nothing to install into, or a name that is not a browser this knows."""


@dataclass(frozen=True)
class Installed:
    launcher: Path
    manifests: tuple[Path, ...]


@dataclass(frozen=True)
class Status:
    installed: tuple[str, ...]
    launcher: Path | None
    extension: str = ""
    browser: str = ""
    connected: int = 0  # how many profiles have the extension connected


def _manifest_path(home: Path, browser: str) -> Path:
    return home / BROWSERS[browser] / "NativeMessagingHosts" / f"{HOST_NAME}.json"


def install(*, home: Path | None = None, browsers: tuple[str, ...] = (),
            python: str | None = None,
            extension_ids: tuple[str, ...] = (EXTENSION_ID,)) -> Installed:
    """Write the launcher and one manifest per browser.

    Chrome finds a native host through a manifest named after it in the
    browser's NativeMessagingHosts directory. The manifest's path must be an
    absolute executable with no arguments, while Chrome passes the extension's
    origin as the first argument, so it points at a two-line launcher that runs
    `hypranium browser-host` with the Python that did the installing.
    """
    home = home or Path.home()
    unknown = [b for b in browsers if b not in BROWSERS]
    if unknown:
        raise InstallError(f"unknown browser {unknown[0]!r}; known: {', '.join(BROWSERS)}")
    targets = browsers or tuple(b for b, rel in BROWSERS.items() if (home / rel).is_dir())
    if not targets:
        raise InstallError(
            "no Chromium browser found in your home directory; name one with --browser"
        )
    launcher = home / LAUNCHER
    launcher.parent.mkdir(parents=True, exist_ok=True)
    interpreter = python or sys.executable
    launcher.write_text(f'#!/bin/sh\nexec "{interpreter}" -m hypranium browser-host "$@"\n')
    launcher.chmod(0o755)
    manifest = {
        "name": HOST_NAME,
        "description": "hypranium: lets local programs drive this browser",
        "path": str(launcher),
        "type": "stdio",
        "allowed_origins": [f"chrome-extension://{ident}/" for ident in extension_ids],
    }
    written: list[Path] = []
    for browser in targets:
        path = _manifest_path(home, browser)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(manifest, indent=2) + "\n")
        path.chmod(0o644)
        written.append(path)
    return Installed(launcher, tuple(written))


def uninstall(*, home: Path | None = None) -> list[Path]:
    home = home or Path.home()
    removed: list[Path] = []
    for browser in BROWSERS:
        path = _manifest_path(home, browser)
        if path.exists():
            path.unlink()
            removed.append(path)
    launcher = home / LAUNCHER
    if launcher.exists():
        launcher.unlink()
        removed.append(launcher)
    return removed


def registered(*, home: Path | None = None) -> bool:
    """Whether the host is registered with any browser: a file check, cheap
    enough to decide at startup whether to offer the browser tools."""
    home = home or Path.home()
    return any(_manifest_path(home, b).exists() for b in BROWSERS)


def status(*, home: Path | None = None, sock: Path | None = None) -> Status:
    home = home or Path.home()
    installed = tuple(b for b in BROWSERS if _manifest_path(home, b).exists())
    launcher = home / LAUNCHER
    extension = browser = ""
    connected = 0
    for path in socket_paths(sock):
        try:
            with BrowserClient(path, timeout=1.0) as client:
                extension = extension or str(client.hello.get("extension", ""))
                browser = browser or str(client.hello.get("browser", ""))
                connected += 1
        except (BrowserUnavailable, BrowserError, OSError, ValueError):
            # a host that is half-dead is a status line, not a crash
            continue
    return Status(installed, launcher if launcher.exists() else None, extension, browser,
                  connected)


def describe(found: Status) -> tuple[bool, str]:
    """One line for the doctor. The bridge is optional, so it never fails the report."""
    if not found.installed:
        return True, "not installed (optional): hypranium browser install"
    where = ", ".join(found.installed)
    if found.extension:
        profiles = f", {found.connected} profiles" if found.connected > 1 else ""
        return True, (f"connected: hypruse-browser {found.extension} in {found.browser} "
                      f"({where}{profiles})")
    return True, f"installed for {where}; no extension connected (is the browser running?)"


# --- the CLI ------------------------------------------------------------


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="hypranium browser")
    sub = parser.add_subparsers(dest="action", required=True)
    add = sub.add_parser("install", help="register the native host with Chromium browsers")
    add.add_argument("--browser", action="append", choices=sorted(BROWSERS), default=[])
    add.add_argument("--extension-id", action="append", default=[],
                     help="allow another extension ID as well (a development build)")
    sub.add_parser("uninstall", help="remove the native host registration")
    sub.add_parser("status", help="where it is installed, and whether a browser is connected")
    args = parser.parse_args(argv)
    if args.action == "install":
        try:
            done = install(browsers=tuple(args.browser),
                           extension_ids=(EXTENSION_ID, *args.extension_id))
        except InstallError as exc:
            print(f"hypranium browser: {exc}", file=sys.stderr)
            return 1
        print(f"launcher: {done.launcher}")
        for path in done.manifests:
            print(f"manifest: {path}")
        print("Load the hypruse-browser extension, then check with: hypranium browser status")
        return 0
    if args.action == "uninstall":
        for path in uninstall():
            print(f"removed: {path}")
        return 0
    _ok, line = describe(status())
    print(line)
    return 0


def host_main() -> int:
    """`hypranium browser-host`: what Chrome's manifest starts. Nothing but
    frames may reach stdout, so diagnostics stay in serve_host's silence."""
    return serve_host(sys.stdin.buffer, sys.stdout.buffer)
