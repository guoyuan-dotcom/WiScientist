"""Load one sandbox policy without authorizing host paths or starting a session."""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .config_loader import load_config, project_config_path

if __package__ == "config_loader":
    from sandbox.resources import Backend, SandboxConfig, SandboxLimits, SandboxNetwork
else:
    from ..sandbox.resources import Backend, SandboxConfig, SandboxLimits, SandboxNetwork


def _mapping(value: Any, name: str) -> dict[str, Any]:
    if not isinstance(value, Mapping) or not all(isinstance(key, str) for key in value):
        raise ValueError(f"{name} must be a mapping with string keys")
    return dict(value)


def load_sandbox_config(
    path: str | Path | None = None, *, backend: Backend = "sbx", **overrides: Any,
) -> SandboxConfig:
    """Select sbx or docker from sandbox.yaml and apply per-call overrides.

    Mapping overrides for limits and network replace only the supplied keys.
    A complete SandboxLimits or SandboxNetwork object replaces its section.
    Bind the returned settings to a staged directory with config.build_spec().
    """
    source = project_config_path("sandbox.yaml") if path is None else Path(path).expanduser()
    if source is None:
        raise ValueError("A standalone WiScientist checkout requires an explicit sandbox.yaml path")
    data = load_config(source)
    try:
        unknown = data.keys() - {"sbx", "docker"}
        if unknown:
            raise ValueError("unknown sandbox backends: " + ", ".join(sorted(unknown)))
        if backend not in data:
            raise ValueError(f"missing sandbox backend {backend!r}")
        settings = _mapping(data[backend], backend)
        unknown = (settings.keys() | overrides.keys()) - {"image", "guest_workspace", "limits", "network"}
        if unknown:
            raise ValueError("unknown sandbox settings: " + ", ".join(sorted(unknown)))
        for name, kind in (("limits", SandboxLimits), ("network", SandboxNetwork)):
            values = _mapping(settings.get(name, {}), name)
            override = overrides.pop(name, {})
            if isinstance(override, kind):
                settings[name] = override
            else:
                settings[name] = kind(**(values | _mapping(override, name)))
        return SandboxConfig(backend=backend, **(settings | overrides))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid sandbox configuration in {source} ({backend}): {exc}") from exc
