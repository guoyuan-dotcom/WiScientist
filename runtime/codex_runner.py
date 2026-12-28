"""One synchronous Codex CLI invocation on POSIX, with no controller state.

In Auto-Paper2ALE, run_codex reads configs/wiscientist/codex.yaml by default.
Pass an explicit YAML path or a complete CodexRunConfig to replace that file.
For a one-off override, load the file and change only the desired fields:

    config = load_codex_config(reasoning_effort="high")
    result = run_codex(prompt, cwd=workspace, config=config, log_path=log_path)

The prompt always goes to stdin. Environment preparation, protocol registration,
retries and recording the result belong to the caller.
"""
from __future__ import annotations

import json
import math
import os
import stat
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .process_io import cli_environment, kill_group, pump

# Support both the submodule CLI and imports from the Auto-Paper2ALE root.
if __package__ == "runtime":
    from config_loader.load_codex_config import CodexRunConfig, load_codex_config, override_options
    from sandbox import SandboxError, SbxSession
else:
    from ..config_loader.load_codex_config import CodexRunConfig, load_codex_config, override_options
    from ..sandbox import SandboxError, SbxSession

# Keep the pre-refactor imports working for callers of runtime.codex_runner.
__all__ = [
    "CodexRunConfig", "CodexRunError", "CodexRunResult", "classify_failure",
    "load_codex_config", "override_options", "run_codex",
]

_USAGE_FIELDS = {
    "input_tokens": ("input_tokens", "input_token_count"),
    "output_tokens": ("output_tokens", "output_token_count"),
    "cached_input_tokens": ("cached_input_tokens", "cached_tokens"),
    "cache_write_input_tokens": ("cache_write_input_tokens",),
    "reasoning_tokens": ("reasoning_tokens", "reasoning_output_tokens"),
    "cost_usd": ("cost_usd", "total_cost_usd", "cost"),
}


class CodexRunError(RuntimeError):
    """A classified execution failure, with captured output if a process ran."""

    def __init__(self, kind: str, message: str, result: CodexRunResult | None = None):
        super().__init__(message)
        self.kind = kind
        self.result = result


@dataclass(frozen=True)
class CodexRunResult:
    """Captured streams and a summary of Codex's stdout JSONL events.

    result_text is the last completed agent message. usage["reported"] holds
    per-turn usage records, with totals available under the canonical keys.
    """

    argv: tuple[str, ...]
    returncode: int
    elapsed_s: float
    stdout: str
    stderr: str
    thread_id: str | None
    result_text: str
    terminal_event: str | None
    usage: dict[str, Any]
    malformed_event_lines: int


def _usage(turns: list[dict[str, Any]]) -> dict[str, Any]:
    """Sum per-turn deltas only. Missing counters stay unknown, not zero."""
    totals = {}
    for name, aliases in _USAGE_FIELDS.items():
        values = [next((turn[k] for k in aliases if k in turn), None) for turn in turns]
        if values and all(type(v) in (int, float) and math.isfinite(v) and v >= 0 for v in values):
            totals[name] = sum(values)
        else:
            totals[name] = None
    totals["reported"] = turns
    return totals


def _parse_events(stdout: str) -> dict[str, Any]:
    thread_id = terminal = None
    message = ""
    malformed = 0
    turns = []
    for line in stdout.split("\n"):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except ValueError:
            event = None
        if not isinstance(event, dict) or not isinstance(event.get("type"), str):
            malformed += 1
            continue
        kind = event["type"]
        if kind == "thread.started":
            if isinstance(event.get("thread_id"), str):
                thread_id = event["thread_id"]
        elif kind == "item.completed":
            item = event.get("item")
            if isinstance(item, dict) and item.get("type") == "agent_message" and isinstance(item.get("text"), str):
                message = item["text"]
        elif kind == "error" and terminal is None:
            # A transient error can be followed by a successful retry within the CLI.
            terminal = kind
        elif kind in ("turn.started", "turn.completed", "turn.failed"):
            terminal = None if kind == "turn.started" else kind
            if kind == "turn.completed":
                usage = event.get("usage")
                turns.append(usage if isinstance(usage, dict) else {})
    return dict(thread_id=thread_id, result_text=message, terminal_event=terminal,
                usage=_usage(turns), malformed_event_lines=malformed)


def classify_failure(stdout: str, stderr: str) -> tuple[str, str]:
    """Classify CLI errors, never nested tool output or generated paper text."""
    messages: list[str] = []
    plain: list[str] = []
    for output in (stdout, stderr):
        for line in output.split("\n"):
            try:
                event = json.loads(line)
            except ValueError:
                plain.append(line)
                continue
            if not isinstance(event, dict):
                continue
            if event.get("type") == "error":
                messages.append(str(event.get("message", "")))
            elif event.get("type") == "turn.failed":
                error = event.get("error", {})
                messages.append(str(error.get("message", "")) if isinstance(error, dict) else str(error))
    detail = ("\n".join(messages).strip() or "\n".join(plain).strip())[-4000:]
    lowered = detail.lower()
    categories = (
        ("sandbox", ("sandbox_apply", "sandbox-exec", "seatbelt", "sandbox initialization")),
        ("authentication", ("unauthorized", "authentication", "invalid api key", "not logged in", "401")),
        ("quota", ("insufficient_quota", "usage limit", "quota exceeded", "credit balance")),
        ("capacity", ("at capacity", "capacity_exceeded", "model capacity", "overloaded")),
        ("rate_limit", ("rate limit", "rate_limit", "429")),
        ("network", ("connection reset", "connection refused", "connection error",
                     "network error", "timed out", "failed to connect", "dns")),
    )
    for category, markers in categories:
        if any(marker in lowered for marker in markers):
            return category, detail
    return "unknown", detail or "No top-level CLI error detail was returned."


