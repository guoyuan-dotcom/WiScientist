"""Shared YAML configuration for WiScientist in Auto-Paper2ALE."""
from __future__ import annotations

from pathlib import Path
from typing import Any


_PACKAGE_ROOT = Path(__file__).resolve().parents[1]


def project_config_path(filename: str) -> Path | None:
    """Resolve from the installed source, never from an executor's workspace."""
    if _PACKAGE_ROOT.parts[-2:] != ("modules", "wiscientist"):
        return None  # Standalone WiScientist checkout.
    return _PACKAGE_ROOT.parent.parent / "configs" / "wiscientist" / filename


def load_config(path: str | Path) -> dict[str, Any]:
    """Load a nonempty YAML mapping. Let file access errors retain their types."""
    import yaml

    source = Path(path).expanduser()
    try:
        values = yaml.safe_load(source.read_text(encoding="utf-8"))
    except (yaml.YAMLError, UnicodeError) as exc:
        raise ValueError(f"Invalid YAML in {source}: {exc}") from exc
    if not isinstance(values, dict) or not values or not all(isinstance(k, str) for k in values):
        raise ValueError(f"Expected a nonempty mapping with string keys in {source}")
    return values
