"""Record the screen, and read a recording back as frames a model can use.

`screen_record` runs wf-recorder on Hyprland - the focused monitor, a region,
or a window's rect - and stops it on request, finalising the mp4. `frame_diff`
turns a recording into a contact sheet and a per-frame motion trace with
ffmpeg/ffprobe: the two things a language model can actually perceive from a
video (it cannot watch one), plus numbers a human eyeballing a clip cannot
measure reliably - duplicate frames, stutter, the source's real repaint rate.

The frame analysis is ported from deskwright's frames.py
(https://github.com/tristanmuzzu/deskwright), Copyright 2026 deskwright
contributors, licensed under the Apache License 2.0
(http://www.apache.org/licenses/LICENSE-2.0): the motion trace via
tblend/signalstats, the duplicate-frame and jerk-ratio summary, the evenly
spaced contact sheet. The wiring around ffmpeg is hypranium's own. See
THIRD_PARTY_NOTICES.md for the license text.
"""

from __future__ import annotations

import contextlib
import itertools
import json
import os
import shutil
import signal
import subprocess
import time
from pathlib import Path
from typing import Any

from hypranium import hyprctl, journal, safety
from hypranium import screenshot as capture


class RecordError(RuntimeError):
    """Recording refused or failed: a missing tool, nothing recording, an
    unreadable file."""


# --- paths ---------------------------------------------------------------------


def recordings_dir() -> Path:
    """Where recordings go by default: the runtime dir, like captures. A
    nested session removes its runtime dir at shutdown, so pass an explicit
    path to keep a recording."""
    return Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "hypranium" / "recordings"


_last: Path | None = None


def last_recording() -> Path | None:
    """The recording this process finished last, which frame_diff reads when
    it is given no video."""
    return _last


# --- recording -----------------------------------------------------------------


class Recorder:
    """One wf-recorder process. stop() sends SIGINT, which is how wf-recorder
    finalises the mp4: SIGKILL leaves a file no player opens."""

    def __init__(self, proc: subprocess.Popen[Any], path: Path, log: Path,
                 what: str) -> None:
        self.proc, self.path, self.log, self.what = proc, path, log, what
        self.started = time.monotonic()

    def stop(self, timeout: float = 10.0) -> dict[str, Any]:
        proc = self.proc
        if proc.poll() is None:
            proc.send_signal(signal.SIGINT)
            try:
                proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        seconds = round(time.monotonic() - self.started, 1)
        tail = _log_tail(self.log)
        if not self.path.exists() or self.path.stat().st_size == 0:
            raise RecordError(f"wf-recorder wrote nothing to {self.path}{tail}")
        out: dict[str, Any] = {
            "recording": False,
            "path": str(self.path),
            "bytes": self.path.stat().st_size,
            "seconds": seconds,
            "target": self.what,
        }
        if proc.returncode not in (0, -signal.SIGINT):
            out["warning"] = (f"wf-recorder exited with code {proc.returncode}{tail}: "
                              "the file may be cut short")
        else:
            with contextlib.suppress(OSError):
                self.log.unlink()
        return out


def _marker(path: Path) -> Path:
    """Where a recording's recorder pid is kept while it runs: the shutdown
    hook removes it, a SIGKILLed server leaves it for the next start."""
    return path.with_name(path.name + ".rec")


def _clean_orphans(directory: Path, proc_root: Path = Path("/proc")) -> list[int]:
    """Recorders left running by a server that died without its shutdown path
    (SIGKILL). A marker next to the recording names the pid, and it is only
    signalled when its command line still names that recording, so a reused
    pid is never killed. SIGINT makes wf-recorder finalise the file. Returns
    the pids signalled."""
    signalled = []
    for marker in sorted(directory.glob("*.rec")):
        try:
            pid = int(marker.read_text().strip())
            cmdline = (proc_root / str(pid) / "cmdline").read_bytes()
        except (OSError, ValueError):
            marker.unlink(missing_ok=True)
            continue
        name = marker.name.removesuffix(".rec").encode()
        if b"wf-recorder" in cmdline and name in cmdline:
            try:
                os.kill(pid, signal.SIGINT)
            except OSError:
                continue  # keep the marker: an orphan not signalled is retried next start
            signalled.append(pid)
        marker.unlink(missing_ok=True)
    return signalled


def _log_tail(path: Path, lines: int = 4) -> str:
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return ""
    tail = [ln.strip() for ln in text.splitlines() if ln.strip()][-lines:]
    return f": {' | '.join(tail)}" if tail else ""


