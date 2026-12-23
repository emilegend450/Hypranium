"""browser_eval's CDP client: the websocket framing on the stdlib, target
discovery, and each action against a fake DevTools endpoint.

No browser is needed: the websocket tests run a real socket that speaks
RFC 6455 back, and the action tests fake the session.
"""

from __future__ import annotations

import base64
import contextlib
import os
import socket
import threading
import time

import pytest

from hypranium import cdp


def _deadline(seconds: float = 5.0) -> float:
    return time.monotonic() + seconds


def _recv_exact(conn: socket.socket, n: int) -> bytes:
    out = b""
    while len(out) < n:
        chunk = conn.recv(n - len(out))
        if not chunk:
            raise ConnectionError("closed")
        out += chunk
    return out


def _read_frame(conn: socket.socket) -> tuple[int, bytes]:
    b0, b1 = _recv_exact(conn, 2)
    opcode = b0 & 0x0F
    n = b1 & 0x7F
    if n == 126:
        n = int.from_bytes(_recv_exact(conn, 2), "big")
    elif n == 127:
        n = int.from_bytes(_recv_exact(conn, 8), "big")
    key = _recv_exact(conn, 4) if b1 & 0x80 else b""
    payload = _recv_exact(conn, n)
    return opcode, cdp._mask(payload, key) if key else payload


def _send_frame(conn: socket.socket, opcode: int, payload: bytes, fin: bool = True) -> None:
    header = bytearray([(0x80 if fin else 0) | opcode])
    n = len(payload)
    if n < 126:
        header.append(n)
    elif n < 1 << 16:
        header.append(126)
        header += n.to_bytes(2, "big")
    else:
        header.append(127)
        header += n.to_bytes(8, "big")
    conn.sendall(bytes(header) + payload)


def _handshake(conn: socket.socket, accept_ok: bool = True, status: str = "101",
               upgrade: str = "websocket", connection: str = "Upgrade") -> None:
    request = b""
    while b"\r\n\r\n" not in request:
        request += conn.recv(4096)
    key = ""
    for line in request.decode("latin-1").split("\r\n"):
        if line.lower().startswith("sec-websocket-key:"):
            key = line.split(":", 1)[1].strip()
    import hashlib

    accept = base64.b64encode(
        hashlib.sha1((key + cdp._WS_GUID).encode()).digest()).decode()
    if not accept_ok:
        accept = "wrong"
    head = f"HTTP/1.1 {status} Switching Protocols\r\n"
    if upgrade:
        head += f"Upgrade: {upgrade}\r\n"
    if connection:
        head += f"Connection: {connection}\r\n"
    conn.sendall((head + f"Sec-WebSocket-Accept: {accept}\r\n\r\n").encode())


@contextlib.contextmanager
def _endpoint(play):
    """A loopback server playing one websocket exchange in a thread."""
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]

    def serve():
        with contextlib.suppress(Exception):
            conn, _ = server.accept()
            try:
                play(conn)
            finally:
                conn.close()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        yield port
    finally:
        server.close()
        thread.join(5)


# --- the websocket ------------------------------------------------------------


def test_the_mask_is_its_own_inverse():
    data, key = b"hello there", b"\x01\x02\x03\x04"
    assert cdp._mask(cdp._mask(data, key), key) == data


def test_the_mask_matches_rfc_6455s_known_answer():
    # RFC 6455 section 5.7: "Hello" masked with 0x37fa213d is 0x7f9f4d5158.
    # The involution test above passes for any deterministic XOR stream; this
    # one pins the actual mask.
    assert cdp._mask(b"Hello", bytes.fromhex("37fa213d")) == bytes.fromhex("7f9f4d5158")


