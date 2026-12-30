"""Local sandbox adapters. Callers own staging and validation of returned files.

    DockerRunner(replay_spec).run(["python3", "sim/evaluate_point.py"], timeout_s=30)
    with SbxSession(agent_spec) as session:
        result = session.run(["codex", "exec", "--json", "-"], stdin=prompt, timeout_s=600)

Commands are guest argv, never host shell strings. cwd is a host path within a
grant. Guest exit codes are returned, infrastructure failures raise SandboxError.
Each command has its own timeout, independent of CLI setup and cleanup timeouts.
"""
from __future__ import annotations

import io
import json
import math
import os
import re
import subprocess
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from .resources import SandboxSpec

if __package__ == "sandbox":
    from runtime.process_io import cli_environment, kill_group, pump
else:
    from ..runtime.process_io import cli_environment, kill_group, pump


_OUTPUT_LIMIT = 8_000_000
_Cancelled = Callable[[], bool]
_Output = Callable[[str, str], None]


@dataclass(frozen=True)
class SandboxCommandResult:
    returncode: int
    stdout: str
    stderr: str
    elapsed_s: float


class SandboxError(RuntimeError):
    """An adapter failure, including any output available before interruption."""

    def __init__(self, kind: str, message: str, result: SandboxCommandResult | None = None):
        super().__init__(message)
        self.kind = kind
        self.result = result


class SandboxCleanupError(SandboxError):
    """Keep the affected resource identifiable if its removal cannot be confirmed."""

    def __init__(self, name: str, cause: SandboxError):
        super().__init__("cleanup", f"Cannot confirm removal of {name}: {cause}", cause.result)
        self.name = name


def _create_interrupted(exc: BaseException) -> bool:
    # An interrupted client can leave a request in flight at the daemon.
    return not isinstance(exc, SandboxError) or exc.kind in {"timeout", "cancelled", "io_error", "output_limit"}


def _timeout(seconds: float) -> float:
    if type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("timeout_s must be a positive finite number")
    return seconds


def _prepare(spec: SandboxSpec, argv: Sequence[str], cwd: Path | None,
             stdin: str, timeout_s: float | None) -> tuple[list[str], str]:
    if timeout_s is not None or spec.backend == "docker":
        _timeout(timeout_s)
    if isinstance(argv, (str, bytes)) or not isinstance(argv, Sequence) or not argv:
        raise ValueError("Expected a nonempty guest argument list")
    args = list(argv)
    if any(not isinstance(arg, str) or "\0" in arg for arg in args) or not args[0] or args[0].startswith("-"):
        raise ValueError("Invalid guest command")
    if not isinstance(stdin, str):
        raise TypeError("stdin must be text")
    spec.validate_paths()
    directory = spec.primary_workspace if cwd is None else Path(cwd)
    guest = spec.paths.guest_path(directory)
    if not directory.is_dir():
        raise NotADirectoryError(directory)
    return args, str(guest)