def _window_client(window: str) -> dict[str, Any]:
    active = (hyprctl.query("activewindow") or {}).get("address")
    target = active if window == "active" else window
    if not target:
        raise RecordError("no active window to record")
    for c in hyprctl.query("clients"):
        if c.get("address") == target:
            return c
    raise RecordError(f"window {target!r} not found: read the desktop state for addresses")


def _focused_monitor() -> dict[str, Any]:
    monitors = hyprctl.query("monitors")
    m = next((m for m in monitors if m.get("focused")), monitors[0] if monitors else None)
    if m is None:
        raise RecordError("Hyprland reports no monitor to record")
    return m


def _target_args(target: str, region: str, window: str) -> tuple[list[str], str]:
    """wf-recorder's arguments for what to record, and a one-line name."""
    if target == "region":
        x, y, w, h = capture.parse_region(region)
        return ["-g", f"{x},{y} {w}x{h}"], f"region {x},{y} {w}x{h}"
    if target == "window":
        c = _window_client(window)
        x, y = c["at"]
        w, h = c["size"]
        return (["-g", f"{x},{y} {w}x{h}"],
                f"window {c['address']} ({c.get('class', '')}) at {x},{y} {w}x{h}")
    m = _focused_monitor()
    return ["-o", str(m["name"])], f"monitor {m['name']}"


_running: Recorder | None = None


def start(path: str = "", target: str = "screen", region: str = "",
          window: str = "") -> dict[str, Any]:
    """Start recording (one at a time per process). `target`: screen (the
    focused monitor), region ("x,y,WxH") or window (a window's rect, which
    follows the rect, not the window). The recorder is stopped at shutdown."""
    global _running
    if _running is not None:
        raise RecordError(f"already recording to {_running.path}: stop it first "
                          "(screen_record action='stop')")
    target = (target or "screen").strip().lower()
    if target not in ("screen", "region", "window"):
        raise ValueError(f"target {target!r}: use screen, region or window")
    exe = shutil.which("wf-recorder")
    if exe is None:
        raise RecordError("wf-recorder not found, so nothing can be recorded: install "
                          "wf-recorder (Hyprland's screen recorder)")
    args, what = _target_args(target, region, window)
    out = Path(path).expanduser() if path.strip() else (
        recordings_dir() / f"rec-{int(time.time() * 1000)}.mp4")
    if out.suffix.lower() not in (".mp4", ".mkv", ".webm"):
        out = out.with_suffix(".mp4")
    if journal.dry_run():
        return {"dry_run": True, "recording": False, "path": str(out), "target": what,
                "detail": f"would record {what} to {out} with wf-recorder {' '.join(args)}"}
    out.parent.mkdir(parents=True, exist_ok=True)
    _clean_orphans(out.parent)  # a server killed with SIGKILL left its recorder running
    log = out.with_name(out.name + ".log")
    fd = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        proc = subprocess.Popen(
            [exe, "-f", str(out), *args],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=fd,
        )
    finally:
        os.close(fd)  # the child keeps its own copy
    _running = Recorder(proc, out, log, what)
    with contextlib.suppress(OSError):
        _marker(out).write_text(str(proc.pid))
    safety.on_shutdown(_stop_quietly)  # a dead server must not leave it recording
    return {"recording": True, "path": str(out), "pid": proc.pid, "target": what,
            "detail": "recording; call screen_record action='stop' to finish the file"}


def stop(timeout: float = 10.0) -> dict[str, Any]:
    """Finish the recording and keep the file. Nothing recording is not an
    error: it says so and writes nothing."""
    global _running, _last
    if _running is None:
        return {"recording": False, "path": "",
                "detail": "nothing was being recorded; no file was written"}
    rec, _running = _running, None
    out = rec.stop(timeout)
    _last = rec.path
    with contextlib.suppress(OSError):
        _marker(rec.path).unlink(missing_ok=True)
    return out


def _stop_quietly() -> None:
    """The shutdown path: finish the recording if one runs, never raise."""
    with contextlib.suppress(Exception):
        stop(timeout=2.0)


# --- frames --------------------------------------------------------------------
#
# The numbers below are deskwright's frames.py (Apache-2.0), measured there:
# a delta under _STILL is a frame identical to the one before it, and a
# jerk ratio at _STEADY separates steady motion from dropped frames.

