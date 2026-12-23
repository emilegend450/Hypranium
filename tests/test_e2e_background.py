"""Background mode, live. Run explicitly, hands-off:  pytest -m background

Opens yad forms on the agent's workspaces, drives them in the background
and reads the results back from the accessibility tree. After every step
the human's active window, active workspace and cursor must be exactly
what they were before the suite started: that is the promise background
mode makes, checked against the real compositor. Using the mouse or
keyboard during the run moves the seat too, so leave them alone; the
compositor's own events are checked as well, and those hold either way:
no window the suite opened ever takes focus, and no agent workspace is
ever switched to.
"""

import contextlib
import os
import shutil
import time

import pytest

from hypranium import background as bg
from hypranium import events, hyprctl, trust
from hypranium import server as srv

# bound at import time, so conftest's autouse stubs do not hide them
from hypranium.a11y import connect as real_a11y_connect  # noqa: E402
from hypranium.dbuswire import connection as real_dbus_connection  # noqa: E402
from hypranium.hyprctl import _socket_path as real_socket_path  # noqa: E402
from hypranium.hyprctl import batch_query as real_batch_query  # noqa: E402
from hypranium.hyprctl import query as real_query  # noqa: E402
from hypranium.trust import _compositor_locked as real_compositor_locked  # noqa: E402
from hypranium.trust import session_locked as real_session_locked  # noqa: E402

pytestmark = [
    pytest.mark.background,
    pytest.mark.usefixtures("live_session"),
    pytest.mark.skipif(
        not os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") or not shutil.which("yad"),
        reason="needs a live Hyprland session and yad",
    ),
]


def _seat():
    return (
        (hyprctl.query("activewindow") or {}).get("address"),
        (hyprctl.query("activeworkspace") or {}).get("id"),
        hyprctl.cursor_pos(),
    )


@pytest.fixture
def live(monkeypatch):
    """The real compositor and lock checks, background mode as the
    environment leaves it unless a test sets it, and every window this
    test opened closed afterwards."""
    monkeypatch.setattr(hyprctl, "_provider", None)
    monkeypatch.setattr(hyprctl, "_socket_path", real_socket_path)
    monkeypatch.setattr(hyprctl, "batch_query", real_batch_query)
    monkeypatch.setattr(hyprctl, "query", real_query)
    monkeypatch.setattr(trust, "session_locked", real_session_locked)
    monkeypatch.setattr(srv.a11y, "connect", real_a11y_connect)
    monkeypatch.setattr(srv.a11y.dbuswire, "connection", real_dbus_connection)
    monkeypatch.setattr(trust, "_compositor_locked", real_compositor_locked)
    monkeypatch.delenv("HYPRANIUM_BACKGROUND", raising=False)
    monkeypatch.delenv("HYPRANIUM_CONFINE", raising=False)
    opened: list[str] = []
    stream = events.EventStream()
    before = _seat()

    def open_form(*fields: str, title: str) -> str:
        args = " ".join(f"--field={f}" for f in fields)
        out = srv.launch(f"yad --form --title={title} {args} --button=OK:0", wait_s=15)
        assert isinstance(out, dict), out
        opened.append(out["address"])
        time.sleep(0.5)  # let the accessibility tree fill in
        return out["address"]

    yield {"open": open_form, "before": before}
    for addr in opened:
        with contextlib.suppress(Exception):
            hyprctl.dispatch("closewindow", f"address:{addr}")
    seen = stream.drain(0.3)
    stream.close()
    focused = [p for n, p in seen if n == "activewindowv2" and p.get("address") in opened]
    assert not focused, f"a window the suite opened took focus: {focused}"
    switched = [p for n, p in seen if n == "workspace" and bg.is_agent_workspace(p["name"])]
    assert not switched, f"an agent workspace was switched to: {switched}"
    assert _seat() == before, _MOVED


_MOVED = "the human's seat moved (if you used the mouse or keyboard, rerun hands-off)"


def _control(addr: str, name: str) -> dict:
    found = [c for c in srv._ui_read(addr, actionable=False) if c.get("name") == name
             and c.get("role") != "label"]
    assert found, f"no control named {name!r}"
    return found[0]


def _settled(addr: str, name: str, want: str, timeout: float = 10.0) -> str:
    """A control's value once it reaches `want`, polling up to `timeout`.

    sendshortcut delivery is asynchronous: the compositor confirms every key
    before keyboard() returns, but the app has not necessarily processed them
    yet, so a read right after can be a prefix. Each intermediate read must be
    a prefix of `want` too: a value that is not one can never become `want` by
    appending, so it is text out of order, not text still arriving."""
    deadline = time.monotonic() + timeout
    seen = ""
    while time.monotonic() < deadline:
        seen = _control(addr, name).get("value") or ""
        assert want.startswith(seen), f"{name} left order after {len(seen)} chars: {seen!r}"
        if seen == want:
            return seen
        time.sleep(0.05)
    return seen


