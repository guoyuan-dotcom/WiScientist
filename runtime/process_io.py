"""Single-threaded, bounded pipe handling for POSIX CLI processes."""
from __future__ import annotations

import os
import selectors
import signal
import subprocess
import time
from collections.abc import Callable, Mapping


def cli_environment(env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Drop inherited API credentials before starting a local CLI client."""
    child_env = dict(os.environ if env is None else env)
    for key in list(child_env):
        if key.upper().startswith(("OPENAI_", "AZURE_OPENAI_")) or any(
            marker in key.upper() for marker in ("API_KEY", "AUTH_TOKEN", "ACCESS_TOKEN")
        ):
            child_env.pop(key)
    return child_env


def kill_group(process: subprocess.Popen) -> None:
    """Reap a process launched with start_new_session=True on interrupted I/O."""
    if process.returncode is None:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait()


def _emit_lines(name: str, buf: bytearray, chunk: bytes, emit: Callable[[str, str], None]) -> None:
    """Keep partial UTF-8 sequences and avoid rescanning long JSON lines."""
    pos = len(buf)
    buf.extend(chunk)
    start = 0
    while (end := buf.find(b"\n", pos)) >= 0:
        emit(name, buf[start:end + 1].decode("utf-8", "replace"))
        start = pos = end + 1
    del buf[:start]


def pump(
    process: subprocess.Popen, prompt: bytes, deadline: float | None,
    cancelled: Callable[[], bool] | None, emit: Callable[[str, str], None],
    *, max_output_bytes: int | None = None,
) -> str | None:
    """Stream lines and return the interruption reason, counting raw bytes per stream."""
    reason = None
    pending = memoryview(prompt)
    fragments = {"stdout": bytearray(), "stderr": bytearray()}
    sizes = {"stdout": 0, "stderr": 0}
    with selectors.DefaultSelector() as selector:
        for name, event in (("stdin", selectors.EVENT_WRITE), ("stdout", selectors.EVENT_READ),
                            ("stderr", selectors.EVENT_READ)):
            pipe = getattr(process, name)
            os.set_blocking(pipe.fileno(), False)
            selector.register(pipe, event, name)
        while reason is None and (selector.get_map() or process.poll() is None):
            if cancelled is not None and cancelled():
                reason = "cancelled"
                break
            remaining = None if deadline is None else deadline - time.monotonic()
            if remaining is not None and remaining <= 0:
                reason = "timeout"
                break
            wait = min(remaining, 0.1) if remaining is not None else 0.1
            if not selector.get_map():
                # A CLI may close both output streams before exiting.
                try:
                    process.wait(timeout=wait)
                except subprocess.TimeoutExpired:
                    pass
                continue
            for key, _ in selector.select(wait):
                pipe, name = key.fileobj, key.data
                # Unbuffered nonblocking FileIO returns None on EAGAIN.
                if name == "stdin":
                    try:
                        count = pipe.write(pending[:65536])
                    except BrokenPipeError:
                        pass  # Early CLI exit. Still collect its diagnostics.
                    else:
                        pending = pending[count or 0:]
                        if pending:
                            continue
                else:
                    chunk = pipe.read(65536)
                    if chunk is None:
                        continue
                    if chunk:
                        if max_output_bytes is not None:
                            available = max_output_bytes - sizes[name]
                            if len(chunk) > available:
                                _emit_lines(name, fragments[name], chunk[:available], emit)
                                reason = "output_limit"
                                break
                            sizes[name] += len(chunk)
                        _emit_lines(name, fragments[name], chunk, emit)
                        continue
                    if fragments[name]:
                        emit(name, fragments[name].decode("utf-8", "replace"))
                        fragments[name].clear()
                selector.unregister(pipe)
                pipe.close()
    for name, buf in fragments.items():
        if buf:
            emit(name, buf.decode("utf-8", "replace"))
    return reason