_STILL = 0.05  # a tblend YAVG below this is a duplicate frame
_STEADY = 1.0  # jerk ratio under this: consecutive deltas are close (even)
SERIES_MAX = 120  # deltas handed back in the series


def parse_probe(d: dict[str, Any]) -> dict[str, Any]:
    """{width, height, fps, frames, duration} from ffprobe's JSON. nb_frames is
    exact when the container has it; a fragmented mp4 does not, so the packet
    count (demux only, no decode) is used next: the duration estimate can
    overshoot (a longer audio track, rounding) and name frames the clip does
    not have (reading N/A as 0 made every tile frame 0, a sheet of identical
    images)."""
    s = (d.get("streams") or [{}])[0]
    try:
        num, den = (int(x) for x in str(s.get("avg_frame_rate") or "0/0").split("/"))
        fps = num / den if den else 0.0
    except (ValueError, ZeroDivisionError):
        fps = 0.0

    def count(key: str) -> int:
        try:
            return int(s.get(key) or 0)
        except (TypeError, ValueError):
            return 0

    duration = float((d.get("format") or {}).get("duration") or 0)
    frames = count("nb_frames") or count("nb_read_packets") or round(duration * fps)
    return {"width": int(s.get("width") or 0), "height": int(s.get("height") or 0),
            "fps": fps, "frames": frames, "duration": duration}


def picks(frames: int, count: int, lo: int = 0, hi: int | None = None) -> list[int]:
    """`count` frame numbers evenly spaced across [lo, hi], first and last
    included, without repeats (a short clip has fewer distinct frames than
    tiles). Clamped to the frames that exist: a range past the end cannot
    name a frame the clip does not have."""
    last = max(frames - 1, 0)
    hi = last if hi is None else min(max(hi, 0), last)
    lo = min(max(lo, 0), hi)
    span = hi - lo
    nums = [lo + round(i * span / max(count - 1, 1)) for i in range(count)]
    return list(dict.fromkeys(nums))


def sheet_filter(nums: list[int], cols: int, rows: int, tile_width: int = 320) -> str:
    """The ffmpeg -vf for a contact sheet: just the picked frames, scaled,
    tiled row by row."""
    select = "+".join(f"eq(n\\,{n})" for n in nums)
    return f"select={select},scale={tile_width}:-1,tile={cols}x{rows}"


def parse_motion(text: str) -> list[float]:
    """The per-frame mean absolute differences from ffmpeg's
    metadata=print output (lavfi.signalstats.YAVG lines)."""
    values = []
    for line in text.splitlines():
        if "YAVG" in line:
            with contextlib.suppress(IndexError, ValueError):
                values.append(float(line.rsplit("=", 1)[1]))
    return values


