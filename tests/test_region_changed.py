"""region_changed: comparing raw captures of one region, and waiting for a
change that holds. No compositor: the capture is a fake frame source."""

import pytest

from hypranium import server as srv
from hypranium import shots

W, H = 2, 2
BLACK = bytes(W * H * 3)


def with_pixel(x, y, value=255):
    data = bytearray(BLACK)
    data[(y * W + x) * 3] = value
    return bytes(data)


class Clock:
    """A fake clock the wait's sleeps advance, so a timeout costs no time."""

    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def frames(*seq):
    """A fake grab returning each (width, height, rgb) in turn."""
    it = iter(seq)
    return lambda args: next(it)


# --- frame_delta ---------------------------------------------------------------


def test_identical_frames_have_no_delta():
    assert shots.frame_delta(BLACK, BLACK, W, H) == {
        "changed_bytes": 0, "at_least": False, "rows": [], "max_delta": 0}


def test_a_changed_pixel_is_counted_with_its_row_and_delta():
    d = shots.frame_delta(BLACK, with_pixel(1, 1, 200), W, H)
    assert d["changed_bytes"] == 1
    assert d["rows"] == [1, 1]
    assert d["max_delta"] == 200


def test_the_scan_stops_at_the_limit():
    d = shots.frame_delta(BLACK, bytes([9]) * (W * H * 3), W, H, limit=4)
    assert d["changed_bytes"] >= 4 and d["at_least"] is True


def test_frames_of_different_sizes_are_refused():
    with pytest.raises(ValueError, match="same size"):
        shots.frame_delta(BLACK, bytes(6), W, H)


# --- wait_changed --------------------------------------------------------------


def test_a_change_must_hold_across_two_polls():
    clock = Clock()
    # baseline, changed (a caret), back, changed, changed
    grab = frames((W, H, BLACK), (W, H, with_pixel(0, 0)), (W, H, BLACK),
                  (W, H, with_pixel(0, 0)), (W, H, with_pixel(0, 0)))
    out = shots.wait_changed(["args"], timeout=5, poll=0.1, grab=grab,
                             sleep=clock.sleep, clock=clock)
    assert out["changed"] is True
    assert out["change"]["changed_bytes"] == 1
    assert out["polls"] == 4


def test_a_timeout_reports_the_largest_change_seen():
    clock = Clock()
    grab = frames((W, H, BLACK), (W, H, with_pixel(0, 0)), (W, H, BLACK),
                  (W, H, BLACK), (W, H, BLACK), (W, H, BLACK), (W, H, BLACK))
    out = shots.wait_changed(["args"], timeout=0.5, poll=0.1, grab=grab,
                             sleep=clock.sleep, clock=clock)
    assert out["changed"] is False
    assert out["best"]["changed_bytes"] == 1
    assert "nothing stayed changed" in out["detail"]


def test_a_resized_capture_is_a_change():
    clock = Clock()
    grab = frames((W, H, BLACK), (3, 3, bytes(27)))
    out = shots.wait_changed(["args"], timeout=1, poll=0.1, grab=grab,
                             sleep=clock.sleep, clock=clock)
    assert out["changed"] is True and "changed size" in out["detail"]


# --- the tool ------------------------------------------------------------------


def stub_wait(monkeypatch, result):
    monkeypatch.setattr(shots, "wait_changed", lambda args, timeout, poll: dict(result))


def test_a_timeout_comes_back_with_the_region(monkeypatch):
    stub_wait(monkeypatch, {"changed": False, "waited_seconds": 0.5, "polls": 2,
                            "change": None, "best": {}, "detail": "nothing changed"})
    monkeypatch.setattr(srv.trust, "remember_seat", lambda: None)
    out = srv.region_changed(region="10,20,30x40", timeout=1, poll=0.1)
    assert out["changed"] is False
    assert out["geometry"] == [10, 20, 30, 40] and out["target"] == "region"


def test_a_change_is_delivered_as_a_capture(monkeypatch):
    stub_wait(monkeypatch, {"changed": True, "waited_seconds": 0.5, "polls": 2,
                            "change": {"changed_bytes": 9}, "best": {}, "detail": "landed"})
    seen = {}
    monkeypatch.setattr(srv, "_deliver_capture",
                        lambda **kw: seen.update(kw) or ["capture"])
    assert srv.region_changed(region="0,0 4x4", timeout=1, poll=0.1) == ["capture"]
    assert seen["region"] == "0,0 4x4"
    assert seen["extra"]["changed"] is True and seen["extra"]["geometry"] == [0, 0, 4, 4]


def test_a_monitor_change_delivers_the_waited_monitor(monkeypatch):
    # the wait is pinned to eDP-1 when it starts; if the human focuses another
    # monitor while it blocks (up to 300 s), the capture that confirms the
    # change must still be eDP-1's box, not the newly focused monitor's
    from hypranium import hyprctl

    edp = {"name": "eDP-1", "focused": True, "x": 0, "y": 0, "width": 1920, "height": 1080}
    hdmi = {"name": "HDMI-A-1", "focused": True, "x": 1920, "y": 0, "width": 1280, "height": 720}
    reads = iter([[edp], [dict(edp, focused=False), hdmi]])
    monkeypatch.setattr(hyprctl, "query", lambda what: next(reads))
    stub_wait(monkeypatch, {"changed": True, "waited_seconds": 0.5, "polls": 2,
                            "change": {"changed_bytes": 9}, "best": {}, "detail": "landed"})
    seen = {}
    monkeypatch.setattr(srv, "_deliver_capture", lambda **kw: seen.update(kw) or ["capture"])
    assert srv.region_changed(timeout=1, poll=0.1) == ["capture"]
    assert seen["region"] == "0,0 1920x1080"
    assert seen["extra"]["monitor"] == "eDP-1" and seen["extra"]["geometry"] == [0, 0, 1920, 1080]


