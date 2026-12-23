"""The browser bridge: native messaging frames, the relay, the client and the
installer.

Nothing here starts a browser. The extension's side of the pipe is played by
the test, which is exactly what Chrome gives the host: a stdin to read frames
from and a stdout to write them to.
"""

from __future__ import annotations

import io
import json
import os
import socket
import stat
import struct
import threading
import time
from pathlib import Path

import pytest

from hypranium import browser
from hypranium.browser import BrowserClient, BrowserError, BrowserUnavailable

# --- framing -------------------------------------------------------------------


def test_a_frame_is_a_little_endian_length_then_json():
    raw = browser.encode_frame({"hello": {"protocol": 1}})
    (length,) = struct.unpack("<I", raw[:4])
    assert length == len(raw) - 4
    assert json.loads(raw[4:]) == {"hello": {"protocol": 1}}


def test_frames_read_back_one_at_a_time_and_end_cleanly():
    stream = io.BytesIO(browser.encode_frame({"a": 1}) + browser.encode_frame({"b": 2}))
    assert browser.read_frame(stream) == {"a": 1}
    assert browser.read_frame(stream) == {"b": 2}
    assert browser.read_frame(stream) is None


def test_a_frame_cut_short_is_the_end_of_the_stream():
    raw = browser.encode_frame({"a": 1})
    assert browser.read_frame(io.BytesIO(raw[:-2])) is None
    assert browser.read_frame(io.BytesIO(raw[:2])) is None


def test_a_frame_over_the_browser_limit_is_refused_before_it_is_sent():
    with pytest.raises(browser.FrameTooLarge):
        browser.encode_frame({"x": "a" * (browser.MAX_TO_BROWSER + 1)})


def test_a_frame_that_claims_to_be_enormous_is_not_read():
    with pytest.raises(browser.FrameTooLarge):
        browser.read_frame(io.BytesIO(struct.pack("<I", browser.MAX_FROM_BROWSER + 1)))


# --- the relay -----------------------------------------------------------------


ANSWERS = {
    "tabs.list": {"tabs": [{"id": 7, "title": "Inbox", "url": "https://x", "active": True}]},
    "tabs.open": {"tab_id": 8},
    "page.snapshot": {"snapshot_id": "sn1", "tab_id": 7, "elements": [{"id": "e1"}]},
    "page.scroll": {"scroll_y": 10, "scroll_height": 100},
}


class Extension:
    """The browser side of the host's stdin and stdout."""

    def __init__(self) -> None:
        to_host_r, self._to_host = os.pipe()
        self._from_host, from_host_w = os.pipe()
        self.host_stdin = os.fdopen(to_host_r, "rb", buffering=0)
        self.host_stdout = os.fdopen(from_host_w, "wb", buffering=0)
        self._reader = os.fdopen(self._from_host, "rb", buffering=0)
        self.received: list[dict] = []
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def send(self, message: dict) -> None:
        os.write(self._to_host, browser.encode_frame(message))

    def hello(self) -> None:
        self.send({"hello": {"protocol": 1, "extension": "0.1.0", "browser": "Chrome/151"}})

    def close(self) -> None:
        if self._to_host >= 0:
            os.close(self._to_host)
            self._to_host = -1

    def _serve(self) -> None:
        while True:
            try:
                message = browser.read_frame(self._reader)
            except (OSError, ValueError):
                return
            if message is None:
                return
            with self._lock:
                self.received.append(message)
            if "id" in message:
                if message.get("op") == "fail.op":
                    self.send({"id": message["id"], "ok": False,
                               "error": {"code": "refused", "message": "a password field"}})
                    continue
                result = ANSWERS.get(message.get("op"), {"echo": message.get("op")})
                self.send({"id": message["id"], "ok": True, "result": result})


def _until(condition, seconds: float = 5.0) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "the condition never became true"
        time.sleep(0.01)


@pytest.fixture
def relay(tmp_path):
    ext = Extension()
    path = tmp_path / "run" / "hypranium" / "browser.sock"
    done = threading.Event()

    def run() -> None:
        browser.serve_host(ext.host_stdin, ext.host_stdout, path)
        done.set()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    ext.hello()
    _until(path.exists)
    yield ext, path, done
    ext.close()
    done.wait(5)


def _line_client(path: Path) -> tuple[socket.socket, io.BufferedReader]:
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.connect(str(path))
    s.settimeout(5)
    return s, s.makefile("rb")