def smoothness(motion: list[float]) -> dict[str, Any]:
    """Whether frames arrived EVENLY, which peak and mean cannot say: the
    mean change between consecutive deltas (jerk), normalised by the mean
    delta. A steady pan scores low whatever its speed; dropped or repeated
    frames score high. Thresholds and the decimated series are deskwright's
    (_smoothness, Apache-2.0)."""
    if len(motion) < 3:
        return {}
    jerks = [abs(b - a) for a, b in itertools.pairwise(motion)]
    mean_delta = sum(motion) / len(motion)
    ratio = round((sum(jerks) / len(jerks)) / mean_delta, 2) if mean_delta else 0.0
    step = max(1, -(-len(motion) // SERIES_MAX))  # ceiling: series stays under SERIES_MAX
    return {
        "jerk_ratio": ratio,
        "steady": ratio < _STEADY,
        "series_step": step,
        "series": [round(v, 2) for v in motion[::step]],
        "reading": ("steady - consecutive frame deltas are close to each other"
                    if ratio < _STEADY else
                    "uneven - consecutive frame deltas jump around, which is what "
                    "dropped or repeated frames look like"),
    }


def summarise(motion: list[float], fps: float) -> dict[str, Any]:
    """The few numbers worth reporting from the per-frame deltas: peak, mean,
    duplicate frames (and so the source's real repaint rate, from the spacing
    between them), and the smoothness reading."""
    if not motion:
        return {}
    still = [i for i, v in enumerate(motion) if v < _STILL]
    gaps = [b - a for a, b in itertools.pairwise(still)]
    source_fps = None
    if gaps:
        period = max(set(gaps), key=gaps.count)
        if period > 1 and fps:
            source_fps = round(fps / period)
    out: dict[str, Any] = {
        "peak": round(max(motion), 2),
        "mean": round(sum(motion) / len(motion), 2),
        "duplicate_frames": len(still),
        "duplicate_pct": round(len(still) / len(motion) * 100),
        # None means the source kept up with the capture rate.
        "source_fps_estimate": source_fps,
    }
    out.update(smoothness(motion))
    return out


def _run_checked(argv: list[str], cwd: Path | None = None) -> str:
    """One ffmpeg/ffprobe command; its own error line on failure, never a
    traceback out of the tool."""
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=120,
                              check=False, cwd=cwd)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RecordError(f"{argv[0]} could not run: {exc}") from exc
    if done.returncode != 0:
        raise RecordError(f"{argv[0]} failed ({done.returncode}): "
                          f"{(done.stderr or done.stdout).strip()[:300]}")
    return done.stdout


def probe(path: Path) -> dict[str, Any]:
    out = _run_checked([
        "ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets",
        "-show_entries", "stream=nb_frames,nb_read_packets,width,height,avg_frame_rate",
        "-show_entries", "format=duration", "-of", "json", str(path),
    ])
    try:
        return parse_probe(json.loads(out))
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        raise RecordError(f"ffprobe's reply for {path} is unreadable: {exc}") from exc


def frame_diff(video: str = "", cols: int = 4, rows: int = 3,
               from_frame: int | None = None, to_frame: int | None = None,
               out_dir: str = "") -> dict[str, Any]:
    """Analyse a recording: a contact sheet of evenly spaced frames (one image
    to read, not a video), and the motion trace summary. `video`: a path
    (default: the recording this process finished last). `from_frame`/
    `to_frame` narrow the sheet to a dense slice."""
    src = Path(video).expanduser() if video.strip() else _last
    if src is None:
        raise RecordError("pass video: the recording to read (this process recorded none)")
    if not src.is_file():
        raise RecordError(f"{src} is not a file")
    src = src.resolve()  # the motion pass runs in the out dir, so -i must not be relative
    if not (1 <= cols <= 8 and 1 <= rows <= 8):
        raise ValueError(f"{cols}x{rows} tiles: cols and rows are each 1 to 8")
    if from_frame is not None and to_frame is not None and to_frame < from_frame:
        raise ValueError(f"to_frame {to_frame} is before from_frame {from_frame}")
    for exe in ("ffmpeg", "ffprobe"):
        if shutil.which(exe) is None:
            raise RecordError(f"{exe} not found: reading a recording needs ffmpeg "
                              "(install ffmpeg)")
    info = probe(src)
    if not info["frames"]:
        raise RecordError(f"ffprobe reads no video frames in {src}")
    outdir = Path(out_dir).expanduser() if out_dir.strip() else (
        recordings_dir() / f"{src.stem}-frames")
    nums = picks(info["frames"], cols * rows, from_frame or 0, to_frame)
    dense = from_frame is not None
    sheet = outdir / ("dense_sheet.png" if dense else "contact_sheet.png")
    stats = outdir / "motion.txt"
    plan = {
        "video": str(src),
        "source": {k: (round(v, 2) if isinstance(v, float) else v) for k, v in info.items()},
        "sheet": str(sheet),
        "tiles": [{"tile": i, "frame": n,
                   "t": round(n / info["fps"], 2) if info["fps"] else 0}
                  for i, n in enumerate(nums)],
    }
    if journal.dry_run():
        return {**plan, "dry_run": True, "motion": {},
                "detail": f"would extract {len(nums)} frame(s) into {sheet} and trace motion"}
    outdir.mkdir(parents=True, exist_ok=True)
    _run_checked(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vf",
                  sheet_filter(nums, cols, rows), "-frames:v", "1", str(sheet)])
    # The stats file is a bare name, run in its own dir: a path interpolated
    # into the filtergraph has three levels of ffmpeg escaping (graph, option
    # value with its ':' separator, file), and a directory with a ':' in it
    # cannot be made to work reliably. Nothing but a plain name goes in.
    _run_checked(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vf",
                  "tblend=all_mode=difference,signalstats,"
                  f"metadata=print:key=lavfi.signalstats.YAVG:file={stats.name}",
                  "-f", "null", "-"], cwd=outdir)
    motion = summarise(parse_motion(stats.read_text(errors="replace")), info["fps"])
    return {
        **plan,
        "motion": motion,
        "next_step": f"read {sheet}: it is the frames tiled, row by row; never read the mp4",
    }
