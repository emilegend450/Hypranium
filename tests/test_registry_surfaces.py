"""The tool lists copied into prose agree with the registry.

`server.py` is the source of truth; `server.json` and `docs/TOOL_SURFACE.md` repeat
the read-only surface for the people who read them. Both were wrong at some point
in several milestones (the browser tools register read-only too, and the prose
kept saying "only the observation tools"), so the lists are checked against the
app that read-only mode actually builds instead of trusted.
"""

import ast
import asyncio
import importlib
import json
import re
from pathlib import Path

import pytest

from hypranium import server as srv

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "hypranium"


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


def _env_names_read() -> set[str]:
    """The HYPRANIUM_* names the code reads through env.py, without the prefix:
    the literal first argument of every env.get/env.flag call, and of every
    local helper that forwards its own first argument to one (trust._flag,
    cli._flag_on, ...). Names built at run time are not seen."""
    trees = [ast.parse(path.read_text()) for path in sorted(SRC.glob("*.py"))]

    def is_env_call(call: ast.Call) -> bool:
        f = call.func
        return (isinstance(f, ast.Attribute) and f.attr in ("get", "flag")
                and isinstance(f.value, ast.Name) and f.value.id == "env")

    proxies: set[str] = set()
    for tree in trees:
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.args.args:
                first = node.args.args[0].arg
                for sub in ast.walk(node):
                    if (isinstance(sub, ast.Call) and is_env_call(sub) and sub.args
                            and isinstance(sub.args[0], ast.Name) and sub.args[0].id == first):
                        proxies.add(node.name)
    names: set[str] = set()
    for tree in trees:
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            f = node.func
            callee = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
            argument = node.args[0]
            if ((is_env_call(node) or callee in proxies)
                    and isinstance(argument, ast.Constant) and isinstance(argument.value, str)
                    and argument.value.isupper()):
                names.add(argument.value)
    return names


def test_every_env_var_the_code_reads_is_documented():
    read = _env_names_read()
    # an extractor that stopped finding anything would pass the subset check below
    assert {"SEAT", "READONLY", "CONFINE", "SESSION"} <= read, sorted(read)
    entry = json.loads((ROOT / "server.json").read_text())
    documented = {v["name"].removeprefix("HYPRANIUM_")
                  for v in entry["packages"][0]["environmentVariables"]}
    assert read <= documented, (
        f"read by the code but not documented in server.json: {sorted(read - documented)}")
