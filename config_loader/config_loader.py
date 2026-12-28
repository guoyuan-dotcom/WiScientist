"""Shared YAML configuration for WiScientist in Auto-Paper2ALE."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any


_PACKAGE_ROOT = Path(__file__).resolve().parents[1]


def _project_root() -> Path | None:
    if _PACKAGE_ROOT.parts[-2:] == ("modules", "wiscientist"):
        return _PACKAGE_ROOT.parent.parent
    return None


def project_config_path(filename: str) -> Path | None:
    """Resolve from the installed source, never from an executor's workspace."""
    project = _project_root()
    return project / "configs" / "wiscientist" / filename if project else None


def experiment_root() -> Path | None:
    """Resolve AUTO_PAPER2ALE_WORKSPACE relative to the checkout, independent of cwd."""
    project = _project_root()
    override = os.environ.get("AUTO_PAPER2ALE_WORKSPACE")
    if project is None and not override:
        return None  # Preserve standalone WiScientist's original directory layout.
    workspace = Path(override or "../Auto-Paper2ALE-workspaces").expanduser()
    return ((project or _PACKAGE_ROOT) / workspace / "experiments" / "wiscientist").resolve()


def discovery_root() -> Path:
    """Keep generated data separate from Discovery's prompts and source code."""
    return (experiment_root() or _PACKAGE_ROOT) / "discovery"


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