def _send(s: socket.socket, message: dict) -> None:
    s.sendall(json.dumps(message).encode() + b"\n")


def _recv(reader) -> dict:
    return json.loads(reader.readline())


def test_a_client_is_greeted_with_what_is_on_the_other_end(relay):
    _ext, path, _ = relay
    s, reader = _line_client(path)
    hello = _recv(reader)["hello"]
    assert hello["protocol"] == 1
    assert hello["connected"] is True
    assert hello["extension"] == "0.1.0"
    s.close()


def test_a_request_comes_back_under_the_id_the_client_chose(relay):
    ext, path, _ = relay
    s, reader = _line_client(path)
    _recv(reader)
    _send(s, {"id": "mine-1", "op": "tabs.list", "args": {}})
    reply = _recv(reader)
    assert reply == {"id": "mine-1", "ok": True,
                     "result": {"tabs": ANSWERS["tabs.list"]["tabs"]}}
    # the extension saw the host's own id, never the client's
    assert ext.received[-1]["id"] != "mine-1"
    s.close()


def test_two_clients_using_the_same_id_never_get_each_others_answer(relay):
    _ext, path, _ = relay
    a, ra = _line_client(path)
    b, rb = _line_client(path)
    _recv(ra), _recv(rb)
    _send(a, {"id": "1", "op": "from-a"})
    _send(b, {"id": "1", "op": "from-b"})
    got = {_recv(ra)["result"]["echo"], _recv(rb)["result"]["echo"]}
    assert got == {"from-a", "from-b"}  # same client id, each its own answer
    a.close()
    b.close()


def test_an_event_from_the_extension_reaches_every_client(relay):
    ext, path, _ = relay
    a, ra = _line_client(path)
    b, rb = _line_client(path)
    _recv(ra), _recv(rb)
    ext.send({"event": "tabs.changed", "data": {"reason": "activated", "tab_id": 3}})
    assert _recv(ra)["event"] == "tabs.changed"
    assert _recv(rb)["data"]["tab_id"] == 3
    a.close()
    b.close()


def test_a_request_that_is_not_one_is_answered_as_a_bad_request(relay):
    _ext, path, _ = relay
    s, reader = _line_client(path)
    _recv(reader)
    s.sendall(b"not json\n")
    assert _recv(reader)["error"]["code"] == "bad_request"
    _send(s, {"id": "2"})  # no op
    reply = _recv(reader)
    assert reply["id"] == "2" and reply["error"]["code"] == "bad_request"
    s.close()


def test_the_socket_is_the_owners_alone(relay):
    _ext, path, _ = relay
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700


def test_the_host_leaves_when_the_browser_closes_the_pipe(relay):
    ext, path, done = relay
    ext.close()
    assert done.wait(5)
    assert not path.exists()


def test_a_second_profiles_host_takes_the_next_socket_and_leaves_the_first(relay, tmp_path):
    """Each Chrome profile with the extension starts its own host and sees only
    its own windows, so a second one serves beside the first."""
    _ext, path, _ = relay
    other = Extension()
    done = threading.Event()
    threading.Thread(
        target=lambda: (browser.serve_host(other.host_stdin, other.host_stdout, path),
                        done.set()),
        daemon=True,
    ).start()
    other.hello()
    second = path.with_name("browser-2.sock")
    _until(second.exists)
    assert browser.socket_paths(path) == [path, second]
    for held in (path, second):
        s, reader = _line_client(held)
        assert _recv(reader)["hello"]["connected"] is True
        s.close()
    other.close()
    assert done.wait(5)
    assert browser.socket_paths(path) == [path]


# --- the client ----------------------------------------------------------------


def test_the_client_speaks_the_extensions_ops(relay):
    _ext, path, _ = relay
    with BrowserClient(path) as client:
        assert client.hello["extension"] == "0.1.0"
        assert client.tabs() == ANSWERS["tabs.list"]["tabs"]
        assert client.open("https://x") == 8
        snap = client.snapshot(7)
        assert snap["snapshot_id"] == "sn1"
        client.click("sn1", "e1")  # no answer to check: it must not raise
        assert client.scroll("down") == {"scroll_y": 10, "scroll_height": 100}


def test_the_client_says_when_no_host_is_listening(tmp_path):
    with pytest.raises(BrowserUnavailable, match="no browser host"):
        BrowserClient(tmp_path / "absent.sock").connect()


