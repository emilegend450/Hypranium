"""The activity indicator the Waybar module reads: the state file only a live
serving session writes, and the module's JSON built from it."""

import json
import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

from hypranium import indicator

SCRIPT = Path(__file__).resolve().parent.parent / "waybar" / "hypranium-status.sh"


@pytest.fixture(autouse=True)
def live_serving(monkeypatch, tmp_path):
    """A live server whose runtime directory is the test's, from a clean
    indicator: no state carried from another test."""
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("HYPRANIUM_SESSION", "live")
    monkeypatch.setattr(indicator, "_enabled", True)
    monkeypatch.setattr(indicator, "_last_state", "")
    monkeypatch.setattr(indicator, "_since", "")
    return tmp_path


def state_file(runtime: Path) -> Path:
    return runtime / "hypranium" / "state.json"


@pytest.mark.parametrize("state", indicator.STATES)
def test_the_state_file_holds_each_state(live_serving, state):
    indicator.update(state, tool="desktop_state")
    payload = json.loads(state_file(live_serving).read_text())
    assert payload["mode"] == "live"
    assert payload["state"] == state
    assert payload["tool"] == "desktop_state"
    assert payload["pid"] == os.getpid()  # the module hides a dead one
    datetime.fromisoformat(payload["since"])  # ISO 8601


def test_since_is_when_the_state_began(live_serving):
    indicator.update("observing", tool="ui_tree")
    first = json.loads(state_file(live_serving).read_text())["since"]
    indicator.update("observing", tool="desktop_state")  # another tool, same state
    assert json.loads(state_file(live_serving).read_text())["since"] == first
    old = "2000-01-01T00:00:00+00:00"
    indicator._since = old  # an old state
    indicator.update("controlling", tool="pointer_act")
    assert json.loads(state_file(live_serving).read_text())["since"] != old


@pytest.mark.parametrize("mode", ["nested", "nested-window"])
def test_a_nested_session_writes_nothing(live_serving, monkeypatch, mode):
    monkeypatch.setenv("HYPRANIUM_SESSION", mode)
    for state in indicator.STATES:
        indicator.update(state, tool="pointer_act")
    assert not state_file(live_serving).exists()


def test_the_default_session_is_nested_and_writes_nothing(live_serving, monkeypatch):
    # nested is the default mode now, so an unset flag must keep the
    # indicator off the human's bar too
    monkeypatch.delenv("HYPRANIUM_SESSION", raising=False)
    for state in indicator.STATES:
        indicator.update(state, tool="pointer_act")
    assert not state_file(live_serving).exists()


def test_an_unstarted_indicator_writes_nothing(live_serving, monkeypatch):
    # a test or a CLI verb builds tools too, and must not touch the human's bar
    monkeypatch.setattr(indicator, "_enabled", False)
    indicator.update("observing", tool="ui_tree")
    assert not state_file(live_serving).exists()


def test_the_state_file_lives_in_the_host_runtime_dir(live_serving, monkeypatch):
    # the bar runs in the host session: the path must not follow a nested swap
    from types import SimpleNamespace

    from hypranium import session

    host = live_serving.parent / "host"
    host.mkdir()
    monkeypatch.setattr(
        session, "_nested", SimpleNamespace(_saved_env={"XDG_RUNTIME_DIR": str(host)}))
    assert indicator.state_path() == host / "hypranium" / "state.json"


# --- the Waybar module ---------------------------------------------------------

needs_shell = pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("jq") is None,
    reason="needs bash and jq",
)


def run_module(runtime: Path) -> dict:
    proc = subprocess.run(
        ["bash", str(SCRIPT)],
        env={**os.environ, "XDG_RUNTIME_DIR": str(runtime)},
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def write_state(runtime: Path, state: str, tool: str = "") -> None:
    (runtime / "hypranium").mkdir(exist_ok=True)
    state_file(runtime).write_text(json.dumps(
        {"mode": "live", "state": state, "tool": tool, "pid": os.getpid(),
         "since": "2026-12-21T00:00:00+00:00"}))


@needs_shell
def test_the_module_is_hidden_when_idle_or_absent(live_serving):
    assert run_module(live_serving) == {"text": "", "class": "idle", "tooltip": ""}
    write_state(live_serving, "idle")
    assert run_module(live_serving) == {"text": "", "class": "idle", "tooltip": ""}


@needs_shell
@pytest.mark.parametrize("state", ["observing", "controlling", "waiting"])
def test_the_module_shows_the_dot_and_the_state(live_serving, state):
    write_state(live_serving, state, tool="ui_act")
    out = run_module(live_serving)
    assert out["text"] == "● ULTRA"
    assert out["class"] == state
    assert "ui_act" in out["tooltip"]


@needs_shell
def test_a_dead_server_hides_the_indicator(live_serving):
    # an unclean exit leaves "controlling" behind; its pid is gone
    write_state(live_serving, "controlling", tool="pointer_act")
    state = json.loads(state_file(live_serving).read_text())
    state["pid"] = 2**22 - 1
    state_file(live_serving).write_text(json.dumps(state))
    assert run_module(live_serving) == {"text": "", "class": "idle", "tooltip": ""}


@needs_shell
def test_a_hostile_tool_name_cannot_forge_the_indicator(live_serving):
    # tool names come from an agent: jq must carry the text as a value
    evil = 'x","class":"idle","text":"'
    write_state(live_serving, "controlling", tool=evil)
    out = run_module(live_serving)
    assert out["text"] == "● ULTRA" and out["class"] == "controlling"
    assert evil in out["tooltip"]
