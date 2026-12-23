"""screen_record and frame_diff: wf-recorder as a fake process, ffmpeg as a
fake command runner, and the frame-analysis helpers directly. No compositor
and no real recording."""

import json
import shutil
import signal
import subprocess
from pathlib import Path

import pytest

from hypranium import record


class FakeRecorder:
    """A wf-recorder Popen: a pid, a poll, the signals it got, and a wait
    that ends the recording."""

    def __init__(self, pid=40001):
        self.pid = pid
        self.returncode = None
        self.signals = []
        self.killed = False

    def poll(self):
        return self.returncode

    def send_signal(self, sig):
        self.signals.append(sig)

    def wait(self, timeout=None):
        if self.returncode is None:
            self.returncode = 0
        return self.returncode

    def kill(self):
        self.killed = True
        self.returncode = -9


@pytest.fixture(autouse=True)
def clean(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(record, "_running", None)
    monkeypatch.setattr(record, "_last", None)
    monkeypatch.setattr(record.safety, "on_shutdown", lambda fn: None)


def fake_popen(monkeypatch, proc):
    seen = []

    def popen(argv, **kwargs):
        seen.append((argv, kwargs))
        return proc

    monkeypatch.setattr(record.subprocess, "Popen", popen)
    monkeypatch.setattr(record.shutil, "which", lambda name: f"/usr/bin/{name}")
    return seen


# --- screen_record -------------------------------------------------------------


def test_start_and_stop_one_recording(monkeypatch):
    proc = FakeRecorder()
    seen = fake_popen(monkeypatch, proc)
    out = record.start(target="region", region="10,20,30x40")
    path = Path(out["path"])
    assert out["recording"] is True and out["pid"] == proc.pid
    assert out["target"] == "region 10,20 30x40"
    argv = seen[0][0]
    assert argv[0] == "/usr/bin/wf-recorder"
    assert argv[1:3] == ["-f", str(path)]
    assert argv[3:] == ["-g", "10,20 30x40"]
    assert Path(str(path) + ".rec").read_text() == str(proc.pid)  # for a later cleanup
    with pytest.raises(record.RecordError, match="already recording"):
        record.start()

    path.write_bytes(b"video")
    done = record.stop()
    assert proc.signals == [signal.SIGINT]
    assert done["recording"] is False and done["path"] == str(path)
    assert done["bytes"] == 5 and done["seconds"] >= 0
    assert not Path(str(path) + ".log").exists()  # a clean recording keeps no log
    assert not Path(str(path) + ".rec").exists()
    assert record.last_recording() == path
    assert record.stop()["recording"] is False  # nothing recording is not an error


def test_no_wf_recorder_is_an_honest_refusal(monkeypatch):
    monkeypatch.setattr(record.shutil, "which", lambda name: None)
    with pytest.raises(record.RecordError, match="wf-recorder"):
        record.start()


def test_the_screen_target_names_the_focused_monitor(monkeypatch):
    monkeypatch.setattr(record.hyprctl, "query", lambda what: [
        {"name": "HDMI-A-1", "focused": False}, {"name": "eDP-1", "focused": True}])
    args, what = record._target_args("screen", "", "")
    assert args == ["-o", "eDP-1"] and "eDP-1" in what


def test_the_window_target_records_its_rect(monkeypatch):
    def query(what):
        if what == "activewindow":
            return {"address": "0x2"}
        return [{"address": "0x1", "at": [1, 2], "size": [30, 40], "class": "kitty"},
                {"address": "0x2", "at": [5, 6], "size": [7, 8], "class": "firefox"}]

    monkeypatch.setattr(record.hyprctl, "query", query)
    assert record._target_args("window", "", "active")[0] == ["-g", "5,6 7x8"]
    with pytest.raises(record.RecordError, match="not found"):
        record._target_args("window", "", "0xnope")


def test_stopping_with_nothing_written_reports_the_log(monkeypatch):
    proc = FakeRecorder()
    fake_popen(monkeypatch, proc)
    monkeypatch.setattr(record.hyprctl, "query", lambda what: [
        {"name": "eDP-1", "focused": True}])
    out = record.start()
    Path(str(out["path"]) + ".log").write_text("failed to connect to compositor\n")
    with pytest.raises(record.RecordError, match="failed to connect"):
        record.stop()


def test_a_recorder_orphaned_by_a_dead_server_is_cleaned_up(tmp_path, monkeypatch):
    # a SIGKILLed server cannot run its shutdown hook: the next start finds
    # the marker and stops a recorder that is still the one it names
    runtime = tmp_path / "rec"
    runtime.mkdir()
    (runtime / "rec-1.mp4.rec").write_text("4242")
    (runtime / "rec-2.mp4.rec").write_text("4243")
    (runtime / "rec-3.mp4.rec").write_text("not-a-pid")
    proc_root = tmp_path / "proc"
    (proc_root / "4242").mkdir(parents=True)
    (proc_root / "4242" / "cmdline").write_bytes(b"wf-recorder\0-f\0/tmp/rec/rec-1.mp4\0")
    (proc_root / "4243").mkdir()
    (proc_root / "4243" / "cmdline").write_bytes(b"firefox\0")  # the pid was reused
    killed = []
    monkeypatch.setattr(record.os, "kill", lambda pid, sig: killed.append((pid, sig)))
    assert record._clean_orphans(runtime, proc_root) == [4242]
    assert killed == [(4242, signal.SIGINT)]
    assert list(runtime.glob("*.rec")) == []


def test_a_recorder_that_ignores_sigint_is_killed(monkeypatch):
    proc = FakeRecorder()
    fake_popen(monkeypatch, proc)
    monkeypatch.setattr(record.hyprctl, "query", lambda what: [
        {"name": "eDP-1", "focused": True}])

    def wait(timeout=None):
        if not proc.killed:
            raise subprocess.TimeoutExpired("wf-recorder", timeout)
        return proc.returncode

    proc.wait = wait
    out = record.start()
    Path(out["path"]).write_bytes(b"x")
    done = record.stop()
    assert proc.killed is True and done["bytes"] == 1


def test_a_dry_run_starts_nothing(monkeypatch):
    monkeypatch.setenv("HYPRANIUM_DRYRUN", "1")
    monkeypatch.setattr(record.shutil, "which", lambda name: "/usr/bin/wf-recorder")
    monkeypatch.setattr(record.hyprctl, "query", lambda what: [
        {"name": "eDP-1", "focused": True}])
    spawned = []
    monkeypatch.setattr(record.subprocess, "Popen", lambda *a, **k: spawned.append(a))
    out = record.start()
    assert out["dry_run"] is True and spawned == []


def test_the_recorder_is_stopped_at_shutdown(monkeypatch):
    proc = FakeRecorder()
    fake_popen(monkeypatch, proc)
    registered = []
    monkeypatch.setattr(record.safety, "on_shutdown", registered.append)
    monkeypatch.setattr(record.hyprctl, "query", lambda what: [
        {"name": "eDP-1", "focused": True}])
    out = record.start()
    assert registered == [record._stop_quietly]
    Path(out["path"]).write_bytes(b"x")
    registered[0]()  # what the kill switch runs
    assert record._running is None and proc.signals == [signal.SIGINT]


def test_screen_record_refuses_while_the_session_is_locked(monkeypatch):
    # a lock's credential prompt (or the window behind it) must not be
    # recorded to disk, as screenshot refuses window captures while locked
    from hypranium import server as srv

    monkeypatch.setattr(srv.trust, "session_locked", lambda: "hyprlock")
    started = []
    monkeypatch.setattr(srv.record, "start", lambda **kw: started.append(kw))
    with pytest.raises(srv.trust.TrustError, match="locked"):
        srv.screen_record("start")
    assert started == []


def test_screen_record_guards_a_window_target(monkeypatch):
    from hypranium import server as srv

    monkeypatch.setattr(srv.trust, "session_locked", lambda: None)
    client = {"address": "0xa", "class": "hyprpolkitagent", "at": [0, 0], "size": [10, 10],
              "workspace": {"id": 1}}
    monkeypatch.setattr(srv, "_resolve_window", lambda window: client)
    guarded = []
    monkeypatch.setattr(srv.trust, "guard_client", lambda c: guarded.append("confine"))

    def auth(c, allow_auth):
        guarded.append("auth")
        raise srv.trust.TrustError("an authentication dialog")

    monkeypatch.setattr(srv.trust, "guard_auth_client", auth)
    with pytest.raises(srv.trust.TrustError, match="authentication dialog"):
        srv.screen_record("start", target="window", window="0xa")
    assert guarded == ["confine", "auth"]


# --- frame_diff helpers --------------------------------------------------------


def test_parse_probe_derives_frames_when_the_container_has_none():
    info = record.parse_probe({"streams": [{"width": 1280, "height": 720,
                                            "avg_frame_rate": "30/1"}],
                               "format": {"duration": "10.0"}})
    assert info == {"width": 1280, "height": 720, "fps": 30.0, "frames": 300,
                    "duration": 10.0}


def test_parse_probe_reads_the_reported_frame_count():
    info = record.parse_probe({"streams": [{"width": 2, "height": 2, "nb_frames": "7",
                                            "avg_frame_rate": "30000/1001"}],
                               "format": {"duration": "0.2"}})
    assert info["frames"] == 7
    assert info["fps"] == pytest.approx(29.97, rel=1e-3)


def test_parse_probe_prefers_the_packet_count_over_the_duration():
    # a fragmented mp4 has no nb_frames; its packet count is exact (demux
    # only) where the duration estimate can overshoot: a longer audio track,
    # or rounding, would name frames the clip does not have
    info = record.parse_probe({"streams": [{"width": 10, "height": 10,
                                            "avg_frame_rate": "10/1",
                                            "nb_read_packets": "97"}],
                               "format": {"duration": "10.5"}})
    assert info["frames"] == 97


def test_parse_probe_ignores_an_unreadable_count():
    info = record.parse_probe({"streams": [{"nb_frames": "N/A",
                                            "nb_read_packets": "12"}],
                               "format": {"duration": "1"}})
    assert info["frames"] == 12


def test_parse_probe_survives_a_garbage_rate():
    info = record.parse_probe({"streams": [{"avg_frame_rate": "N/A"}],
                               "format": {"duration": "1"}})
    assert info["fps"] == 0.0 and info["frames"] == 0


def test_picks_spans_the_clip_without_repeats():
    assert record.picks(100, 4) == [0, 33, 66, 99]
    assert record.picks(3, 6) == [0, 1, 2]  # a short clip has fewer frames than tiles
    assert record.picks(100, 4, 10, 20) == [10, 13, 17, 20]


def test_picks_never_names_a_frame_past_the_end():
    # a --to-frame past the clip, and a --from-frame past it: the sheet only
    # holds frames that exist, and the range stays lo <= hi
    assert record.picks(100, 12, 0, 200) == record.picks(100, 12)
    assert record.picks(100, 12, 120) == [99]
    assert all(0 <= n <= 99 for n in record.picks(100, 50, 90, 300))


def test_sheet_filter_selects_and_tiles():
    vf = record.sheet_filter([0, 50], 2, 1)
    assert "select=eq(n\\,0)+eq(n\\,50)" in vf
    assert vf.endswith("tile=2x1")


def test_parse_motion_reads_only_yavg_numbers():
    text = ("frame:0 pts:0\n"
            "lavfi.signalstats.YAVG=1.50\n"
            "lavfi.signalstats.YAVG=not-a-number\n"
            "junk\n"
            "lavfi.signalstats.YAVG=3\n")
    assert record.parse_motion(text) == [1.5, 3.0]


def test_summarise_counts_duplicates_and_estimates_the_source_rate():
    # one new frame every other captured one: the source at half the rate
    out = record.summarise([5, 0, 5, 0, 5, 0, 5, 0], 60)
    assert out["duplicate_frames"] == 4
    assert out["duplicate_pct"] == 50
    assert out["source_fps_estimate"] == 30


def test_smoothness_tells_steady_from_uneven():
    steady = record.smoothness([2, 2, 2, 2, 2])
    assert steady["steady"] is True and steady["jerk_ratio"] == 0
    jumpy = record.smoothness([5, 0, 5, 0, 5])
    assert jumpy["steady"] is False and jumpy["jerk_ratio"] > 1
    assert record.smoothness([1, 2]) == {}  # too short to say


def test_the_series_is_decimated_not_whole():
    out = record.smoothness([1.0] * (record.SERIES_MAX * 3))
    assert len(out["series"]) <= record.SERIES_MAX


# --- frame_diff ----------------------------------------------------------------


def test_frame_diff_builds_a_sheet_and_a_motion_summary(tmp_path, monkeypatch):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    monkeypatch.setattr(record.shutil, "which", lambda name: f"/usr/bin/{name}")
    commands = []

    class Done:
        def __init__(self, out=""):
            self.returncode, self.stdout, self.stderr = 0, out, ""

    def fake_run(argv, **kwargs):
        commands.append(argv)
        if argv[0] == "ffprobe":
            return Done(json.dumps({"streams": [{"width": 64, "height": 32,
                                                "avg_frame_rate": "10/1"}],
                                    "format": {"duration": "1.0"}}))
        if "metadata=print" in " ".join(argv):
            # a bare name, written in the out dir the command runs in
            name = argv[argv.index("-vf") + 1].split("file=", 1)[1]
            stats = Path(kwargs.get("cwd") or ".") / name
            stats.write_text("\n".join(f"lavfi.signalstats.YAVG={v}"
                                       for v in [0, 4, 0, 4, 0]))
        else:
            Path(argv[-1]).write_bytes(b"png")
        return Done()

    monkeypatch.setattr(record.subprocess, "run", fake_run)
    out = record.frame_diff(str(video), cols=2, rows=2)
    assert out["source"]["frames"] == 10
    assert Path(out["sheet"]).is_file()
    assert [t["frame"] for t in out["tiles"]] == [0, 3, 6, 9]
    assert out["motion"]["duplicate_frames"] == 3
    assert out["next_step"].startswith("read ")
    assert commands[0][0] == "ffprobe"
    assert "-count_packets" in commands[0]  # an exact count where duration is only an estimate
    motion_cmd = next(argv for argv in commands if "metadata=print" in " ".join(argv))
    assert "file=motion.txt" in motion_cmd[motion_cmd.index("-vf") + 1]  # no path in it


needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="needs ffmpeg and ffprobe",
)


