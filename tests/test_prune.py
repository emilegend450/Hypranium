import os
import time
from pathlib import Path

from hypranium import server


def _older(path: Path, seconds: float) -> None:
    """Set a file's mtime into the past, as a capture that has been there a while."""
    stamp = time.time() - seconds
    os.utime(path, (stamp, stamp))


def test_prune_keeps_newest_20(tmp_path):
    for i in range(25):
        path = tmp_path / f"shot-{1000 + i}.png"
        path.write_bytes(b"x")
        _older(path, 601)  # past a shot's TTL: prunable
    (tmp_path / "unrelated.txt").write_text("keep me")

    server._prune_shots(tmp_path)

    remaining = sorted(p.name for p in tmp_path.glob("shot-*.png"))
    assert len(remaining) == 20
    assert remaining[0] == "shot-1005.png"  # five oldest gone
    assert (tmp_path / "unrelated.txt").exists()


def test_prune_keeps_a_fresh_capture_of_another_process(tmp_path):
    # a nested server and a live one share the host runtime dir: the oldest
    # name may be the file the other process handed to its agent a moment ago
    theirs = tmp_path / "shot-1000.png"
    theirs.write_bytes(b"x")
    _older(theirs, 5)
    for i in range(25):
        path = tmp_path / f"shot-{2000 + i}.png"
        path.write_bytes(b"x")
        _older(path, 1)

    server._prune_shots(tmp_path)

    assert theirs.exists()  # young, though outside the newest 20 by name
    assert len(list(tmp_path.glob("shot-*.png"))) == 26


def test_prune_noop_under_limit(tmp_path):
    for i in range(3):
        (tmp_path / f"shot-{i}.png").write_bytes(b"x")
    server._prune_shots(tmp_path)
    assert len(list(tmp_path.glob("shot-*.png"))) == 3


def _file_mode(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("HYPRANIUM_SCREENSHOT_MODE", "file")
    return tmp_path / "hypranium"


def test_captures_packaged_in_one_millisecond_get_their_own_files(tmp_path, monkeypatch):
    runtime = _file_mode(tmp_path, monkeypatch)
    monkeypatch.setattr(server.time, "time", lambda: 1_800_000_000.123)
    paths = []
    for i in range(3):
        meta = {"format": "png"}
        server._package(f"crop {i}".encode(), meta)
        paths.append(Path(meta["path"]))
    assert len(set(paths)) == 3
    for i, path in enumerate(paths):
        assert path.name.startswith("shot-1800000000123-") and path.suffix == ".png"
        assert path.read_bytes() == f"crop {i}".encode()  # none overwrote another
    assert sorted(runtime.glob("shot-*.*")) == paths  # oldest first, for the pruning


def test_a_name_another_process_took_is_skipped(tmp_path, monkeypatch):
    runtime = _file_mode(tmp_path, monkeypatch)
    runtime.mkdir(parents=True)
    monkeypatch.setattr(server.time, "time", lambda: 1_800_000_000.5)
    taken = server._new_shot_path(runtime, "png")
    monkeypatch.setattr(server, "_shot_count", iter([int(taken.stem.rsplit("-", 1)[1]), 7]))
    assert server._new_shot_path(runtime, "png").name == "shot-1800000000500-000007.png"


def test_pruning_keeps_the_newest_captures(tmp_path, monkeypatch):
    runtime = _file_mode(tmp_path, monkeypatch)
    calls = 0

    def clock() -> float:
        # two reads a millisecond; never runs out (pruning reads it too), and
        # far ahead of the files' real mtimes, so every capture is past its TTL
        nonlocal calls
        calls += 1
        return (1_800_000_000_000 + calls // 2) / 1000

    monkeypatch.setattr(server.time, "time", clock)
    made = []
    for _ in range(25):
        meta = {"format": "jpeg"}
        server._package(b"\xff\xd8jpeg", meta)
        made.append(Path(meta["path"]).name)
    left = sorted(p.name for p in runtime.glob("shot-*.*"))
    assert left == made[5:]  # the five oldest went, in the order they were made
