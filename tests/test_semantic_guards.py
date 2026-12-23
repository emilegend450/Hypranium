"""Guarded element actions: expected identity, modal scope, password refusal."""

import pytest

from hypranium import server as srv


class FakeBus:
    pass


ELEMENT = {"role": "push button", "name": "Save", "extent": (10, 20, 80, 40),
           "clickable": True, "svc": ":1.5", "path": "/save"}


@pytest.fixture
def wired(monkeypatch):
    monkeypatch.setattr(srv.safety, "touch", lambda *a: None)
    monkeypatch.setattr(srv.trust, "guard_seat", lambda: None)
    monkeypatch.setattr(srv.a11y, "connect", lambda: FakeBus())
    monkeypatch.setattr(srv.a11y, "window_frame", lambda bus, s, p, title, size: (s, p))
    monkeypatch.setattr(srv, "_proven_frame", lambda bus, client, app: app)
    clients = [
        {"address": "0xw", "pid": 42, "at": [100, 200], "size": [400, 200],
         "class": "yad", "title": "T", "workspace": {"id": 1, "name": "1"}}
    ]
    monkeypatch.setattr(
        srv.hyprctl,
        "query",
        lambda cmd: clients if cmd == "clients" else {"address": "0xw"},
    )
    monkeypatch.setattr(srv.a11y, "app_for_pid", lambda *a: ("a", "/root"))
    monkeypatch.setattr(srv.a11y, "find_elements", lambda *a, **k: ([dict(ELEMENT)], False))
    monkeypatch.setattr(srv.a11y, "element_now", lambda bus, svc, path: {
        "name": "Save", "role_num": 43, "role": "push button",
        "states": frozenset({8, 24, 25, 30}), "extent": (10, 20, 80, 40)})
    monkeypatch.setattr(srv.a11y, "field_role", lambda bus, svc, path: None)
    return monkeypatch


# --- expected identity ---------------------------------------------------------


def test_an_expected_name_that_does_not_hold_refuses(wired):
    with pytest.raises(srv.trust.TrustError, match="expected name 'Cancel', found 'Save'"):
        srv.click_ui(name="Save", window="0xw", expect_name="Cancel")


def test_an_expected_role_that_does_not_hold_refuses(wired):
    with pytest.raises(srv.trust.TrustError, match="expected role 'menu item'"):
        srv.click_ui(name="Save", window="0xw", expect_role="menu item")


def test_a_matching_identity_passes(wired):
    srv._expect_control({"_svc": ":1.5", "_path": "/save"}, "Sav", "button")


def test_a_control_the_tree_did_not_resolve_cannot_be_verified(wired):
    with pytest.raises(srv.trust.TrustError, match="cannot verify the expected identity"):
        srv._expect_control({"role": "push button"}, "Save", "")


def test_an_element_that_is_gone_says_so(wired):
    wired.setattr(srv.a11y, "element_now", lambda bus, svc, path: None)
    with pytest.raises(srv.trust.TrustError, match="no longer answers"):
        srv._expect_control({"_svc": ":1.5", "_path": "/save"}, "Save", "")


# --- modal scope ---------------------------------------------------------------


MODAL = {"svc": ":1.5", "path": "/dlg", "role": "dialog", "name": "Open"}
REAL_GUARD = srv._guard_modal  # before the suite's no-live stub


def test_a_modal_dialog_refuses_an_action_outside_it(wired, monkeypatch):
    monkeypatch.setattr(srv, "_guard_modal", REAL_GUARD)
    monkeypatch.setattr(srv.a11y, "modal_dialog",
                        lambda bus, root, target=None, max_nodes=1000: dict(MODAL))
    with pytest.raises(srv.trust.TrustError, match="modal dialog is open in yad"):
        srv.click_ui(name="Save", window="0xw")


def test_a_modal_dialog_lets_its_own_controls_through(wired, monkeypatch):
    # the real scan answers None when the target is inside the dialog
    monkeypatch.setattr(srv, "_guard_modal", REAL_GUARD)
    monkeypatch.setattr(srv.a11y, "modal_dialog", lambda *a, **k: None)
    wired.setattr(srv.a11y, "find_elements", lambda *a, **k: (
        [dict(ELEMENT, path="/dlg/save")], False))
    # the identity and modal guards pass; the action itself is refused by the
    # next guard, not by the modal one
    with pytest.raises(Exception) as caught:
        srv.click_ui(name="Save", window="0xw", background=True)
    assert "modal dialog" not in str(caught.value)


def test_an_unreadable_scope_refuses(wired, monkeypatch):
    # M2: when the tree cannot be read, whether a modal holds the input is
    # unknown, so the action is refused instead of run blind
    monkeypatch.setattr(srv, "_guard_modal", REAL_GUARD)

    def boom():
        raise srv.a11y.A11yError("no bus")

    monkeypatch.setattr(srv.a11y, "connect", boom)
    with pytest.raises(srv.trust.TrustError, match="cannot check for a modal dialog"):
        srv._guard_modal({"address": "0xw", "class": "yad"}, {})


# --- password fields ------------------------------------------------------------


def test_a_password_field_is_never_read_back(wired):
    wired.setattr(srv.a11y, "connect", lambda: pytest.fail("read a password field"))
    assert srv._after_state({"role": "password text", "_svc": "s", "_path": "/p"}) == \
        "password field: not read back"


def test_the_state_after_an_action_is_reported(wired):
    wired.setattr(srv.a11y, "current_value", lambda bus, svc, path: {"checked": True})
    assert srv._after_state({"_svc": "s", "_path": "/p"}) == "now: checked=true"


# --- refs ------------------------------------------------------------------------