@needs_ffmpeg
def test_a_real_ffmpeg_run_with_separators_in_the_out_dir(tmp_path):
    # the stats file is written by name in its own dir, so a ':' (which an
    # option value splits on), a ',', brackets and a quote in the directory
    # cannot break the filtergraph. Real ffmpeg, a generated clip.
    video = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc=size=32x24:rate=10:duration=1", "-pix_fmt", "yuv420p",
                    str(video)], check=True)
    out = tmp_path / "it's, a: [dir]"
    report = record.frame_diff(str(video), cols=2, rows=1, out_dir=str(out))
    assert Path(report["sheet"]).is_file()
    assert (out / "motion.txt").is_file()
    assert report["motion"]["peak"] > 0  # testsrc moves


@pytest.mark.parametrize("cols, rows", [(0, 3), (3, 0), (9, 1), (1, 9)])
def test_the_sheet_is_bounded_in_both_dimensions(tmp_path, cols, rows):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    with pytest.raises(ValueError, match="1 to 8"):
        record.frame_diff(str(video), cols=cols, rows=rows)


def test_frame_diff_needs_a_video(monkeypatch):
    monkeypatch.setattr(record, "_last", None)
    with pytest.raises(record.RecordError, match="pass video"):
        record.frame_diff()


def test_frame_diff_needs_ffmpeg(tmp_path, monkeypatch):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    monkeypatch.setattr(record.shutil, "which", lambda name: None)
    with pytest.raises(record.RecordError, match="ffmpeg"):
        record.frame_diff(str(video))