def test_an_extension_error_is_raised_with_its_code(relay):
    _ext, path, _ = relay
    with BrowserClient(path) as client, pytest.raises(BrowserError) as caught:
        client.call("fail.op")
    assert caught.value.code == "refused"


def test_the_servers_reading_of_bridge_errors():
    from hypranium import server as srv
    from hypranium import trust

    with pytest.raises(ValueError, match="page changed"):
        srv._browser_failed(browser.BrowserError("stale_snapshot", "the page moved"))
    with pytest.raises(trust.TrustError, match="password"):
        srv._browser_failed(browser.BrowserError("refused", "a password field"))


# --- the installer ------------------------------------------------------------


def test_install_writes_a_launcher_and_one_manifest_per_browser(tmp_path):
    home = tmp_path / "home"
    (home / ".config/chromium").mkdir(parents=True)
    (home / ".config/google-chrome").mkdir(parents=True)
    done = browser.install(home=home)
    assert done.launcher == home / browser.LAUNCHER
    assert "browser-host" in done.launcher.read_text()
    assert len(done.manifests) == 2
    manifest = json.loads(done.manifests[0].read_text())
    assert manifest["name"] == browser.HOST_NAME
    assert manifest["path"] == str(done.launcher)
    assert manifest["allowed_origins"] == [f"chrome-extension://{browser.EXTENSION_ID}/"]
    assert browser.registered(home=home)


def test_uninstall_removes_what_install_wrote(tmp_path):
    home = tmp_path / "home"
    (home / ".config/chromium").mkdir(parents=True)
    browser.install(home=home)
    removed = browser.uninstall(home=home)
    assert len(removed) == 2
    assert not browser.registered(home=home)


def test_install_refuses_a_browser_it_does_not_know(tmp_path):
    with pytest.raises(browser.InstallError, match="unknown browser"):
        browser.install(home=tmp_path, browsers=("netscape",))


def test_install_refuses_when_no_browser_has_run(tmp_path):
    with pytest.raises(browser.InstallError, match="no Chromium browser"):
        browser.install(home=tmp_path)


def test_status_without_sockets_reports_what_is_installed(tmp_path):
    home = tmp_path / "home"
    (home / ".config/chromium").mkdir(parents=True)
    browser.install(home=home)
    found = browser.status(home=home, sock=tmp_path / "absent.sock")
    assert found.installed == ("chromium",)
    assert found.connected == 0
    ok, line = browser.describe(found)
    assert ok and "chromium" in line and "no extension connected" in line


def test_the_host_gives_up_when_no_extension_says_hello(tmp_path):
    # empty stdin: the pipe ends at once, so no browser ever connects
    assert browser.serve_host(io.BytesIO(), io.BytesIO(), tmp_path / "b.sock") == 1
    assert not (tmp_path / "b.sock").exists()


# --- the browser_act tool ------------------------------------------------------


class FakeClient:
    def __init__(self, tabs=None, snap=None):
        self.hello = {"extension": "0.4.0"}
        self._tabs = tabs or [{"id": 7, "title": "Inbox", "url": "https://mail", "active": True,
                               "window_id": 1}]
        self._snap = snap or {"snapshot_id": "sn1", "tab_id": 7, "title": "Inbox",
                              "url": "https://mail", "headings": "",
                              "elements": [{"id": "e1", "kind": "button", "name": "Send"}],
                              "viewport": {"scroll_y": 0, "scroll_height": 100}}
        self.calls = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def tabs(self):
        return self._tabs

    def snapshot(self, tab=None, *, max=120, settle_ms=0):
        self.calls.append(("snapshot", tab))
        return self._snap

    def click(self, snapshot, element):
        self.calls.append(("click", snapshot, element))

    def type(self, snapshot, element, text, *, submit=False):
        self.calls.append(("type", snapshot, element, text, submit))

    def scroll(self, direction, tab=None):
        self.calls.append(("scroll", direction))
        return {"scroll_y": 10, "scroll_height": 100}

    def open(self, url, where="new"):
        self.calls.append(("open", url))
        return 8

    def activate(self, tab):
        self.calls.append(("activate", tab))

    def close_tab(self, tab):
        self.calls.append(("close", tab))

    def history(self, tab, direction):
        self.calls.append((direction, tab))


