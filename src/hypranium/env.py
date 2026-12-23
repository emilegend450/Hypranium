"""Environment names for this fork.

Every setting is read as HYPRANIUM_<NAME>, with the old HYPRUSE_<NAME>
accepted as a fallback so an existing setup keeps working unchanged.
"""

from __future__ import annotations

import os


def get(name: str, default: str = "") -> str:
    """HYPRANIUM_<name>, or HYPRUSE_<name> when the new one is unset or empty.

    An empty value counts as unset for the fallback only: a wrapper
    exporting HYPRANIUM_CONFINE= must not silently disable a HYPRUSE_CONFINE
    the user still relies on. An empty new value with no old one stays empty,
    as it always read (the flags treat empty as off).
    """
    value = os.environ.get(f"HYPRANIUM_{name}")
    if not value:
        value = os.environ.get(f"HYPRUSE_{name}", value)
    return default if value is None else value


def flag(name: str) -> bool:
    """Whether a boolean setting is on (1, true, yes, on)."""
    return get(name).lower() in ("1", "true", "yes", "on")