def test_the_handshake_and_a_text_round_trip():
    def play(conn):
        _handshake(conn)
        opcode, payload = _read_frame(conn)
        assert (opcode, payload) == (0x1, b'{"id":1}')
        _send_frame(conn, 0x1, b'{"id":1,"result":{"ok":true}}')

    with _endpoint(play) as port:
        ws = cdp.WebSocket("127.0.0.1", port, "/devtools/page/x", _deadline())
        try:
            ws.send_text('{"id":1}')
            assert ws.recv_message() == '{"id":1,"result":{"ok":true}}'
        finally:
            ws.close()


def test_a_fragmented_message_is_joined():
    def play(conn):
        _handshake(conn)
        _send_frame(conn, 0x1, b"he", fin=False)
        _send_frame(conn, 0x0, b"ll", fin=False)
        _send_frame(conn, 0x0, b"o")

    with _endpoint(play) as port:
        ws = cdp.WebSocket("127.0.0.1", port, "/", _deadline())
        try:
            assert ws.recv_message() == "hello"
        finally:
            ws.close()


def test_a_ping_is_answered_and_reading_goes_on():
    def play(conn):
        _handshake(conn)
        _send_frame(conn, 0x9, b"beat")
        opcode, payload = _read_frame(conn)
        assert (opcode, payload) == (0xA, b"beat")
        _send_frame(conn, 0x1, b"after")

    with _endpoint(play) as port:
        ws = cdp.WebSocket("127.0.0.1", port, "/", _deadline())
        try:
            assert ws.recv_message() == "after"
        finally:
            ws.close()


def test_a_wrong_accept_key_is_refused():
    def play(conn):
        _handshake(conn, accept_ok=False)

    with _endpoint(play) as port, pytest.raises(cdp._Closed, match="Sec-WebSocket-Accept"):
        cdp.WebSocket("127.0.0.1", port, "/", _deadline())


def test_a_refused_upgrade_is_refused():
    def play(conn):
        _handshake(conn, status="400 Bad Request")

    with _endpoint(play) as port, pytest.raises(cdp._Closed, match="handshake refused"):
        cdp.WebSocket("127.0.0.1", port, "/", _deadline())


def test_a_handshake_without_the_upgrade_headers_is_refused():
    for upgrade, connection in (("", "Upgrade"), ("websocket", "")):
        def play(conn, upgrade=upgrade, connection=connection):
            _handshake(conn, upgrade=upgrade, connection=connection)

        with _endpoint(play) as port, pytest.raises(cdp._Closed, match="handshake answered"):
            cdp.WebSocket("127.0.0.1", port, "/", _deadline())


def test_a_masked_server_frame_is_refused():
    def play(conn):
        _handshake(conn)
        key = b"\x01\x02\x03\x04"
        payload = cdp._mask(b"hi", key)
        conn.sendall(bytes([0x81, 0x80 | len(payload)]) + key + payload)

    with _endpoint(play) as port:
        ws = cdp.WebSocket("127.0.0.1", port, "/", _deadline())
        try:
            with pytest.raises(cdp._Closed, match="masked"):
                ws.recv_message()
        finally:
            ws.close()


def test_a_frame_with_reserved_bits_is_refused():
    def play(conn):
        _handshake(conn)
        conn.sendall(bytes([0x80 | 0x40 | 0x1, 2]) + b"hi")  # RSV1 set

    with _endpoint(play) as port:
        ws = cdp.WebSocket("127.0.0.1", port, "/", _deadline())
        try:
            with pytest.raises(cdp._Closed, match="reserved bits"):
                ws.recv_message()
        finally:
            ws.close()


def test_an_oversized_frame_is_refused_before_its_payload():
    def play(conn):
        _handshake(conn)
        conn.sendall(bytes([0x81, 127]) + (cdp.MESSAGE_MAX_BYTES + 1).to_bytes(8, "big"))

    with _endpoint(play) as port:
        ws = cdp.WebSocket("127.0.0.1", port, "/", _deadline())
        try:
            with pytest.raises(cdp._Closed, match="larger than"):
                ws.recv_message()
        finally:
            ws.close()