def _invoke(
    cmd: list[str], *, timeout_s: float | None, stdin: str = "", check: bool = True,
    cancelled: _Cancelled | None = None, on_output: _Output | None = None,
    max_output_bytes: int | None = _OUTPUT_LIMIT,
) -> SandboxCommandResult:
    """Run a local backend client. Only the caller can terminate its remote job."""
    if cancelled is not None and cancelled():
        raise SandboxError("cancelled", "Cancelled before launch")
    streams = {"stdout": io.StringIO(), "stderr": io.StringIO()}

    def emit(name: str, line: str) -> None:
        streams[name].write(line)
        if on_output is not None:
            on_output(name, line)

    started = time.monotonic()
    try:
        process = subprocess.Popen(
            cmd, env=cli_environment(), start_new_session=True, bufsize=0, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
    except OSError as exc:
        raise SandboxError("launch", f"Cannot start {cmd[0]}: {exc}") from exc
    io_error = None
    with process:
        try:
            deadline = None if timeout_s is None else started + timeout_s
            reason = pump(process, stdin.encode(), deadline, cancelled, emit,
                          max_output_bytes=max_output_bytes)
        except OSError as exc:
            reason, io_error = "io_error", exc
        finally:
            kill_group(process)

    result = SandboxCommandResult(process.returncode, streams["stdout"].getvalue(),
                                  streams["stderr"].getvalue(), time.monotonic() - started)
    if io_error is not None:
        raise SandboxError("io_error", f"Sandbox I/O failed: {io_error}", result) from io_error
    if reason:
        raise SandboxError(reason, f"{cmd[0]} {reason} after {result.elapsed_s:.2f}s", result)
    if check and result.returncode:
        detail = (result.stderr.strip() or result.stdout.strip())[-1500:]
        raise SandboxError("backend", f"{cmd[0]} {cmd[1]} failed ({result.returncode}): {detail}", result)
    return result


_REPLAY_ENV = {
    "HOME": "/tmp", "TMPDIR": "/tmp", "MPLCONFIGDIR": "/tmp/matplotlib", "LANG": "C.UTF-8",
    "PYTHONHASHSEED": "0", "PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1",
    "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1",
    "NUMEXPR_NUM_THREADS": "1", "VECLIB_MAXIMUM_THREADS": "1", "BLIS_NUM_THREADS": "1",
}


class DockerRunner:
    """One fresh offline container per call. Only the staged copy is writable on the host."""

    def __init__(self, spec: SandboxSpec, *, executable: str = "docker", lifecycle_timeout_s: float = 60):
        if not isinstance(spec, SandboxSpec) or spec.backend != "docker":
            raise ValueError("DockerRunner requires a docker SandboxSpec")
        self.spec = spec
        self.executable = executable
        self.lifecycle_timeout_s = _timeout(lifecycle_timeout_s)

    def _create_args(self, name: str, cwd: str, argv: list[str]) -> list[str]:
        spec = self.spec
        limits = spec.limits
        mount = f"type=bind,src={spec.primary_workspace},dst={spec.guest_workspace},bind-recursive=disabled"
        args = [
            self.executable, "create", "--name", name, "--label", f"wiscientist.run={name}",
            "--pull", "never", "--interactive", "--network", "none", "--read-only", "--no-healthcheck",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--user", f"{os.getuid() or 65534}:{os.getgid() or 65534}",
            "--cpus", str(limits.cpus), "--memory", f"{limits.memory_mib}m",
            "--pids-limit", str(limits.pids_limit), "--tmpfs", "/tmp:rw,nosuid,nodev,mode=1777",
            "--mount", mount, "--workdir", cwd, "--entrypoint", argv[0],
        ]
        for key, value in _REPLAY_ENV.items():
            args.extend(["--env", f"{key}={value}"])
        # Docker may inject client proxy settings even without explicit --env.
        for key in ("HTTP_PROXY", "HTTPS_PROXY", "FTP_PROXY", "NO_PROXY", "ALL_PROXY"):
            args.extend(["--env", key + "=", "--env", key.lower() + "="])
        return [*args, spec.image, *argv[1:]]

    def _remove(self, name: str, container_id: str | None, *, pending_create: bool = False) -> None:
        try:
            if container_id is None:
                # The daemon can finish creating a container after the client fails.
                listing = _invoke([self.executable, "ps", "--all", "--quiet", "--no-trunc",
                                   "--filter", f"label=wiscientist.run={name}"],
                                  timeout_s=self.lifecycle_timeout_s)
                container_id = listing.stdout.strip()
                if not container_id:
                    if pending_create:
                        raise SandboxError("identity", "Interrupted Docker create may still be pending")
                    return
            if not re.fullmatch(r"[0-9a-f]{64}", container_id):
                raise SandboxError("identity", "Expected one full Docker container ID")
            _invoke([self.executable, "rm", "--force", "--volumes", container_id],
                    timeout_s=self.lifecycle_timeout_s)
        except SandboxError as exc:
            raise SandboxCleanupError(name, exc) from exc

    def run(
        self, argv: Sequence[str], *, timeout_s: float, cwd: Path | None = None, stdin: str = "",
        cancelled: _Cancelled | None = None, on_output: _Output | None = None,
    ) -> SandboxCommandResult:
        """Capture at most 8 MB per stream and force-remove the container even on interruption."""
        args, guest = _prepare(self.spec, argv, cwd, stdin, timeout_s)
        name = "wi-replay-" + uuid4().hex
        create = self._create_args(name, guest, args)
        try:
            result = _invoke(create, timeout_s=self.lifecycle_timeout_s, cancelled=cancelled)
        except BaseException as exc:
            if not isinstance(exc, SandboxError) or exc.result is not None:
                self._remove(name, None, pending_create=_create_interrupted(exc))
            raise
        container_id = result.stdout.strip()
        if not re.fullmatch(r"[0-9a-f]{64}", container_id):
            self._remove(name, None)
            raise SandboxError("identity", "Docker create returned an invalid container ID", result)
        try:
            return _invoke([self.executable, "start", "--attach", "--interactive", container_id],
                           timeout_s=timeout_s, stdin=stdin, cancelled=cancelled,
                           on_output=on_output, check=False)
        finally:
            self._remove(name, container_id)


def _sbx_mounts(spec: SandboxSpec) -> list[str]:
    # Local sbx requires the first grant to be RW at its original absolute
    # path. A second mount of the same directory provides the configured alias.
    primary = spec.primary_workspace
    mounts = [str(primary)]
    for index, mount in enumerate(spec.all_mounts):
        guest = mount.guest_path
        if index == 0 and primary == guest:
            continue
        if primary.is_relative_to(guest) or guest.is_relative_to(primary):
            raise ValueError(f"Guest mount overlaps the implicit sbx workspace: {guest}")
        suffix = ":ro" if mount.mode == "ro" else ""
        mounts.append(f"{mount.host_path}:{guest}{suffix}")
    return mounts


class SbxSession:
    """Reuse one named Codex VM for sequential commands within a with block.

    stop() leaves the VM available for a later exec in this context. close()
    removes it. An interrupted exec also closes the session, since killing
    the local client alone cannot stop guest descendants.
    """

    def __init__(self, spec: SandboxSpec, *, executable: str = "sbx", lifecycle_timeout_s: float = 60):
        if not isinstance(spec, SandboxSpec) or spec.backend != "sbx":
            raise ValueError("SbxSession requires an sbx SandboxSpec")
        self.spec = spec
        self.executable = executable
        self.lifecycle_timeout_s = _timeout(lifecycle_timeout_s)
        self.name = "wi-codex-" + uuid4().hex
        self._mounts = _sbx_mounts(spec)
        self._id: str | None = None
        self._owned = False
        self._ready = False

    def _control(self, *args: str) -> str:
        result = _invoke([self.executable, *args, "--no-input"], timeout_s=self.lifecycle_timeout_s)
        return result.stdout

    def _lookup(self) -> dict | None:
        try:
            rows = json.loads(self._control("ls", "--json"))
        except ValueError as exc:
            raise SandboxError("identity", "Invalid JSON from sbx ls") from exc
        if isinstance(rows, dict):
            rows = rows.get("sandboxes")
        if not isinstance(rows, list) or any(not isinstance(r, dict) or not r.get("name") for r in rows):
            raise SandboxError("identity", "Unexpected sbx inventory format")
        matches = [row for row in rows if row["name"] == self.name]
        if len(matches) > 1:
            raise SandboxError("identity", f"Ambiguous sbx name {self.name}")
        if not matches:
            return None
        row = matches[0]
        if self._id is not None and row.get("id") != self._id:
            raise SandboxError("identity", f"Sandbox {self.name} was replaced")
        return row

    def _verify(self, row: dict | None) -> None:
        if row is None or not isinstance(row.get("id"), str) or not row["id"]:
            raise SandboxError("identity", f"Cannot identify sandbox {self.name}")
        expected = [f"{self.spec.primary_workspace}:{self.spec.primary_workspace}", *self._mounts[1:]]
        if row.get("agent") != "codex" or row.get("mounts") != expected:
            raise SandboxError("identity", f"Unexpected agent or mounts on {self.name}")
        self._id = row["id"]
        limits = self.spec.limits
        if row.get("cpus") != limits.cpus or row.get("memory_mib") != limits.memory_mib:
            raise SandboxError("identity", f"Unexpected resource limits on {self.name}")

    def __enter__(self) -> SbxSession:
        if self._owned or self._id is not None:
            raise SandboxError("state", "Use a fresh SbxSession for a new VM")
        spec = self.spec
        spec.validate_paths()
        if self._lookup() is not None:
            raise SandboxError("identity", f"Sandbox name {self.name} already exists")
        args = [
            "create", "--no-progress", "--name", self.name, "--template", spec.image,
            "--pull", "never", "--cpus", str(spec.limits.cpus), "--memory", f"{spec.limits.memory_mib}m",
            "--skills", "off", "--static-mcp", "none",
        ]
        deny = ("**",) if spec.network.mode == "none" else spec.network.deny_hosts
        for host in deny:
            args.extend(["--deny-network", host])
        self._owned = True
        try:
            self._control(*args, "codex", *self._mounts)
            self._verify(self._lookup())
            for host in spec.network.allow_hosts:
                self._control("policy", "allow", "network", "--sandbox", self.name, host)
        except BaseException as exc:
            self._remove(pending_create=self._id is None and _create_interrupted(exc))
            raise
        self._ready = True
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()

    def run(
        self, argv: Sequence[str], *, timeout_s: float | None, cwd: Path | None = None, stdin: str = "",
        env: Mapping[str, str] | None = None, cancelled: _Cancelled | None = None,
        on_output: _Output | None = None, max_output_bytes: int | None = None,
    ) -> SandboxCommandResult:
        """Pass only explicit guest env entries. Output callbacks receive (stream, line)."""
        if not self._ready:
            raise SandboxError("state", "Enter an active SbxSession before running commands")
        args, guest = _prepare(self.spec, argv, cwd, stdin, timeout_s)
        if max_output_bytes is not None and (type(max_output_bytes) is not int or max_output_bytes <= 0):
            raise ValueError("max_output_bytes must be a positive integer")
        cmd = [self.executable, "exec", "--no-input", "--no-progress", "--interactive", "--workdir", guest]
        for key, value in (env or {}).items():
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key) or not isinstance(value, str) or "\0" in value:
                raise ValueError("Expected explicit environment variable names and string values")
            cmd.extend(["--env", f"{key}={value}"])
        self._verify(self._lookup())
        try:
            return _invoke([*cmd, self.name, *args], timeout_s=timeout_s, stdin=stdin, check=False,
                           cancelled=cancelled, on_output=on_output, max_output_bytes=max_output_bytes)
        except BaseException:
            self.close()
            raise

    def stop(self) -> None:
        """Stop the VM without deleting it. Local sbx exec starts a stopped VM."""
        if not self._ready:
            raise SandboxError("state", "No active sbx session")
        row = self._lookup()
        self._verify(row)
        if row.get("status") != "stopped":
            self._control("stop", self.name)
            row = self._lookup()
            if row is None or row.get("status") != "stopped":
                raise SandboxError("backend", f"Cannot confirm stop of {self.name}")

    def close(self) -> None:
        """Force-remove only the owned VM. Keep its identity available for a cleanup retry."""
        self._remove()

    def _remove(self, *, pending_create: bool = False) -> None:
        if not self._owned:
            return
        self._ready = False
        try:
            row = self._lookup()
            if row is None and pending_create:
                raise SandboxError("identity", "Interrupted sbx create may still be pending")
            if row is not None:
                if self._id is None:
                    self._verify(row)
                self._control("rm", "--force", self.name)
                if self._lookup() is not None:
                    raise SandboxError("backend", "Sandbox still listed after removal")
        except SandboxError as exc:
            raise SandboxCleanupError(self.name, exc) from exc
        self._owned = False
