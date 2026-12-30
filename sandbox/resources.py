"""Filesystem grants and resource policies for local WiScientist sandboxes.

The controller supplies task-owned directories. A Codex workspace is a staged
view, never the original Git run. Docker receives only a clean computation
copy. These declarations do not start a sandbox or enforce kernel limits.
"""
from __future__ import annotations

import hashlib
import json
import os
import stat
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path, PurePosixPath
from typing import Literal

AccessMode = Literal["ro", "rw"]
Backend = Literal["sbx", "docker"]

# Neither a read-only mount nor a nested directory may expose these records.
_PRIVATE_NAMES = frozenset({
    ".git", ".env", ".executor", ".codex", ".ssh", ".aws", ".docker",
    "auth.json", "ledger.json", "evaluation", "review", "docker.sock",
})


def _text(value: str, label: str) -> str:
    if not isinstance(value, str) or not value.strip() or not value.isprintable():
        raise ValueError(f"{label} must be nonempty printable text")
    return value


def _absolute(value: str | PurePosixPath, label: str) -> PurePosixPath:
    if not isinstance(value, (str, PurePosixPath)):
        raise TypeError(f"{label} must be a POSIX path")
    raw = _text(str(value), label)
    path = PurePosixPath(raw)
    if path.anchor != "/" or ".." in path.parts or "\\" in raw:
        raise ValueError(f"{label} must be an absolute POSIX path without '..': {raw}")
    return path


def _check_names(path: PurePosixPath) -> None:
    for name in path.parts:
        if name in _PRIVATE_NAMES or name.startswith((".ledger.json.", "ledger.json.")):
            raise ValueError(f"Private entry cannot be shared: {path}")


def _check_entry(path: Path, info: os.stat_result) -> None:
    if stat.S_ISDIR(info.st_mode):
        return
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError(f"Links and special files cannot be shared: {path}")


def _directory(value: str | Path) -> Path:
    path = Path(_absolute(value, "host directory"))
    if path == Path("/") or path.resolve(strict=True) != path or not path.is_dir():
        raise ValueError(f"Expected a non-root directory without symlinks: {path}")
    return path


def _check_tree(root: Path) -> None:
    # scandir propagates unreadable-directory errors. Never follow a link.
    pending = [root]
    while pending:
        with os.scandir(pending.pop()) as entries:
            for entry in entries:
                path = Path(entry.path)
                _check_names(path)
                info = entry.stat(follow_symlinks=False)
                _check_entry(path, info)
                if stat.S_ISDIR(info.st_mode):
                    pending.append(path)


def _overlap(left: PurePosixPath, right: PurePosixPath) -> bool:
    return left.is_relative_to(right) or right.is_relative_to(left)


def _guest_root(value: str | PurePosixPath) -> PurePosixPath:
    guest = _absolute(value, "guest mount")
    if guest == PurePosixPath("/"):
        raise ValueError("Cannot mount over the guest root")
    if any(c in str(guest) for c in ':,"'):
        raise ValueError("Guest mount cannot contain CLI separators")
    return guest


@dataclass(frozen=True, kw_only=True)
class SandboxMount:
    """Bind one existing host directory to one absolute guest directory."""

    host_path: Path
    guest_path: PurePosixPath
    mode: AccessMode = "ro"

    def __post_init__(self) -> None:
        host = _directory(self.host_path)
        guest = _guest_root(self.guest_path)
        # sbx uses ':' as a separator, Docker --mount uses CSV fields.
        if any(c in str(host) for c in ':,"'):
            raise ValueError("Mount roots cannot contain CLI separators")
        if self.mode not in ("ro", "rw"):
            raise ValueError("Mount mode must be 'ro' or 'rw'")
        if Path.home().resolve().is_relative_to(host) or Path(__file__).resolve().is_relative_to(host):
            raise ValueError(f"Cannot expose the home directory or controller source tree: {host}")
        _check_names(host)
        object.__setattr__(self, "host_path", host)
        object.__setattr__(self, "guest_path", guest)