def test_a_continuation_without_a_start_is_refused():
    def play(conn):
        _handshake(conn)
        conn.sendall(bytes([0x80, 2]) + b"hi")  # opcode 0, nothing to continue

    with _endpoint(play) as port:
        ws = cdp.WebSocket("127.0.0.1", port, "/", _deadline())
        try:
            with pytest.raises(cdp._Closed, match="continuation"):
                ws.recv_message()
        finally:
            ws.close()


def test_send_lengths_use_the_16_and_64_bit_forms():
    markers = []

    def play(conn):
        _handshake(conn)
        for _ in range(3):
            _b0, b1 = _recv_exact(conn, 2)
            marker = b1 & 0x7F
            markers.append(marker)
            if marker == 126:
                n = int.from_bytes(_recv_exact(conn, 2), "big")
            elif marker == 127:
                n = int.from_bytes(_recv_exact(conn, 8), "big")
            else:
                n = marker
            _recv_exact(conn, 4 + n)  # mask key and payload

    with _endpoint(play) as port:
        ws = cdp.WebSocket("127.0.0.1", port, "/", _deadline())
        try:
            ws.send_text("x" * 125)
            ws.send_text("x" * 126)
            ws.send_text("x" * 70000)
        finally:
            ws.close()
    assert markers == [125, 126, 127]


# --- discovery ----------------------------------------------------------------


def test_only_loopback_hosts_are_talked_to():
    assert cdp._host("") == ("127.0.0.1", "127.0.0.1")
    assert cdp._host("localhost") == ("localhost", "127.0.0.1")
    assert cdp._host("[::1]") == ("::1", "::1")
    with pytest.raises(cdp.CdpError, match="only talks to this machine"):
        cdp._host("example.com")


PAGE = {"id": "p1", "type": "page", "title": "Inbox", "url": "https://mail",
        "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/p1"}
WORKER = {"id": "w1", "type": "service_worker", "title": "", "url": "https://mail/sw"}


def test_the_default_target_is_the_first_page():
    assert cdp.pick_target([WORKER, PAGE], "") is PAGE


def test_a_target_is_an_id_or_a_unique_piece_of_text():
    assert cdp.pick_target([PAGE, WORKER], "p1") is PAGE
    assert cdp.pick_target([PAGE, WORKER], "inbox") is PAGE


def test_an_ambiguous_target_is_refused():
    other = {**PAGE, "id": "p2"}
    with pytest.raises(cdp.CdpError, match="2 targets match"):
        cdp.pick_target([PAGE, other], "mail")


def test_a_target_that_matches_nothing_says_so():
    with pytest.raises(cdp.CdpError, match="no target"):
        cdp.pick_target([PAGE], "nothing")


def test_no_page_at_all_is_refused():
    with pytest.raises(cdp.CdpError, match="no page target"):
        cdp.pick_target([WORKER], "")


def test_the_websocket_url_must_be_loopback_on_the_same_port():
    with pytest.raises(cdp.CdpError, match="refusing to connect"):
        cdp._ws_path({**PAGE, "webSocketDebuggerUrl": "ws://example.com:9222/x"}, 9222)
    with pytest.raises(cdp.CdpError, match="refusing to connect"):
        cdp._ws_path({**PAGE, "webSocketDebuggerUrl": "ws://127.0.0.1:9333/x"}, 9222)
    assert cdp._ws_path(PAGE, 9222) == "/devtools/page/p1"


# --- the actions ----------------------------------------------------------------


class FakeSession:
    def __init__(self, answers=None, events=None, later=None):
        self.answers = answers or {}
        self.events = list(events or [])
        self.later = list(later or [])
        self.dropped = 0
        self.calls = []

    def call(self, method, params=None):
        self.calls.append((method, params))
        outcome = self.answers.get(method, {})
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def listen(self, until):
        self.events.extend(self.later)

    def wait_event(self, method, start=0):
        self.events.extend(self.later)  # what arrives while waiting
        self.later = []
        for event in self.events[start:]:
            if event.get("method") == method:
                return event
        raise cdp._Timeout()