def _append_log(path: Path, text: str) -> None:
    """Keep the controller's no-links rule even if the child replaces the log."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags, 0o600), "a", encoding="utf-8") as log:
        info = os.fstat(log.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise OSError(f"Unsafe log file: {path}")
        log.write(text)


def _console(stream: str, line: str) -> None:
    output = sys.stdout if stream == "stdout" else sys.stderr
    output.write(line)
    output.flush()


def run_codex(
    prompt: str, *, cwd: Path, config: CodexRunConfig | str | Path | None = None,
    env: Mapping[str, str] | None = None, log_path: Path | None = None,
    on_output: Callable[[str, str], None] = _console,
    cancelled: Callable[[], bool] | None = None,
    session: SbxSession | None = None,
) -> CodexRunResult:
    """Run once. Callbacks execute synchronously and should return promptly.

    on_output receives (stream name, line including its newline) and defaults
    to the console. A separate optional log receives the two labelled streams.
    cancelled is polled before launch and during I/O. Failures raise
    CodexRunError with .kind and, after launch, .result for diagnostics.
    With a session, cwd is the staged host directory. Only explicit environment
    entries cross the VM boundary. A sandbox error never triggers a local retry.
    """
    if os.name != "posix":
        raise CodexRunError("platform", "Codex runner requires POSIX pipes and process groups")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("prompt must be a nonempty string")
    if not isinstance(config, CodexRunConfig):
        config = load_codex_config(config)
    cwd = Path(cwd).absolute()
    argv = config.build_command(cwd if session is None else session.spec.paths.guest_path(cwd, write=True))
    if cancelled is not None and cancelled():
        raise CodexRunError("cancelled", "Codex cancelled before launch")
    child_env = cli_environment(env if session is None else (env or {}))
    child_env.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    streams: dict[str, list[str]] = {"stdout": [], "stderr": []}

    def emit(name: str, line: str) -> None:
        if session is None:
            streams[name].append(line)
        if log_path is not None:
            _append_log(log_path, f"[{name}] {line}")
        on_output(name, line)

    if session is not None:
        failure = None
        try:
            captured = session.run(argv, cwd=cwd, stdin=prompt, env=child_env,
                                   timeout_s=config.timeout_seconds, on_output=emit, cancelled=cancelled)
        except SandboxError as exc:
            if exc.kind not in ("cancelled", "timeout", "io_error", "output_limit") or exc.result is None:
                raise CodexRunError(exc.kind, str(exc)) from exc
            failure, captured = exc, exc.result
        result = CodexRunResult(
            argv=tuple(argv), returncode=captured.returncode, elapsed_s=captured.elapsed_s,
            stdout=captured.stdout, stderr=captured.stderr, **_parse_events(captured.stdout),
        )
        if failure:
            raise CodexRunError(failure.kind, str(failure), result) from failure
        return _completed_turn(result)

    started = time.monotonic()
    deadline = None if config.timeout_seconds is None else started + config.timeout_seconds
    try:
        process = subprocess.Popen(
            argv, cwd=cwd, env=child_env, start_new_session=True, bufsize=0,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
    except OSError as exc:
        raise CodexRunError("launch", f"Could not start Codex: {exc}") from exc

    io_error = None
    with process:
        try:
            reason = pump(process, prompt.encode("utf-8"), deadline, cancelled, emit)
        except OSError as exc:
            reason, io_error = "io_error", exc
        finally:
            kill_group(process)

    stdout = "".join(streams["stdout"])
    stderr = "".join(streams["stderr"])
    result = CodexRunResult(
        argv=tuple(argv), returncode=process.returncode, elapsed_s=time.monotonic() - started,
        stdout=stdout, stderr=stderr, **_parse_events(stdout),
    )
    if io_error is not None:
        raise CodexRunError("io_error", f"Codex I/O failed: {io_error}", result) from io_error
    if reason:
        raise CodexRunError(reason, f"Codex {reason} after {result.elapsed_s:.2f}s", result)
    return _completed_turn(result)


def _completed_turn(result: CodexRunResult) -> CodexRunResult:
    if result.returncode or result.terminal_event in ("turn.failed", "error"):
        kind, detail = classify_failure(result.stdout, result.stderr)
        raise CodexRunError(kind, detail, result)
    if result.terminal_event != "turn.completed":
        raise CodexRunError("incomplete_turn", "Codex exited without a completed turn", result)
    return result