@dataclass(frozen=True, kw_only=True)
class SandboxPathMapping:
    """Translate only within disjoint grants, including not-yet-created outputs."""

    mounts: tuple[SandboxMount, ...]

    def __post_init__(self) -> None:
        mounts = tuple(self.mounts)
        if not mounts or not all(isinstance(m, SandboxMount) for m in mounts):
            raise ValueError("Expected at least one SandboxMount")
        for index, mount in enumerate(mounts):
            for other in mounts[:index]:
                if _overlap(mount.host_path, other.host_path):
                    raise ValueError("Host mounts must be disjoint")
                if _overlap(mount.guest_path, other.guest_path):
                    raise ValueError("Guest mounts must be disjoint")
        object.__setattr__(self, "mounts", mounts)

    def _lookup(self, path: PurePosixPath, *, guest: bool, write: bool) -> tuple[SandboxMount, Path]:
        for mount in self.mounts:
            root = mount.guest_path if guest else mount.host_path
            if not path.is_relative_to(root):
                continue
            if write and mount.mode != "rw":
                raise PermissionError(f"Read-only sandbox mount: {root}")
            host = _directory(mount.host_path)
            relative = path.relative_to(root)
            _check_names(relative)
            for part in relative.parts:
                host /= part
                try:
                    info = host.lstat()
                except FileNotFoundError:
                    continue  # Output paths may not exist yet.
                _check_entry(host, info)
            return mount, host
        raise ValueError(f"Path outside sandbox mounts: {path}")

    def guest_path(self, host_path: str | Path, *, write: bool = False) -> PurePosixPath:
        path = _absolute(host_path, "host path")
        mount, host = self._lookup(path, guest=False, write=write)
        return mount.guest_path / host.relative_to(mount.host_path)

    def host_path(self, guest_path: str | PurePosixPath, *, write: bool = False) -> Path:
        path = _absolute(guest_path, "guest path")
        return self._lookup(path, guest=True, write=write)[1]

    def require_read_only(self, paths: Sequence[str | Path]) -> None:
        for value in paths:
            mount, _ = self._lookup(_absolute(value, "read-only input"), guest=False, write=False)
            if mount.mode != "ro":
                raise PermissionError(f"Input must have a read-only mount: {value}")


@dataclass(frozen=True, kw_only=True)
class SandboxLimits:
    """Per sandbox limits. The caller owns command and lifecycle deadlines."""

    cpus: int = 2
    memory_mib: int = 4096
    pids_limit: int | None = None

    def __post_init__(self) -> None:
        for name in ("cpus", "memory_mib", "pids_limit"):
            value = getattr(self, name)
            if value is None and name == "pids_limit":
                continue
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} must be a positive integer")


@dataclass(frozen=True, kw_only=True)
class SandboxNetwork:
    """Outer network policy, independent of Codex's command network toggle.

    'none' requires no egress. 'policy' inherits sbx policy and adds scoped
    rules. An empty rule set in policy mode does not mean offline.
    """

    mode: Literal["none", "policy"] = "none"
    allow_hosts: tuple[str, ...] = ()
    deny_hosts: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.mode not in ("none", "policy"):
            raise ValueError("Unknown network mode")
        for name in ("allow_hosts", "deny_hosts"):
            rules = getattr(self, name)
            if not isinstance(rules, Sequence) or isinstance(rules, (str, bytes)):
                raise TypeError(f"{name} must be a sequence of host patterns")
            hosts = tuple(_text(rule, name).lower() for rule in rules)
            for host in hosts:
                if host == "*" or host.startswith("-") or "," in host or any(c.isspace() for c in host):
                    raise ValueError(f"Invalid network pattern: {host}")
            if len(set(hosts)) != len(hosts):
                raise ValueError(f"Duplicate {name} entries")
            object.__setattr__(self, name, hosts)
        if self.mode == "none" and (self.allow_hosts or self.deny_hosts):
            raise ValueError("Offline sandboxes cannot have network rules")
        if set(self.allow_hosts).intersection(self.deny_hosts):
            raise ValueError("Conflicting network rules")


