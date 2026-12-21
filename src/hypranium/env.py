"""Environment names for this fork.

Every setting is read as HYPRANIUM_<NAME>, with the old HYPRUSE_<NAME>
accepted as a fallback so an existing setup keeps working unchanged.
"""

from __future__ import annotations

import os


def get(name: str, default: str = "") -> str:
    """HYPRANIUM_<name>, or HYPRUSE_<name> when only the old one is set."""
    value = os.environ.get(f"HYPRANIUM_{name}")
    if value is None:
        value = os.environ.get(f"HYPRUSE_{name}")
    return default if value is None else value


def flag(name: str) -> bool:
    """Whether a boolean setting is on (1, true, yes, on)."""
    return get(name).lower() in ("1", "true", "yes", "on")
