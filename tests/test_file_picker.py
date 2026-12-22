"""file_picker: filling an open chooser through accessibility, and never
answering a replace confirmation. Every AT-SPI and input call is faked."""

import contextlib

import pytest

from hypranium import a11y, trust
from hypranium import server as srv

CLIENT = {"address": "0xa", "class": "xdg-desktop-portal-gtk", "title": "Open File",
          "pid": 42, "at": [10, 20], "size": [800, 600], "workspace": {"id": 3, "name": "3"}}
PATH = "/home/alice/Documents/report.pdf"


@pytest.fixture
def chooser(monkeypatch):
    """A chooser window with one showing location field and one Open button,
    and a clock the sleeps advance so the wait loop costs no time."""
    s = {"clients": [dict(CLIENT)], "fields": [("svc", "/location", 61)],
         "showing": [("svc", "/location", 61)], "modal": None,
         "confirm": ("svc", "/open", "Open"), "set": [], "shortcuts": [], "actions": [],
         "texts": {}, "clock": 0.0, "closes": True}
    monkeypatch.setattr(srv.safety, "touch", lambda *a: None)
    monkeypatch.setattr(srv.time, "monotonic", lambda: s["clock"])

    def sleep(seconds):
        s["clock"] += seconds

    monkeypatch.setattr(srv.time, "sleep", sleep)
    monkeypatch.setattr(srv.trust, "guard_client", lambda c: None)
    monkeypatch.setattr(srv.trust, "guard_session_lock", lambda *a: None)
    monkeypatch.setattr(srv.hyprctl, "active_layout", lambda: ("us", "", ""))
    monkeypatch.setattr(srv.hyprctl, "query", lambda what: (
        s["clients"] if what == "clients" else [{"name": "eDP-1", "focused": True}]))
    monkeypatch.setattr(srv, "_resolve_window", lambda w="": dict(CLIENT))
    monkeypatch.setattr(srv.a11y, "connect", lambda: object())
    monkeypatch.setattr(srv.a11y, "app_for_pid", lambda *a, **k: ("svc", "/root"))
    monkeypatch.setattr(srv.a11y, "window_frame", lambda *a, **k: ("svc", "/frame"))
    monkeypatch.setattr(srv.a11y, "modal_dialog",
                        lambda bus, root, target=None, max_nodes=1000: s["modal"])
    monkeypatch.setattr(srv.a11y, "editable_fields", lambda *a: (list(s["fields"]), True))
    monkeypatch.setattr(srv, "_showing_fields", lambda bus, fields: list(s["showing"]))
    # after the key every field shows: that is what ctrl+L does
    monkeypatch.setattr(srv, "_fields_after_key",
                        lambda bus, frame: (list(s["fields"]), True, list(s["fields"])))
    monkeypatch.setattr(srv.a11y, "parent_name", lambda bus, svc, path: "Location Layer")

    def set_text(bus, svc, path, text):
        s["set"].append((path, text))
        s["texts"][path] = text
        return True

    def do_action(bus, svc, path):
        s["actions"].append((svc, path))
        if s["closes"]:
            s["clients"] = []  # the chooser closed on the press
        return True

    monkeypatch.setattr(srv.a11y, "set_text", set_text)
    monkeypatch.setattr(srv.a11y, "text_of", lambda bus, svc, path: s["texts"].get(path, ""))
    monkeypatch.setattr(srv.a11y, "confirm_button", lambda bus, frame: s["confirm"])
    monkeypatch.setattr(srv.a11y, "do_action", do_action)
    monkeypatch.setattr(srv, "_dialog_scope",
                        lambda client, armed=True: contextlib.nullcontext())
    monkeypatch.setattr(srv, "_layout_chords", lambda action, text, keys, *a, **k: [("", keys)])

    def send(chords, addr):
        s["shortcuts"].extend(chords)
        if s.get("modal_on_return") and chords[0][1] == "Return":
            s["modal"] = {"role": "alert", "name": "Replace?", "svc": "svc",
                          "path": "/alert"}

    monkeypatch.setattr(srv, "_send_chords", send)
    monkeypatch.setattr(srv, "_seat_now", lambda: None)
    monkeypatch.setattr(srv, "_seat_report", lambda seat: (True, ""))
    return s


