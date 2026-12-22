"""assert_state: one condition, checked once, answered with evidence."""

import pytest

from hypranium import server as srv
from hypranium import shots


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
         "class": "yad", "title": "T", "workspace": {"id": 1, "name": "1"}}
    ]
    answers = {"clients": clients, "activewindow": {"address": "0xw"},
               "activeworkspace": {"id": 2, "name": "2"}}
    monkeypatch.setattr(srv.hyprctl, "query", lambda cmd: answers.get(cmd, {}))
    monkeypatch.setattr(srv.a11y, "app_for_pid", lambda *a: ("a", "/root"))
    monkeypatch.setattr(srv.a11y, "find_elements", lambda *a, **k: (
        [{"role": "push button", "name": "Save", "extent": (10, 20, 80, 40),
          "clickable": True, "svc": ":1.5", "path": "/save",
          "states": frozenset({8, 25})}], False))
    return monkeypatch


def test_a_window_that_exists(wired):
    out = srv.assert_state("window_exists", target="0xw")
    assert out["ok"] is True
    assert out["evidence"]["address"] == "0xw" and out["evidence"]["class"] == "yad"
    assert "0xw" in out["detail"]


def test_a_window_that_does_not(wired):
    wired.setattr(srv.hyprctl, "query", lambda cmd: [] if cmd == "clients" else {})
    out = srv.assert_state("window_exists", target="0xdead")
    assert out["ok"] is False and "error" in out["evidence"]
    assert "no window" in out["detail"]


def test_the_active_window(wired):
    assert srv.assert_state("window_focused", target="0xw")["ok"] is True
    assert srv.assert_state("window_focused", target="0xw")["evidence"]["active"] == "0xw"


def test_the_active_workspace(wired):
    out = srv.assert_state("workspace_active", target="2")
    assert out["ok"] is True and out["evidence"] == {"asked": "2", "id": 2, "name": "2"}
    assert srv.assert_state("workspace_active", target="9")["ok"] is False


def test_a_workspace_needs_a_target(wired):
    with pytest.raises(ValueError, match="workspace_active needs"):
        srv.assert_state("workspace_active")


def test_a_control_present_and_absent(wired):
    out = srv.assert_state("ui_present", window="0xw", name="Save")
    assert out["ok"] is True and out["evidence"]["role"] == "push button"
    assert "is there" in out["detail"]
    out = srv.assert_state("ui_absent", window="0xw", name="Save")
    assert out["ok"] is False and "is there" in out["detail"]


def test_a_control_that_is_not_there_is_a_result_with_evidence(wired):
    wired.setattr(srv.a11y, "find_elements", lambda *a, **k: ([], False))
    out = srv.assert_state("ui_present", window="0xw", name="Nope")
    assert out["ok"] is False
    assert out["evidence"]["matches"] == 0 and "no control named like 'Nope'" in out["detail"]
    # absence is what ui_absent asserts: the same read answers it true
    out = srv.assert_state("ui_absent", window="0xw", name="Nope")
    assert out["ok"] is True and out["evidence"]["matches"] == 0


def test_absence_is_not_proven_by_a_cut_short_read(wired):
    wired.setattr(srv.a11y, "find_elements", lambda *a, **k: ([], True))
    out = srv.assert_state("ui_absent", window="0xw", name="Nope")
    assert out["ok"] is False and "absence is not proven" in out["detail"]


def test_an_unproven_frame_asserts_nothing(wired):
    wired.setattr(srv, "_proven_frame", lambda bus, client, app: None)
    out = srv.assert_state("ui_present", window="0xw", name="Save")
    assert out["ok"] is False and out["evidence"]["proven"] is False


def test_enabled_checked_focused_read_the_states(wired):
    assert srv.assert_state("ui_enabled", window="0xw", name="Save")["ok"] is True
    assert srv.assert_state("ui_checked", window="0xw", name="Save")["ok"] is False
    assert srv.assert_state("ui_focused", window="0xw", name="Save")["ok"] is False
    out = srv.assert_state("ui_checked", window="0xw", name="Save")
    assert out["evidence"]["checked"] is False and out["evidence"]["enabled"] is True


def test_a_ui_condition_needs_a_name(wired):
    with pytest.raises(ValueError, match="needs `name`"):
        srv.assert_state("ui_present", window="0xw")


def test_a_shot_that_is_unknown_is_not_fresh():
    out = srv.assert_state("shot_fresh", shot="s999")
    assert out["ok"] is False and "error" in out["evidence"]


def test_a_shot_that_is_gone_from_the_desktop_is_not_fresh(wired):
    sh = shots.add(kind="window", origin=(0, 0), size=(100, 100), scale=1.0,
                   image=(100, 100), window="0xw", window_rect=(0, 0, 100, 100))
    wired.setattr(srv.hyprctl, "batch_query", lambda cmds: ([], []))
    out = srv.assert_state("shot_fresh", shot=sh.id)
    assert out["ok"] is False and out["evidence"]["problem"]