def _run_with(monkeypatch, session, **kwargs):
    monkeypatch.setattr(cdp, "list_targets", lambda addr, port, deadline: [PAGE])
    monkeypatch.setattr(cdp, "owner", lambda port: {"pid": 1})

    @contextlib.contextmanager
    def connect(addr, port, target, deadline):
        yield session

    monkeypatch.setattr(cdp, "_connect", connect)
    kwargs.setdefault("port", 9222)
    return cdp.run(kwargs.pop("action"), **kwargs)


def test_targets_lists_what_the_port_has(monkeypatch):
    monkeypatch.setattr(cdp, "list_targets", lambda addr, port, deadline: [PAGE, WORKER])
    monkeypatch.setattr(cdp, "owner", lambda port: {"pid": 9, "user_data_dir": "/tmp/p"})
    out = cdp.run("targets", 9222)
    assert out["count"] == 2 and out["default"] == "p1"
    assert out["targets"][1] == {"id": "w1", "type": "service_worker", "title": "",
                                "url": "https://mail/sw"}
    assert out["browser"] == {"pid": 9, "user_data_dir": "/tmp/p"}


def test_evaluate_returns_the_value(monkeypatch):
    session = FakeSession({"Runtime.evaluate": {"result": {"type": "number", "value": 42}}})
    out = _run_with(monkeypatch, session, action="evaluate", expression="6 * 7")
    assert out["value"] == 42 and out["type"] == "number"
    method, params = session.calls[0]
    assert method == "Runtime.evaluate" and params["expression"] == "6 * 7"
    assert params["returnByValue"] is True and params["timeout"] >= 1000


def test_evaluate_reports_a_thrown_expression(monkeypatch):
    session = FakeSession({"Runtime.evaluate": {"exceptionDetails": {
        "text": "boom", "lineNumber": 1, "columnNumber": 2}}})
    with pytest.raises(cdp.CdpError, match="the expression threw: boom"):
        _run_with(monkeypatch, session, action="evaluate", expression="nope")


def test_evaluate_truncates_an_enormous_value(monkeypatch):
    huge = "x" * (cdp.VALUE_MAX_CHARS + 10)
    session = FakeSession({"Runtime.evaluate": {"result": {"type": "string", "value": huge}}})
    out = _run_with(monkeypatch, session, action="evaluate", expression="'x'")
    assert out["value_chars"] > cdp.VALUE_MAX_CHARS and "value" not in out


def test_console_marks_what_was_logged_before_the_call(monkeypatch):
    before = {"method": "Runtime.consoleAPICalled",
              "params": {"type": "log", "args": [{"value": "old"}]}}
    after = {"method": "Runtime.exceptionThrown",
             "params": {"exceptionDetails": {"text": "new"}}}
    session = FakeSession(events=[before], later=[after])
    out = _run_with(monkeypatch, session, action="console", seconds=1)
    assert [m["text"] for m in out["messages"]] == ["old", "new"]
    assert [m["buffered"] for m in out["messages"]] == [True, False]
    assert out["count"] == 2


def test_screenshot_returns_the_png_bytes(monkeypatch):
    png = b"\x89PNG\r\n\x1a\nfake"
    session = FakeSession({"Page.captureScreenshot": {
        "data": base64.b64encode(png).decode()}})
    out = _run_with(monkeypatch, session, action="screenshot")
    assert out["png"] == png and out["bytes"] == len(png)


def test_navigate_waits_for_the_load_event(monkeypatch):
    session = FakeSession(
        answers={"Page.navigate": {"loaderId": "l1"},
                 "Runtime.evaluate": {"result": {"type": "object",
                                                 "value": {"url": "https://x", "title": "T"}}}},
        later=[{"method": "Page.loadEventFired"}])
    out = _run_with(monkeypatch, session, action="navigate", url="https://x")
    assert out["loaded"] is True and out["title"] == "T"
    assert [m for m, _ in session.calls] == ["Page.enable", "Page.navigate", "Runtime.evaluate"]


