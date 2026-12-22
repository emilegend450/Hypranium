"""Chromium-based app detection and the accessibility rewrite launch() applies:
an app is recognised by its files, not its name, and gets both the environment
variable and the switch because neither can be turned on after it starts."""

import shutil

import pytest

from hypranium import chromium
from hypranium import server as srv


@pytest.fixture
def chrome_tree(tmp_path):
    """A directory that looks like a Chromium build, with a launcher inside."""
    app = tmp_path / "app"
    app.mkdir()
    (app / "icudtl.dat").write_bytes(b"")
    (app / "resources.pak").write_bytes(b"")
    (app / "chrome").write_text("")
    (app / "chrome").chmod(0o755)
    launcher = app / "fakeapp"
    launcher.write_text(f'#!/bin/sh\nexec "{app / "chrome"}" "$@"\n')
    launcher.chmod(0o755)
    return app


def _which(monkeypatch, tree, name="fakeapp"):
    real = shutil.which
    monkeypatch.setattr(
        chromium.shutil, "which",
        lambda cmd: str(tree / name) if cmd == name else real(cmd))


def test_a_binary_beside_chromiums_files_is_chromium(chrome_tree, tmp_path):
    assert chromium.is_chromium_binary(chrome_tree / "chrome")
    assert not chromium.is_chromium_binary(tmp_path / "elsewhere")


def test_a_launcher_that_names_a_chromium_binary_resolves(chrome_tree, monkeypatch):
    _which(monkeypatch, chrome_tree)
    assert chromium.is_chromium_command("fakeapp")


def test_a_plain_program_is_not_chromium(tmp_path, monkeypatch):
    plain = tmp_path / "plain"
    plain.write_text("#!/bin/sh\necho hi\n")
    plain.chmod(0o755)
    monkeypatch.setattr(chromium.shutil, "which", lambda cmd: str(plain))
    assert not chromium.is_chromium_command("plain")
    assert chromium.with_accessibility("plain --x") is None


def test_the_switch_and_env_go_after_the_program(chrome_tree, monkeypatch):
    _which(monkeypatch, chrome_tree)
    assert chromium.with_accessibility("fakeapp --profile 2") == (
        "env ACCESSIBILITY_ENABLED=1 fakeapp --force-renderer-accessibility --profile 2")


def test_env_assignments_are_kept_before_the_program(chrome_tree, monkeypatch):
    _which(monkeypatch, chrome_tree)
    out = chromium.with_accessibility("env FOO=1 fakeapp")
    assert out == ("env FOO=1 ACCESSIBILITY_ENABLED=1 fakeapp "
                   "--force-renderer-accessibility")


def test_the_switch_goes_ahead_of_a_double_dash(chrome_tree, monkeypatch):
    _which(monkeypatch, chrome_tree)
    assert chromium.with_accessibility("fakeapp -- file.txt") == (
        "env ACCESSIBILITY_ENABLED=1 fakeapp --force-renderer-accessibility -- file.txt")
    # one already there, even as a file name after --, keeps it as given
    assert chromium.with_accessibility("fakeapp -- --force-renderer-accessibility") is None


def test_only_unquoted_tokens_are_expanded(chrome_tree, monkeypatch, tmp_path):
    # the rewrite re-quotes every token, so it expands what the shell would
    # have: but a quoted token must reach the app literally
    _which(monkeypatch, chrome_tree)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "a.png").write_text("")
    assert chromium.with_accessibility("fakeapp *.png").endswith(
        "--force-renderer-accessibility a.png")
    assert chromium.with_accessibility("fakeapp '*.png'").endswith(
        "--force-renderer-accessibility '*.png'")
    assert chromium.with_accessibility("fakeapp ~/notes.txt").endswith(
        f"--force-renderer-accessibility {tmp_path}/notes.txt")
    assert chromium.with_accessibility("fakeapp '~/notes.txt'").endswith(
        "--force-renderer-accessibility '~/notes.txt'")


def test_a_command_that_already_has_the_switch_is_left_alone(chrome_tree, monkeypatch):
    _which(monkeypatch, chrome_tree)
    assert chromium.with_accessibility(
        "fakeapp --force-renderer-accessibility") is None


def test_shell_syntax_is_never_rewritten(chrome_tree, monkeypatch):
    _which(monkeypatch, chrome_tree)
    assert chromium.with_accessibility("fakeapp | tee log") is None
    assert chromium.with_accessibility("fakeapp $HOME") is None


def test_tilde_and_globs_expand_like_the_shells(chrome_tree, monkeypatch, tmp_path):
    # the rewritten command goes to Hyprland's exec, which runs a shell:
    # quoting `~/notes.md` or `*.py` as literals changes what the app opens
    _which(monkeypatch, chrome_tree)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "notes.md").write_text("")
    (tmp_path / "only.py").write_text("")
    assert chromium.with_accessibility("fakeapp ~/notes.md *.py") == (
        "env ACCESSIBILITY_ENABLED=1 fakeapp --force-renderer-accessibility "
        f"{tmp_path}/notes.md only.py")


def test_launch_keeps_the_rule_block_first_and_turns_the_tree_on(chrome_tree, monkeypatch):
    _which(monkeypatch, chrome_tree)
    monkeypatch.delenv("HYPRANIUM_LAUNCH_A11Y", raising=False)
    assert srv._with_a11y_env("[float] fakeapp --x") == (
        "[float] env ACCESSIBILITY_ENABLED=1 fakeapp --force-renderer-accessibility --x")


def test_launch_can_still_start_an_app_as_given(chrome_tree, monkeypatch):
    _which(monkeypatch, chrome_tree)
    monkeypatch.setenv("HYPRANIUM_CHROMIUM_A11Y", "0")
    assert srv._with_a11y_env("fakeapp --x") == "fakeapp --x"