def test_a_ref_parses_into_service_and_path():
    assert srv._parse_ref(":1.5|/save") == (":1.5", "/save")
    with pytest.raises(ValueError, match="malformed ref"):
        srv._parse_ref("nonsense")


def test_a_ref_that_no_longer_resolves_refuses(wired):
    wired.setattr(srv.a11y, "element_now", lambda bus, svc, path: None)
    with pytest.raises(ValueError, match="no longer resolves"):
        srv.click_ui(ref=":1.5|/save", window="0xw")


def test_a_ref_from_another_window_refuses(wired):
    wired.setattr(srv.a11y, "is_descendant", lambda bus, node, ancestor, depth=64: False)
    with pytest.raises(ValueError, match="not a control of 0xw"):
        srv.click_ui(ref=":1.5|/save", window="0xw")


def test_a_ref_outside_the_window_rect_refuses(wired):
    wired.setattr(srv.a11y, "is_descendant", lambda bus, node, ancestor, depth=64: True)
    wired.setattr(srv.a11y, "element_now", lambda bus, svc, path: {
        "name": "Save", "role_num": 43, "role": "button",
        "states": frozenset(), "extent": (10_000, 20, 80, 40)})
    with pytest.raises(ValueError, match="lies outside"):
        srv.click_ui(ref=":1.5|/save", window="0xw")


def test_a_ref_finds_its_window_by_process(wired):
    class Conn(FakeBus):
        def conn_pid(self, svc):
            return 42  # the one window client's pid

    assert srv._window_of_ref(Conn(), ":1.5", "/save", ":1.5|/save")["address"] == "0xw"


def test_the_modal_guard_resolves_a_missing_frame(wired, monkeypatch):
    # a recalled read or a mark gives the guard no frame: it resolves one
    monkeypatch.setattr(srv, "_guard_modal", REAL_GUARD)
    wired.setattr(srv.a11y, "modal_dialog",
                  lambda bus, root, target=None, max_nodes=1000: dict(MODAL))
    with pytest.raises(srv.trust.TrustError, match="modal dialog is open"):
        srv._guard_modal({"address": "0xw", "class": "yad", "at": [0, 0], "size": [10, 10]},
                         {"_svc": ":1.5", "_path": "/x"})


def test_the_modal_guard_scopes_from_the_app_root(wired, monkeypatch):
    # a revert to the frame scope would hand modal_dialog the frame
    monkeypatch.setattr(srv, "_guard_modal", REAL_GUARD)
    seen = {}

    def root(bus, node, depth=64):
        return ("root", "/app")

    def modal(bus, where, target=None, max_nodes=1000):
        seen.update(where=where, target=target)
        return None

    wired.setattr(srv.a11y, "app_root", root)
    wired.setattr(srv.a11y, "modal_dialog", modal)
    srv._guard_modal({"address": "0xw", "class": "yad"},
                     {"_svc": ":1.5", "_path": "/save"})
    assert seen == {"where": ("root", "/app"), "target": (":1.5", "/save")}


def test_an_unknown_app_root_refuses(wired, monkeypatch):
    # the Parent chain broke: scoping from the anchor alone could miss a
    # dialog beside it, so the action is refused
    monkeypatch.setattr(srv, "_guard_modal", REAL_GUARD)
    wired.setattr(srv.a11y, "app_root", lambda bus, node, depth=64: None)
    with pytest.raises(srv.trust.TrustError, match="cannot find the application root"):
        srv._guard_modal({"address": "0xw", "class": "yad"},
                         {"_svc": ":1.5", "_path": "/save"})


def test_a_cut_short_modal_scan_refuses(wired, monkeypatch):
    monkeypatch.setattr(srv, "_guard_modal", REAL_GUARD)
    wired.setattr(srv.a11y, "modal_dialog",
                  lambda bus, root, target=None, max_nodes=1000: {
                      "svc": "", "path": "", "role": "unknown", "name": "",
                      "uncertain": True})
    with pytest.raises(srv.trust.TrustError, match="stopped before the whole tree"):
        srv._guard_modal({"address": "0xw", "class": "yad"},
                         {"_svc": ":1.5", "_path": "/save"})


def test_the_chooser_scan_scopes_from_the_app_root(wired, monkeypatch):
    seen = {}

    def modal(bus, where, target=None, max_nodes=1000):
        seen.update(where=where, target=target)
        return None

    # the root the connection registered wins over the Parent chain
    wired.setattr(srv.a11y, "apps", lambda bus: [("a", "/registered")])
    wired.setattr(srv.a11y, "app_root", lambda bus, node, depth=64: ("root", "/app"))
    wired.setattr(srv.a11y, "modal_dialog", modal)
    assert srv._blocking_modal(object(), ("a", "/chooser")) is None
    assert seen == {"where": ("a", "/registered"), "target": ("a", "/chooser")}


def test_the_chooser_scan_falls_back_to_the_parent_chain(wired, monkeypatch):
    seen = {}

    def modal(bus, where, target=None, max_nodes=1000):
        seen.update(where=where)
        return None

    wired.setattr(srv.a11y, "apps", lambda bus: [])
    wired.setattr(srv.a11y, "app_root", lambda bus, node, depth=64: ("root", "/app"))
    wired.setattr(srv.a11y, "modal_dialog", modal)
    assert srv._blocking_modal(object(), ("a", "/chooser")) is None
    assert seen["where"] == ("root", "/app")


def test_the_after_state_keeps_text_to_its_length(wired):
    wired.setattr(srv.a11y, "current_value", lambda bus, svc, path: {"value": "a secret"})
    out = srv._after_state({"_svc": "s", "_path": "/p"})
    assert "secret" not in out and "<8 chars>" in out