@pytest.fixture(autouse=True)
def no_remembered_snapshots(monkeypatch):
    from hypranium import server as srv

    monkeypatch.setattr(srv, "_browser_snaps", {})


@pytest.fixture
def fake_browser(monkeypatch):
    from hypranium import server as srv

    client = FakeClient()
    monkeypatch.setattr(srv, "_browser_client", lambda profile: client)
    return client


def test_tabs_lists_what_the_extension_sends(fake_browser):
    from hypranium import server as srv

    assert srv.browser_act("tabs") == [
        {"id": 7, "title": "Inbox", "url": "https://mail", "active": True, "window_id": 1}]


def test_a_snapshot_is_readable_and_a_click_can_use_its_element(fake_browser):
    from hypranium import server as srv

    view = srv.browser_act("snapshot")
    assert view["snapshot"] == "sn1" and view["elements"][0]["name"] == "Send"
    srv.browser_act("click", element="e1")  # no snapshot given: the latest of the tab
    assert fake_browser.calls[-1] == ("click", "sn1", "e1")


def test_open_activate_and_scroll_reach_the_extension(fake_browser):
    from hypranium import server as srv

    assert "opened tab 8" in srv.browser_act("open", url="https://x")
    assert "brought tab 7" in srv.browser_act("activate", tab=7)
    assert "now at 10 of 100" in srv.browser_act("scroll", direction="down")


def test_browser_act_refuses_a_click_with_nothing_to_act_on(fake_browser):
    from hypranium import server as srv

    with pytest.raises(ValueError, match="no snapshot"):
        srv.browser_act("click", element="e1")


def test_browser_act_needs_the_element(fake_browser):
    from hypranium import server as srv

    with pytest.raises(ValueError, match="needs `element`"):
        srv.browser_act("click")


def test_no_connected_browser_says_how_to_connect_one(monkeypatch, tmp_path):
    from hypranium import server as srv

    monkeypatch.setenv("HYPRANIUM_BROWSER_DIR", str(tmp_path))  # no socket there
    with pytest.raises(ValueError, match="no browser is connected"):
        srv.browser_act("tabs")


def test_background_guarantee_refuses_acting_on_the_humans_tab(monkeypatch):
    from hypranium import server as srv
    from hypranium import trust

    monkeypatch.setenv("HYPRANIUM_BACKGROUND", "1")
    monkeypatch.setattr(srv, "_browser_client",
                        lambda profile: pytest.fail("the browser was touched"))
    with pytest.raises(trust.TrustError, match="GUARANTEED"):
        srv.browser_act("click", element="e1", snapshot="sn1")


def test_browser_act_dry_run_plans_without_touching_the_browser(monkeypatch):
    from hypranium import journal
    from hypranium import server as srv

    monkeypatch.setattr(journal, "dry_run", lambda: True)
    monkeypatch.setattr(srv.browser, "socket_paths", lambda: ["/tmp/browser.sock"])
    monkeypatch.setattr(srv, "_browser_client",
                        lambda profile: pytest.fail("the browser was touched in a dry run"))
    out = srv.browser_act("click", element="e1", snapshot="sn1")
    assert out.startswith("DRY RUN") and "click e1" in out


# --- the browser_eval tool ----------------------------------------------------


def test_browser_eval_returns_the_action_result(monkeypatch):
    from hypranium import server as srv

    monkeypatch.setattr(srv.cdp, "run",
                        lambda action, port, **kw: {"action": action, "value": 1})
    assert srv.browser_eval("evaluate", 9222, expression="1") == {
        "action": "evaluate", "value": 1}


def test_browser_eval_packages_a_screenshot(monkeypatch, tmp_path):
    from hypranium import server as srv

    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("HYPRANIUM_SCREENSHOT_MODE", "file")
    monkeypatch.setattr(srv.cdp, "run", lambda action, port, **kw: {
        "action": action, "target": {"id": "p1"}, "png": b"\x89PNG\r\n\x1a\nfake",
        "bytes": 12})
    out = srv.browser_eval("screenshot", 9222)
    meta = json.loads(out[-1].text)
    assert meta["target"] == "browser" and meta["format"] == "png"
    assert meta["page"] == {"id": "p1"} and meta["bytes"] == 12
    assert len(list(tmp_path.glob("hypranium/shot-*.png"))) == 1


# --- deadlines, paths and the remaining guards ----------------------------------


