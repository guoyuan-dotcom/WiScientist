"""Codex options, defaults and YAML-to-command configuration."""
from __future__ import annotations

import json
import math
from collections.abc import Sequence
from dataclasses import dataclass, fields
from pathlib import Path, PurePosixPath
from typing import Any

from .config_loader import load_config, project_config_path


_DEFAULT_COMMAND = (
    "codex", "-a", "never", "-s", "workspace-write", "-C", "{run_dir}",
    "-c", "sandbox_workspace_write.network_access={network}", "{search_flag}",
    "exec", "--ephemeral", "--skip-git-repo-check", "--json", "-",
)
_EFFORTS = ("minimal", "low", "medium", "high", "xhigh", "max")


@dataclass(frozen=True, kw_only=True)
class CodexRunConfig:
    """Explicit model and effort override global options in the command template."""

    model: str | None = None
    reasoning_effort: str | None = None
    timeout_seconds: float | None = 7200
    network: bool = False
    command: Sequence[str] = _DEFAULT_COMMAND

    @classmethod
    def from_yaml(cls, path: str | Path | None = None, **overrides: Any) -> CodexRunConfig:
        """Read the project YAML or an explicit file. Overrides preserve False and None."""
        source = project_config_path("codex.yaml") if path is None else Path(path).expanduser()
        values = {} if source is None else load_config(source)
        settings = values | overrides
        try:
            unknown = settings.keys() - {field.name for field in fields(cls)}
            if unknown:
                raise ValueError("unknown Codex settings: " + ", ".join(sorted(unknown)))
            return cls(**settings)
        except ValueError as exc:
            location = f" in {source}" if source is not None else ""
            raise ValueError(f"Invalid Codex configuration{location}: {exc}") from exc

    def __post_init__(self) -> None:
        if self.model is not None and (not isinstance(self.model, str) or not self.model.strip()):
            raise ValueError("model must be a nonempty string")
        if self.reasoning_effort is not None and self.reasoning_effort not in _EFFORTS:
            raise ValueError("Unsupported reasoning_effort")
        timeout = self.timeout_seconds
        if timeout is not None and (type(timeout) not in (int, float)
                                    or not math.isfinite(timeout) or timeout <= 0):
            raise ValueError("timeout_seconds must be finite and positive or None")
        if not isinstance(self.network, bool):
            raise ValueError("network must be a boolean")
        if (not isinstance(self.command, Sequence) or isinstance(self.command, str)
                or not self.command or not all(isinstance(arg, str) and arg for arg in self.command)):
            raise ValueError("command must be a nonempty sequence of arguments")
        object.__setattr__(self, "command", tuple(self.command))

    def build_command(self, cwd: Path | PurePosixPath) -> list[str]:
        """Expand the paper template without granting access to a shared library."""
        # Guest paths must never be resolved through the host filesystem.
        directory = cwd.resolve() if isinstance(cwd, Path) else cwd
        replacements = {
            "run_dir": str(directory), "network": "true" if self.network else "false",
            "search_flag": "--search" if self.network else "",
            "add_dir_flag": "", "shared_library_arg": "",
        }
        try:
            args = [arg.format(**replacements) for arg in self.command]
        except (KeyError, IndexError, ValueError) as exc:
            raise ValueError(f"Invalid Codex command placeholder: {exc}") from exc
        argv = [arg for arg in args if arg]
        if "exec" not in argv[1:] or "--json" not in argv[argv.index("exec"):] or argv[-1] != "-":
            raise ValueError("Codex command must use exec --json and read '-' from stdin")
        return override_options(argv, self.model, self.reasoning_effort)


def override_options(argv: list[str], model: str | None, effort: str | None) -> list[str]:
    """Replace global model/effort flags only. Keep exec arguments verbatim."""
    split = argv.index("exec")
    options = [argv[0]]
    i = 1
    while i < split:
        arg = argv[i]
        flag, _, value = arg.partition("=")
        size = 1
        if arg in ("-m", "--model", "-c", "--config"):
            if i + 1 >= split:
                raise ValueError(f"Missing value for {arg}")
            value = argv[i + 1]
            size = 2
        replace_model = model is not None and flag in ("-m", "--model")
        replace_effort = (effort is not None and flag in ("-c", "--config")
                          and value.partition("=")[0].strip() == "model_reasoning_effort")
        if not (replace_model or replace_effort):
            options.extend(argv[i:i + size])
        i += size
    if model is not None:
        options.extend(["-m", model])
    if effort is not None:
        options.extend(["-c", f"model_reasoning_effort={json.dumps(effort)}"])
    return options + argv[split:]


def load_codex_config(path: str | Path | None = None, **overrides: Any) -> CodexRunConfig:
    """Load the project defaults or an explicit YAML file, then apply overrides."""
    return CodexRunConfig.from_yaml(path, **overrides)
