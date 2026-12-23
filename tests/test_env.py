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


def test_an_empty_new_name_does_not_shadow_the_old_one(monkeypatch):
    # a wrapper exporting HYPRANIUM_CONFINE= must not disable HYPRUSE_CONFINE
    monkeypatch.setenv("HYPRANIUM_MARK", "")
    monkeypatch.setenv("HYPRUSE_MARK", "1")
    assert env.get("MARK") == "1"
    assert env.flag("MARK") is True


def test_an_empty_new_name_with_no_old_one_stays_empty(monkeypatch):
    # the fallback is the only thing an empty value defers to
    monkeypatch.setenv("HYPRANIUM_MARK", "")
    monkeypatch.delenv("HYPRUSE_MARK", raising=False)
    assert env.get("MARK") == ""
    assert env.get("MARK", "x") == ""