def test_the_socket_lives_in_the_host_runtime_dir(monkeypatch, tmp_path):
    # a nested session replaces XDG_RUNTIME_DIR; the human's Chrome is still
    # found where the host keeps its runtime files
    monkeypatch.delenv("HYPRANIUM_BROWSER_DIR", raising=False)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    assert browser.socket_path() == tmp_path / "hypranium" / "browser.sock"


def test_a_snapshot_extends_its_deadline_by_the_settle_time(monkeypatch):
    client = BrowserClient("/nonexistent")
    seen = {}

    def call(op, args=None, timeout=None):
        seen.update(op=op, timeout=timeout)
        return {}

    monkeypatch.setattr(client, "call", call)
    client.snapshot(settle_ms=2000)
    assert seen == {"op": "page.snapshot", "timeout": client.timeout + 2.0}


def test_a_call_is_bounded_as_a_whole(tmp_path):
    # a host that trickles one byte at a time: a per-recv timeout would never
    # fire, the call's own deadline must
    path = tmp_path / "trickle.sock"
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(path))
    server.listen(1)
    stop = threading.Event()

    def serve():
        conn, _ = server.accept()
        with conn:
            conn.sendall(b'{"hello": {}}\n')
            conn.recv(4096)
            while not stop.is_set():
                try:
                    conn.sendall(b" ")
                except OSError:
                    return
                time.sleep(0.03)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    client = BrowserClient(path, timeout=5.0)
    try:
        started = time.monotonic()
        with pytest.raises(BrowserError, match="timeout"):
            client.call("ping", timeout=0.2)
        assert time.monotonic() - started < 2
    finally:
        stop.set()
        client.close()
        server.close()


def test_confinement_refuses_browser_actions(fake_browser, monkeypatch):
    from hypranium import server as srv
    from hypranium import trust

    monkeypatch.setenv("HYPRANIUM_CONFINE", "class:kitty")
    assert srv.browser_act("tabs")  # reads are allowed under confinement
    with pytest.raises(trust.TrustError, match="cannot be held to a window scope"):
        srv.browser_act("activate", tab=7)


def test_browser_eval_refuses_acting_under_confinement(monkeypatch):
    from hypranium import server as srv
    from hypranium import trust

    monkeypatch.setenv("HYPRANIUM_CONFINE", "class:kitty")
    monkeypatch.setattr(srv.cdp, "run", lambda action, port, **k: {"action": action})
    assert srv.browser_eval("targets", 9222) == {"action": "targets"}
    with pytest.raises(trust.TrustError, match="cannot be held to a window scope"):
        srv.browser_eval("navigate", 9222, url="https://x")


def test_activate_reports_the_focus_it_took(fake_browser, monkeypatch):
    from hypranium import server as srv

    order = []

    def read():
        order.append("read")
        return [("0xold", 1, None), ("0xbrowser", 1, None)][order.count("read") - 1]

    monkeypatch.setattr(srv, "_seat_now", read)
    monkeypatch.setattr(srv.time, "sleep", lambda s: order.append("settle"))
    monkeypatch.setattr(srv.trust, "remember_seat", lambda: None)
    out = srv.browser_act("activate", tab=7)
    assert "the human's focus moved to 0xbrowser on workspace 1" in out
    assert "WARNING" not in out
    # the change is read only after it has had time to be applied
    assert order == ["read", "settle", "read"]


def test_activate_says_nothing_extra_when_the_focus_stayed(fake_browser, monkeypatch):
    from hypranium import server as srv

    monkeypatch.setattr(srv, "_seat_now", lambda: ("0xbrowser", 1, None))
    monkeypatch.setattr(srv.trust, "remember_seat", lambda: None)
    assert srv.browser_act("activate", tab=7) == (
        "brought tab 7 ('Inbox') forward and focused its window")


def test_open_refuses_a_url_the_extension_would(fake_browser):
    from hypranium import server as srv

    with pytest.raises(ValueError, match="http"):
        srv.browser_act("open", url="javascript:alert(1)")


def test_browser_eval_refuses_acting_under_the_background_guarantee(monkeypatch):
    from hypranium import server as srv
    from hypranium import trust

    monkeypatch.setenv("HYPRANIUM_BACKGROUND", "1")
    monkeypatch.setattr(srv.cdp, "run", lambda *a, **k: pytest.fail("CDP was spoken to"))
    with pytest.raises(trust.TrustError, match="GUARANTEED"):
        srv.browser_eval("evaluate", 9222, expression="1")


