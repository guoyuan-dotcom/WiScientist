"""Shared YAML configuration for WiScientist on the host."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any


_PACKAGE_ROOT = Path(__file__).resolve().parents[1]


def project_config_path(filename: str) -> Path:
    """Never read configuration from the executor's working directory."""
    return _PACKAGE_ROOT / "configs" / filename


def experiment_root() -> Path | None:
    """Resolve an optional data directory relative to the WiScientist checkout."""
    override = os.environ.get("WISCIENTIST_WORKSPACE")
    if not override:
        return None
    return (_PACKAGE_ROOT / Path(override).expanduser()).resolve()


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