def test_navigate_reports_a_page_chrome_could_not_open(monkeypatch):
    session = FakeSession({"Page.navigate": {"errorText": "net::ERR_NAME_NOT_RESOLVED"}})
    with pytest.raises(cdp.CdpError, match="ERR_NAME_NOT_RESOLVED"):
        _run_with(monkeypatch, session, action="navigate", url="https://nope.invalid")


def test_navigate_takes_http_urls_only():
    cdp.check("navigate", 9222, url="https://example.com/x")
    cdp.check("navigate", 9222, url="http://127.0.0.1:8080")
    for bad in ("file:///etc/passwd", "javascript:alert(1)", "data:text/html,x", "about:blank"):
        with pytest.raises(cdp.CdpError, match="http or https"):
            cdp.check("navigate", 9222, url=bad)


def test_zero_is_a_real_number_and_none_is_the_default():
    assert cdp._number(0, "seconds", 2.0, 0.0, 30.0) == 0.0
    assert cdp._number(None, "seconds", 2.0, 0.0, 30.0) == 2.0
    with pytest.raises(cdp.CdpError, match="seconds"):
        cdp._number(-1, "seconds", 2.0, 0.0, 30.0)


def test_check_refuses_what_run_would():
    # a dry run rehearses through check: it must see the same refusals
    with pytest.raises(cdp.CdpError, match="only talks to this machine"):
        cdp.check("targets", 9222, host="evil.com")
    with pytest.raises(cdp.CdpError, match="timeout"):
        cdp.check("targets", 9222, timeout=999)
    with pytest.raises(cdp.CdpError, match="seconds"):
        cdp.check("targets", 9222, seconds=99)
    assert cdp.check("targets", 9222) == ("127.0.0.1", "127.0.0.1", 10.0, 2.0)


def test_the_port_and_action_are_validated():
    with pytest.raises(cdp.CdpError, match="port"):
        cdp.run("targets", 0)
    with pytest.raises(cdp.CdpError, match="action must be"):
        cdp.run("shoot", 9222)
    with pytest.raises(cdp.CdpError, match="needs expression"):
        cdp.run("evaluate", 9222)
    with pytest.raises(cdp.CdpError, match="needs url"):
        cdp.run("navigate", 9222)


# --- staying on the machine ------------------------------------------------------


def test_a_redirect_off_the_machine_is_refused():
    # a DevTools port never redirects; following one would send the request
    # to a stranger
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]

    def serve():
        with contextlib.suppress(Exception):
            conn, _ = server.accept()
            conn.recv(4096)
            conn.sendall(b"HTTP/1.1 302 Found\r\nLocation: http://example.com/x\r\n"
                         b"Content-Length: 0\r\n\r\n")
            conn.close()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        with pytest.raises(cdp.CdpError, match="refusing a redirect off the machine"):
            cdp.list_targets("127.0.0.1", port, _deadline())
    finally:
        server.close()
        thread.join(5)


def test_the_listening_process_is_found_from_proc():
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    try:
        assert cdp._listening_pid(server.getsockname()[1]) == os.getpid()
    finally:
        server.close()


def test_the_port_owner_is_reported_not_guessed(monkeypatch):
    from hypranium import chromium

    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]
    try:
        # an unrecognised layout is a note, never a refusal: Flatpak and snap
        # Chromium hide their files, and refusing would block a real browser
        monkeypatch.setattr(chromium, "is_chromium_pid", lambda pid: False)
        who = cdp.owner(port)
        assert who["pid"] == os.getpid() and "did not read as" in who["note"]
        monkeypatch.setattr(chromium, "is_chromium_pid", lambda pid: True)
        who = cdp.owner(port)
        assert who["pid"] == os.getpid() and "note" not in who
        assert who["user_data_dir"] == ""  # pytest has no --user-data-dir
    finally:
        server.close()