@dataclass(frozen=True, kw_only=True)
class SandboxConfig:
    """Backend settings that can be validated before granting any host paths."""

    backend: Backend
    image: str
    guest_workspace: PurePosixPath = PurePosixPath("/workspace")
    limits: SandboxLimits = field(default_factory=SandboxLimits)
    network: SandboxNetwork = field(default_factory=SandboxNetwork)

    def __post_init__(self) -> None:
        if self.backend not in ("sbx", "docker"):
            raise ValueError("Backend must be 'sbx' or 'docker'")
        image = _text(self.image, "image")
        if image.startswith("-") or any(c.isspace() for c in image):
            raise ValueError("Expected a single image reference")
        object.__setattr__(self, "guest_workspace", _guest_root(self.guest_workspace))
        if not isinstance(self.limits, SandboxLimits) or not isinstance(self.network, SandboxNetwork):
            raise TypeError("Expected SandboxLimits and SandboxNetwork")
        if self.backend == "docker":
            if self.network.mode != "none":
                raise ValueError("Docker evidence replay requires network.mode=none")
            if self.limits.pids_limit is None:
                object.__setattr__(self, "limits", replace(self.limits, pids_limit=256))
        else:
            if self.limits.memory_mib < 512:
                raise ValueError("sbx requires at least 512 MiB")
            if self.limits.pids_limit is not None:
                raise ValueError("sbx does not support pids_limit")

    def build_spec(self, *, workspace_id: str, primary_workspace: Path,
                   mounts: Sequence[SandboxMount] = ()) -> SandboxSpec:
        """Bind the caller's task-specific grants and validate the staged files."""
        return SandboxSpec(
            backend=self.backend, image=self.image, guest_workspace=self.guest_workspace,
            limits=self.limits, network=self.network, workspace_id=workspace_id,
            primary_workspace=primary_workspace, mounts=tuple(mounts),
        )


@dataclass(frozen=True, kw_only=True)
class SandboxSpec(SandboxConfig):
    """Fixed grants for one Codex session (sbx) or one evidence replay (docker).

    The primary workspace is a private task copy, writable for simulation
    outputs and registration exchange. Extra mounts must be granted explicitly.
    """

    workspace_id: str
    primary_workspace: Path
    mounts: tuple[SandboxMount, ...] = ()
    paths: SandboxPathMapping = field(init=False, repr=False)

    def __post_init__(self) -> None:
        super().__post_init__()
        _text(self.workspace_id, "workspace_id")
        primary = SandboxMount(host_path=self.primary_workspace, guest_path=self.guest_workspace, mode="rw")
        if isinstance(self.mounts, (str, bytes)) or not isinstance(self.mounts, Sequence):
            raise TypeError("mounts must be a sequence of SandboxMount instances")
        mapping = SandboxPathMapping(mounts=(primary, *self.mounts))
        if self.backend == "docker" and self.mounts:
            raise ValueError("Docker evidence replay only mounts the computation copy")
        object.__setattr__(self, "primary_workspace", primary.host_path)
        object.__setattr__(self, "mounts", mapping.mounts[1:])
        object.__setattr__(self, "paths", mapping)
        self.validate_paths()

    @property
    def all_mounts(self) -> tuple[SandboxMount, ...]:
        return self.paths.mounts

    def validate_paths(self, *, private_directory: Path | None = None) -> None:
        """Recheck immediately before launch while the controller owns the workspace."""
        private = None if private_directory is None else _directory(private_directory)
        for mount in self.all_mounts:
            root = _directory(mount.host_path)
            if private is not None and _overlap(root, private):
                raise ValueError("Controller state must be outside every sandbox mount")
            _check_tree(root)

    def manifest(self) -> dict:
        """JSON-safe description of the grants, without environment or credentials."""
        return {
            "backend": self.backend, "workspace_id": self.workspace_id, "image": self.image,
            "mounts": [
                {"host_path": str(m.host_path), "guest_path": str(m.guest_path), "mode": m.mode}
                for m in self.all_mounts
            ],
            "limits": asdict(self.limits),
            "network": {"mode": self.network.mode, "allow_hosts": list(self.network.allow_hosts),
                        "deny_hosts": list(self.network.deny_hosts)},
        }

    def fingerprint(self) -> str:
        """Identify a requested policy. The session must still verify actual backend identity."""
        data = json.dumps(self.manifest(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(data.encode("utf-8")).hexdigest()