def test_browser_eval_refuses_while_the_session_is_locked(monkeypatch):
    from hypranium import server as srv
    from hypranium import trust

    monkeypatch.setattr(srv.trust, "session_locked", lambda: "swaylock")
    with pytest.raises(trust.TrustError, match="locked"):
        srv.browser_eval("evaluate", 9222, expression="1")


def test_a_click_rearms_the_strict_seat_baseline(fake_browser, monkeypatch):
    from hypranium import server as srv

    rearmed = []
    monkeypatch.setattr(srv.trust, "remember_seat", lambda: rearmed.append(True))
    srv.browser_act("click", element="e1", snapshot="sn1")
    assert rearmed == [True]


def test_read_only_refuses_the_browser_tools_acting_actions(fake_browser, monkeypatch):
    from hypranium import server as srv
    from hypranium import trust

    monkeypatch.setattr(srv, "READONLY", True)
    with pytest.raises(trust.TrustError, match="read-only mode"):
        srv.browser_act("click", element="e1", snapshot="sn1")
    with pytest.raises(trust.TrustError, match="read-only mode"):
        srv.browser_eval("navigate", 9222, url="https://x")
    assert srv.browser_act("tabs")  # reading is what read-only mode is for


def test_a_host_that_says_something_unreadable_is_unavailable(tmp_path):
    path = tmp_path / "bad.sock"
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(path))
    server.listen(1)

    def serve():
        conn, _ = server.accept()
        with conn:
            conn.sendall(b"not json\n")

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        with pytest.raises(BrowserUnavailable, match="did not say hello"):
            BrowserClient(path).connect()
    finally:
        server.close()
        thread.join(5)


def test_hosts_starting_together_take_distinct_slots(tmp_path):
    # one host per Chrome profile can start at the same moment: the slot lock
    # keeps each on its own socket
    base = tmp_path / "run" / "browser.sock"
    extensions = [Extension() for _ in range(3)]
    done = [threading.Event() for _ in extensions]
    for ext, finished in zip(extensions, done, strict=True):
        threading.Thread(
            target=lambda e=ext, d=finished: (browser.serve_host(e.host_stdin, e.host_stdout,
                                                                base), d.set()),
            daemon=True).start()
    for ext in extensions:
        ext.hello()
    _until(lambda: len(browser.socket_paths(base)) == 3)
    assert browser.socket_paths(base) == [
        base, base.with_name("browser-2.sock"), base.with_name("browser-3.sock")]
    for ext in extensions:
        ext.close()
    for finished in done:
        assert finished.wait(5)


# --- the relay, status and the tool lock -----------------------------------------


def test_a_client_that_stops_reading_cannot_stall_the_relay():
    # nobody reads `other`: a send must give up on its own timeout instead of
    # blocking the thread that reads the browser pipe
    host, other = socket.socketpair()
    client = browser._Client(host, send_timeout=0.1)
    big = {"event": "x", "data": "y" * 65536}
    started = time.monotonic()
    for _ in range(100):
        client.send(big)
        if not client.alive:
            break
    assert time.monotonic() - started < 2
    assert not client.alive
    other.close()
    host.close()


def test_status_survives_a_host_that_says_garbage(tmp_path):
    path = tmp_path / "browser.sock"
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(path))
    server.listen(1)

    def serve():
        conn, _ = server.accept()
        with conn:
            conn.sendall(b"not json\n")

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        found = browser.status(home=tmp_path, sock=path)
        assert found.connected == 0 and found.extension == ""
    finally:
        server.close()
        thread.join(5)


def test_a_console_listen_lets_other_calls_run(monkeypatch):
    from hypranium import server as srv

    wrapped = srv._one_at_a_time(srv.browser_eval, yields=True, name="browser_eval")
    got: list[bool] = []

    def try_lock():
        if srv._TOOL_LOCK.acquire(timeout=0.3):
            got.append(True)
            srv._TOOL_LOCK.release()

    def fake_run(action, port, **kw):
        t = threading.Thread(target=try_lock)
        t.start()
        t.join(2)
        return {}

    monkeypatch.setattr(srv.cdp, "run", fake_run)
    wrapped("console", 9222)
    assert got == [True]  # the listen released the tool lock
    got.clear()
    wrapped("evaluate", 9222, expression="1")  # a quick action keeps it
    assert got == []