def test_a_monitor_that_changed_scale_during_the_wait_is_recomputed(monkeypatch):
    # a scale or rotation change moves the monitor's logical box while the
    # wait blocks: delivering the box read at the start would show another
    # area under the pinned monitor's name
    from hypranium import hyprctl

    edp = {"name": "eDP-1", "focused": True, "x": 0, "y": 0, "width": 1920, "height": 1080}
    reads = iter([[edp], [dict(edp, scale=2.0)]])
    monkeypatch.setattr(hyprctl, "query", lambda what: next(reads))
    stub_wait(monkeypatch, {"changed": True, "waited_seconds": 0.5, "polls": 2,
                            "change": {"changed_bytes": 9}, "best": {}, "detail": "landed"})
    seen = {}
    monkeypatch.setattr(srv, "_deliver_capture", lambda **kw: seen.update(kw) or ["capture"])
    assert srv.region_changed(timeout=1, poll=0.1) == ["capture"]
    assert seen["region"] == "0,0 960x540"  # the box at scale 2, not the one waited on
    assert seen["extra"]["geometry"] == [0, 0, 960, 540]
    assert "layout changed" in seen["extra"]["note"]


def test_a_monitor_gone_during_the_wait_is_said(monkeypatch):
    from hypranium import hyprctl

    edp = {"name": "eDP-1", "focused": True, "x": 0, "y": 0, "width": 1920, "height": 1080}
    reads = iter([[edp], []])
    monkeypatch.setattr(hyprctl, "query", lambda what: next(reads))
    stub_wait(monkeypatch, {"changed": True, "waited_seconds": 0.5, "polls": 2,
                            "change": {"changed_bytes": 9}, "best": {}, "detail": "landed"})
    seen = {}
    monkeypatch.setattr(srv, "_deliver_capture", lambda **kw: seen.update(kw) or ["capture"])
    srv.region_changed(timeout=1, poll=0.1)
    assert seen["region"] == "0,0 1920x1080"  # the only box we can name
    assert "gone" in seen["extra"]["note"]


def test_a_failed_capture_keeps_the_change_evidence(monkeypatch):
    # the wait may have run for minutes to see the change: an error from the
    # confirming capture must not throw that away
    stub_wait(monkeypatch, {"changed": True, "waited_seconds": 0.5, "polls": 2,
                            "change": {"changed_bytes": 9}, "best": {"changed_bytes": 9},
                            "detail": "landed"})

    def boom(**kwargs):
        raise RuntimeError("grim failed")

    monkeypatch.setattr(srv, "_deliver_capture", boom)
    out = srv.region_changed(region="0,0 4x4", timeout=1, poll=0.1)
    assert out["changed"] is True and out["change"] == {"changed_bytes": 9}
    assert out["geometry"] == [0, 0, 4, 4]
    assert "grim failed" in out["capture_error"]
    assert "capture" in out["detail"] and "failed" in out["detail"]


def test_it_waits_off_the_tool_lock(monkeypatch):
    import contextlib

    seen = []

    @contextlib.contextmanager
    def released():
        seen.append("released")
        yield

    monkeypatch.setattr(srv, "_lock_released", released)
    stub_wait(monkeypatch, {"changed": False, "waited_seconds": 0.1, "polls": 1,
                            "change": None, "best": {}, "detail": "nothing"})
    monkeypatch.setattr(srv.trust, "remember_seat", lambda: None)
    srv.region_changed(region="0,0 4x4")
    assert seen == ["released"]


def test_no_region_waits_on_the_focused_monitor(monkeypatch):
    from hypranium import hyprctl

    monkeypatch.setattr(hyprctl, "query", lambda what: [
        {"name": "eDP-1", "focused": True, "x": 0, "y": 0, "width": 1920, "height": 1080}])
    seen = {}

    def wait(args, timeout, poll):
        seen["args"] = args
        return {"changed": False, "waited_seconds": 0.5, "polls": 1, "change": None,
                "best": {}, "detail": "nothing changed"}

    monkeypatch.setattr(shots, "wait_changed", wait)
    monkeypatch.setattr(srv.trust, "remember_seat", lambda: None)
    out = srv.region_changed(timeout=1, poll=0.1)
    assert seen["args"] == ["-o", "eDP-1"]
    assert out["monitor"] == "eDP-1" and out["geometry"] == [0, 0, 1920, 1080]


@pytest.mark.parametrize("kwargs", [{"timeout": 0.1}, {"timeout": 301}, {"poll": 0.01},
                                   {"poll": 6}])
def test_bad_waits_are_refused(kwargs):
    with pytest.raises(ValueError):
        srv.region_changed(**kwargs)


def test_the_wait_never_sleeps_past_its_timeout():
    clock = Clock()
    grab = frames((W, H, BLACK), (W, H, with_pixel(0, 0)), (W, H, with_pixel(0, 0)))
    out = shots.wait_changed(["args"], timeout=0.5, poll=5, grab=grab,
                             sleep=clock.sleep, clock=clock)
    assert out["changed"] is True
    assert clock.now == pytest.approx(0.5)  # the sleeps are clamped, not 5 + 5