def test_a_path_is_set_and_confirmed(chooser):
    out = srv.file_picker(PATH, must_exist=False)
    assert out["accepted"] is True and out["chooser_open"] is False
    assert chooser["set"] == [("/location", PATH)]
    assert chooser["shortcuts"] == [("", "Return")]
    assert chooser["actions"] == [("svc", "/open")]
    assert "the field now holds the typed path" in out["typed"]


def test_a_replace_confirmation_is_reported_never_answered(chooser):
    chooser["modal_on_return"] = True
    out = srv.file_picker(PATH, must_exist=False)
    assert out["accepted"] is False and out["chooser_open"] is True
    assert out["follow_up_dialog"]["name"] == "Replace?"
    assert "NOT answered" in out["detail"]
    assert chooser["actions"] == []  # not even the chooser's own button was pressed


def test_a_modal_already_open_is_refused(chooser):
    chooser["modal"] = {"role": "alert", "name": "Replace?", "svc": "svc", "path": "/alert"}
    with pytest.raises(ValueError, match="answer it first"):
        srv.file_picker(PATH, must_exist=False)


def test_ctrl_l_shows_the_field_when_none_shows(chooser):
    chooser["showing"] = []
    srv.file_picker(PATH, must_exist=False)
    assert chooser["shortcuts"][0] == ("", "ctrl+l")
    assert chooser["shortcuts"][-1] == ("", "Return")


def test_a_password_field_is_refused(chooser):
    chooser["fields"] = [("svc", "/pw", a11y.PASSWORD_ROLE)]
    chooser["showing"] = [("svc", "/pw", a11y.PASSWORD_ROLE)]
    with pytest.raises(trust.TrustError, match="password"):
        srv.file_picker(PATH, must_exist=False)


def test_a_dry_run_sends_nothing(chooser, monkeypatch):
    monkeypatch.setenv("HYPRANIUM_DRYRUN", "1")
    out = srv.file_picker(PATH, must_exist=False)
    assert out["dry_run"] is True
    assert chooser["set"] == [] and chooser["shortcuts"] == [] and chooser["actions"] == []


def test_a_dry_run_with_a_hidden_field_plans_the_ctrl_l(chooser, monkeypatch):
    # the field only shows after ctrl+L, so the rehearsal must plan that
    # key press - never send it (the real send would hit the dry-run barrier)
    monkeypatch.setenv("HYPRANIUM_DRYRUN", "1")
    chooser["showing"] = []
    out = srv.file_picker(PATH, must_exist=False)
    assert out["dry_run"] is True
    assert "ctrl+L" in out["detail"] and "press Return" in out["detail"]
    assert chooser["shortcuts"] == [] and chooser["set"] == []


def test_paths_are_validated(chooser, tmp_path):
    with pytest.raises(ValueError, match="absolute"):
        srv.file_picker("report.pdf", must_exist=False)
    with pytest.raises(ValueError, match="does not exist"):
        srv.file_picker(str(tmp_path / "nope.pdf"))


def test_no_chooser_names_the_open_windows(monkeypatch):
    monkeypatch.setattr(srv.hyprctl, "query", lambda what: [
        {"address": "0x9", "class": "firefox", "title": "Mozilla Firefox"}])
    with pytest.raises(ValueError, match="no window looks like a file chooser"):
        srv.file_picker(PATH, must_exist=False)


def test_a_chooser_that_stays_open_is_reported(chooser):
    chooser["closes"] = False
    out = srv.file_picker(PATH, must_exist=False)
    assert out["chooser_open"] is True and out["accepted"] is False
    assert "still open" in out["detail"]
