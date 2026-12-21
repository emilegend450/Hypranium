"""HYPRANIUM_* is the setting's name; HYPRUSE_* still works, so an existing
setup keeps working after the fork."""

from hypranium import env


def test_the_new_name_wins(monkeypatch):
    monkeypatch.setenv("HYPRANIUM_MARK", "0")
    monkeypatch.setenv("HYPRUSE_MARK", "1")
    assert env.get("MARK") == "0"
    assert env.flag("MARK") is False


def test_the_old_name_is_the_fallback(monkeypatch):
    monkeypatch.delenv("HYPRANIUM_MARK", raising=False)
    monkeypatch.setenv("HYPRUSE_MARK", "1")
    assert env.get("MARK") == "1"
    assert env.flag("MARK") is True


def test_unset_reads_the_default(monkeypatch):
    monkeypatch.delenv("HYPRANIUM_MARK", raising=False)
    monkeypatch.delenv("HYPRUSE_MARK", raising=False)
    assert env.get("MARK", "x") == "x"
    assert env.flag("MARK") is False
