"""window_layout: the read-only report of where the windows are."""

from hypranium import hyprctl
from hypranium import server as srv

MONITORS = [
    {"name": "eDP-1", "x": 0, "y": 0, "width": 1920, "height": 1080, "scale": 1.0,
     "activeWorkspace": {"id": 1, "name": "1"}},
    {"name": "HDMI-1", "x": 1920, "y": 0, "width": 1280, "height": 720, "scale": 1.0,
     "activeWorkspace": {"id": 2, "name": "2"}},
]


def client(addr, at, size, ws=1, **kw):
    return {"address": addr, "class": "kitty", "title": f"t{addr}", "at": at, "size": size,
            "workspace": {"id": ws, "name": str(ws)}, "mapped": True, **kw}


def test_windows_are_listed_with_their_monitor_and_rect():
    out = hyprctl.layout_from(
        [client("0x1", [10, 20], [300, 200]),
         client("0x2", [2000, 10], [100, 100], ws=2)],
        MONITORS,
    )
    first, second = out["windows"]
    assert first["monitor"] == "eDP-1" and first["at"] == [10, 20]
    assert first["size"] == [300, 200] and first["workspace"] == 1
    assert second["monitor"] == "HDMI-1"
    assert out["monitors"][0]["geometry"] == [0, 0, 1920, 1080]
    assert out["monitors"][1]["active_workspace"] == 2


def test_unmapped_windows_are_left_out():
    out = hyprctl.layout_from([client("0x1", [0, 0], [10, 10], mapped=False)], MONITORS)
    assert out["windows"] == []


def test_two_windows_sharing_pixels_on_one_workspace_are_reported():
    out = hyprctl.layout_from(
        [client("0x1", [0, 0], [100, 100]), client("0x2", [50, 50], [100, 100]),  # 50x50
         client("0x3", [500, 500], [10, 10])],  # no overlap
        MONITORS,
    )
    assert out["overlapping"] == [
        {"windows": ["0x1", "0x2"], "workspace": 1, "area": 50 * 50}]


def test_windows_on_different_workspaces_do_not_overlap():
    out = hyprctl.layout_from(
        [client("0x1", [0, 0], [100, 100]), client("0x2", [0, 0], [100, 100], ws=2)],
        MONITORS,
    )
    assert out["overlapping"] == []


def test_a_fullscreen_window_overlaps_by_design():
    out = hyprctl.layout_from(
        [client("0x1", [0, 0], [100, 100], fullscreen=2),
         client("0x2", [0, 0], [100, 100])],
        MONITORS,
    )
    assert out["overlapping"] == []
    assert out["windows"][0]["fullscreen"] is True


def test_a_window_taller_than_its_monitor_still_belongs_to_it():
    # its centre lies off every monitor, most of its pixels do not
    out = hyprctl.layout_from([client("0x1", [0, 500], [100, 2000])], MONITORS)
    assert out["windows"][0]["monitor"] == "eDP-1"
    assert out["windows"][0]["off_screen"] is False


def test_windows_outside_every_monitor_are_off_screen():
    out = hyprctl.layout_from(
        [client("0x1", [4000, 4000], [100, 100]), client("0x2", [10, 10], [100, 100])],
        MONITORS,
    )
    assert out["off_screen"] == ["0x1"]
    assert [w["off_screen"] for w in out["windows"]] == [True, False]


def test_the_tool_is_one_batched_read(monkeypatch):
    seen = {}

    def batch(cmds):
        seen["cmds"] = cmds
        return [[client("0x1", [0, 0], [10, 10])], MONITORS]

    monkeypatch.setattr(hyprctl, "batch_query", batch)
    monkeypatch.setattr(srv.trust, "remember_seat", lambda: None)
    out = srv.window_layout()
    assert seen["cmds"] == ["clients", "monitors"]
    assert out["windows"][0]["address"] == "0x1"


def test_tabs_of_one_group_do_not_overlap():
    out = hyprctl.layout_from(
        [client("0x1", [0, 0], [100, 100], grouped=["0x1", "0x2"]),
         client("0x2", [0, 0], [100, 100], grouped=["0x1", "0x2"])],
        MONITORS,
    )
    assert out["overlapping"] == []


def test_a_maximized_window_is_named_and_does_not_overlap():
    out = hyprctl.layout_from(
        [client("0x1", [0, 0], [100, 100], fullscreen=1),
         client("0x2", [0, 0], [100, 100])],
        MONITORS,
    )
    assert out["overlapping"] == []
    assert out["windows"][0]["maximized"] is True
    assert out["windows"][0]["fullscreen"] is False