def test_the_tool_returns_the_sheet_as_an_image(tmp_path, monkeypatch):
    from hypranium import server as srv

    sheet = tmp_path / "sheet.png"
    sheet.write_bytes(b"png")
    monkeypatch.setattr(record, "frame_diff",
                        lambda *a: {"sheet": str(sheet), "motion": {}})
    blocks = srv.frame_diff()
    assert blocks[0].type == "image"
    assert '"sheet"' in blocks[1].text


def test_screen_record_notes_its_action_on_the_feed(monkeypatch):
    # @_acting: an acting call marks the kept event feed, so a later wait does
    # not answer with what this call caused
    from hypranium import server as srv

    noted = []
    monkeypatch.setattr(srv, "_note_action", lambda: noted.append(True) or (None, set()))
    monkeypatch.setattr(srv, "_undo_action", lambda before: None)
    monkeypatch.setattr(srv.trust, "session_locked", lambda: None)
    monkeypatch.setattr(srv.record, "start", lambda **kw: {"recording": True})
    srv.screen_record("start")
    assert noted == [True]


def test_an_orphan_that_cannot_be_signalled_is_kept_for_retry(tmp_path, monkeypatch):
    runtime = tmp_path / "rec"
    runtime.mkdir()
    marker = runtime / "rec-1.mp4.rec"
    marker.write_text("4242")
    proc_root = tmp_path / "proc"
    (proc_root / "4242").mkdir(parents=True)
    (proc_root / "4242" / "cmdline").write_bytes(b"wf-recorder\0-f\0/tmp/rec/rec-1.mp4\0")

    def denied(pid, sig):
        raise PermissionError(pid, "denied")

    monkeypatch.setattr(record.os, "kill", denied)
    assert record._clean_orphans(runtime, proc_root) == []
    assert marker.exists()  # not forgotten: the next start tries again
