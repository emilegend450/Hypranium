"""ui_find: search a window's a11y tree by name/role, with the ref ui_act takes."""

import pytest

from hypranium import server as srv


class FakeBus:
    pass


@pytest.fixture
def wired(monkeypatch):
    monkeypatch.setattr(srv.safety, "touch", lambda *a: None)
    monkeypatch.setattr(srv.a11y, "connect", lambda: FakeBus())
    monkeypatch.setattr(srv.a11y, "window_frame", lambda bus, s, p, title, size: (s, p))
    monkeypatch.setattr(srv, "_proven_frame", lambda bus, client, app: app)
    clients = [
        {"address": "0xw", "pid": 42, "at": [100, 200], "size": [400, 200],
         "class": "yad", "title": "T"}
    ]
    monkeypatch.setattr(
        srv.hyprctl,
        "query",
        lambda cmd: clients if cmd == "clients" else {"address": "0xw"},
    )
    monkeypatch.setattr(srv.a11y, "app_for_pid", lambda bus, pid, title, size=None: ("a", "/root"))
    return monkeypatch


def test_a_match_carries_its_global_point_and_ref(wired):
    wired.setattr(srv.a11y, "find_elements", lambda *a, **k: (
        [{"role": "push button", "name": "Save", "extent": (10, 20, 80, 40),
          "clickable": True, "svc": ":1.5", "path": "/save"}], False))
    out = srv.ui_find(window="0xw", name="Save")
    # global = at + extent origin + half-size: (100+10+40, 200+20+20)
    assert out == [{"index": 0, "role": "push button", "name": "Save", "x": 150, "y": 240,
                    "ref": ":1.5|/save"}]


def test_the_query_reaches_the_walk(wired):
    seen = {}

    def find(*a, **k):
        seen.update(k)
        return [], False

    wired.setattr(srv.a11y, "find_elements", find)
    srv.ui_find(window="0xw", name="Save", role="button", actionable=False)
    assert seen["name"] == "Save" and seen["role"] == "button" and seen["actionable"] is False


def test_a_miss_is_honest_and_says_what_it_looked_for(wired):
    wired.setattr(srv.a11y, "find_elements", lambda *a, **k: ([], False))
    out = srv.ui_find(window="0xw", role="menu")
    assert "no elements matching role 'menu' in yad" in out


def test_a_window_with_no_tree_names_the_chromium_flag(wired):
    def find(*a, **k):
        k["report"]["empty"] = True  # nothing but the app root and frame
        return [], False

    wired.setattr(srv.a11y, "find_elements", find)
    wired.setattr(srv.chromium, "is_chromium_pid", lambda pid: True)
    wired.setattr(srv.a11y, "session_switch", lambda: True)
    out = srv.ui_find(window="0xw", role="button")
    assert "--force-renderer-accessibility" in out and "a11y on" not in out


def test_a_real_tree_with_no_match_keeps_the_plain_answer(wired):
    wired.setattr(srv.a11y, "find_elements", lambda *a, **k: ([], False))
    wired.setattr(srv.chromium, "is_chromium_pid", lambda pid: True)
    out = srv.ui_find(window="0xw", role="button")
    assert out == "no elements matching role 'button' in yad"


def test_a_cut_short_walk_says_a_match_may_lie_beyond(wired):
    wired.setattr(srv.a11y, "find_elements", lambda *a, **k: ([], True))
    assert "stopped after reading" in srv.ui_find(window="0xw", name="Deep")


def test_a_query_is_required(wired):
    with pytest.raises(ValueError, match="pass name or role"):
        srv.ui_find(window="0xw")


def test_values_and_a_bad_offset(wired):
    wired.setattr(srv.a11y, "find_elements", lambda *a, **k: (
        [{"role": "slider", "name": "Volume", "extent": (0, 0, 10, 10),
          "clickable": False, "value": 3.0, "percent": 30, "svc": ":1.5", "path": "/v"}], False))
    out = srv.ui_find(window="0xw", name="Volume")
    assert out[0]["value"] == 3.0 and out[0]["percent"] == 30 and out[0]["clickable"] is False
    with pytest.raises(ValueError, match="counts elements from 0"):
        srv.ui_find(window="0xw", name="Volume", offset=-1)
