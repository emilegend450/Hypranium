"""The tool lists copied into prose agree with the registry.

`server.py` is the source of truth; `server.json` and `docs/TOOL_SURFACE.md` repeat
the read-only surface for the people who read them. Both were wrong at some point
in several milestones (the browser tools register read-only too, and the prose
kept saying "only the observation tools"), so the lists are checked against the
app that read-only mode actually builds instead of trusted.
"""

import asyncio
import importlib
import json
import re
from pathlib import Path

import pytest

from hypranium import server as srv

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def readonly(monkeypatch):
    """The server module as HYPRANIUM_READONLY=1 builds it, restored after."""
    monkeypatch.setenv("HYPRANIUM_READONLY", "1")
    yield importlib.reload(srv)
    monkeypatch.delenv("HYPRANIUM_READONLY", raising=False)
    importlib.reload(srv)


def _tool_names(module) -> set[str]:
    return {t.name for t in asyncio.run(module.mcp.list_tools())}


def test_the_documented_read_only_lists_are_the_read_only_registry(readonly):
    expected = _tool_names(readonly)
    entry = json.loads((ROOT / "server.json").read_text())
    (var,) = [v for v in entry["packages"][0]["environmentVariables"]
              if v["name"] == "HYPRANIUM_READONLY"]
    listed = {n.strip() for n in
              re.search(r"observation subset \(([^)]*)\)", var["description"]).group(1).split(",")}
    assert listed == expected, "server.json's HYPRANIUM_READONLY list is not the registry's"

    surface = (ROOT / "docs" / "TOOL_SURFACE.md").read_text()
    block = re.search(r"observation subset:\s*(.*?)\s*- the same",
                      surface, re.S).group(1)
    documented = {n.strip().strip("`") for n in block.replace("\n", " ").split(",")}
    assert documented == expected, "TOOL_SURFACE.md's read-only list is not the registry's"