def test_an_app_opens_on_an_agent_workspace_and_is_driven_unseen(live):
    addr = live["open"]("Agree:CHK", "Name", title="hypranium-bg-one")
    client = srv._resolve_window(addr)
    from hypranium import background as bg

    assert bg.on_agent_workspace(client), client.get("workspace")
    assert _seat() == live["before"], _MOVED

    out = str(srv.click_ui(name="Agree", window=addr))
    assert "accessibility action" in out and "checked=true" in out, out
    assert _control(addr, "Agree").get("checked") is True
    assert _seat() == live["before"], _MOVED

    out = str(srv.keyboard("type", text="Bonjour ✓ 1@", window=addr))
    assert "accessibility interface" in out, out
    assert _control(addr, "Name").get("value") == "Bonjour ✓ 1@"
    assert _seat() == live["before"], _MOVED


def test_keys_reach_a_hidden_window_through_sendshortcut(live):
    # two text fields and no focus report from the hidden window: typing
    # goes key by key to whatever field the app itself has focused
    addr = live["open"]("Name", "City", title="hypranium-bg-two")
    srv.click_ui(name="City", window=addr)
    out = str(srv.keyboard("type", text="Paris 1@", window=addr))
    assert "sendshortcut" in out, out  # not through the accessibility interface
    assert _control(addr, "City").get("value") == "Paris 1@", out
    assert _seat() == live["before"], _MOVED

    out = str(srv.keyboard("key", keys="ctrl+a", window=addr))
    assert "sendshortcut" in out, out
    srv.keyboard("key", keys="BackSpace", window=addr)
    assert _control(addr, "City").get("value") == ""
    assert _seat() == live["before"], _MOVED


def test_a_long_text_arrives_whole_and_in_order_across_batches(live):
    # more keys than two full [[BATCH]] requests hold, so three requests
    addr = live["open"]("Name", "City", title="hypranium-bg-long")
    srv.click_ui(name="City", window=addr)
    text = "Paris 1@ " * 17
    assert len(text) > 2 * hyprctl.KEYS_PER_BATCH
    out = str(srv.keyboard("type", text=text, window=addr))
    assert "sendshortcut" in out and f"{len(text)} keys" in out, out
    got = _settled(addr, "City", text)
    assert got == text, out
    assert _seat() == live["before"], _MOVED


def test_the_guarantee_holds_live(live, monkeypatch):
    monkeypatch.setenv("HYPRANIUM_BACKGROUND", "1")
    addr = live["open"]("Agree:CHK", title="hypranium-bg-guarantee")
    srv.click_ui(name="Agree", window=addr)
    assert _control(addr, "Agree").get("checked") is True
    x, y = hyprctl.cursor_pos()
    with pytest.raises(trust.TrustError, match="HYPRANIUM_BACKGROUND"):
        srv.pointer("click", x=x, y=y)
    with pytest.raises(trust.TrustError, match="HYPRANIUM_BACKGROUND"):
        srv.hypr("focus_window", target=addr)
    with pytest.raises(trust.TrustError, match="window="):
        srv.keyboard("type", text="x")
    assert _seat() == live["before"], _MOVED


def _by_role(addr: str, role: str) -> dict:
    found = [c for c in srv._ui_read(addr, actionable=False) if c.get("role") == role]
    assert found, f"no {role} in {addr}"
    return found[0]


def test_a_slider_a_spin_button_and_a_field_are_set_unseen(live):
    # yad gives each field a mnemonic label, so a name finds the control
    # through its label; the slider and the spin button have no name of
    # their own, so they are read back by role
    addr = live["open"]("Level:SCL", "Count:NUM", "City", title="hypranium-bg-set")
    out = str(srv.click_ui(name="Level", window=addr, value=40))
    assert "accessibility value" in out and "now: 40 (40%)" in out, out
    assert _by_role(addr, "slider").get("value") == 40.0
    assert _seat() == live["before"], _MOVED

    out = str(srv.click_ui(name="Count", window=addr, value=7))
    assert "now: 7 (" in out, out
    assert _by_role(addr, "spin button").get("value") == 7.0
    assert _seat() == live["before"], _MOVED

    out = str(srv.click_ui(name="City", window=addr, text="Bonjour ✓"))
    assert "the field now holds the given text (9 characters)" in out, out
    assert _control(addr, "City").get("value") == "Bonjour ✓"
    assert _seat() == live["before"], _MOVED

    with pytest.raises(ValueError, match="outside the range"):
        srv.click_ui(name="Level", window=addr, value=101)
    assert _by_role(addr, "slider").get("value") == 40.0
