"""Exchange files between an sbx staging directory and a controller-owned run."""
from __future__ import annotations

import hashlib
import os
import shutil
import stat
import tempfile
from pathlib import Path
from uuid import uuid4

if __package__ == "runtime":
    from sandbox import SandboxSpec
else:
    from ..sandbox import SandboxSpec


_PRIVATE = {".git", ".executor", "receipts", "ledger.json", "launch.log", "evaluation", "review",
            ".env", ".codex", ".ssh", ".aws", ".docker", "auth.json", "docker.sock"}
_REQUEST = "registration_request.json"
_RECEIPT = "registration_receipt.json"


def _hidden(name: str) -> bool:
    return name in _PRIVATE or name.startswith((".env.", ".ledger.json.", "ledger.json."))


def _regular(path: Path) -> None:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError(f"Unsafe workspace file: {path}")


def _equal(src: Path, dst: Path) -> bool:
    # Compare even when size and timestamp are unchanged, without reading an
    # entire simulation dataset into memory or using a cached comparison.
    if src.stat().st_size != dst.stat().st_size:
        return False
    with src.open("rb") as a, dst.open("rb") as b:
        while chunk := a.read(1024 * 1024):
            if chunk != b.read(len(chunk)):
                return False
        return not b.read(1)


def _copy(src: Path, dst: Path) -> None:
    """Only called on controller-owned files or after the VM has been removed."""
    _regular(src)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dst.parent, delete=False) as tmp:
        try:
            with src.open("rb") as source:
                shutil.copyfileobj(source, tmp)
            os.fchmod(tmp.fileno(), 0o700 if src.stat().st_mode & 0o111 else 0o600)
        except BaseException:
            Path(tmp.name).unlink(missing_ok=True)
            raise
    os.replace(tmp.name, dst)


def _read_at(parent: int, name: str) -> bytes:
    # During registration the guest is still writing. Anchor every lookup
    # at an open directory and never follow a substituted link or FIFO.
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError(f"Unsafe registration input: {name}")
        return stream.read()


class StagedWorkspace:
    """Copy task files into a private directory. Import only after VM removal."""

    ignored_outputs: tuple[str, ...] = ()

    def __init__(self, run: Path, root: Path, guard: dict | None = None):
        self.run, self.root = run, root
        self.frozen = set(guard["paths"]) if guard else set()
        self.trees = set(guard["trees"]) if guard else set()
        self.original: set[str] = set()
        for parent, dirs, files in os.walk(run):
            rel = Path(parent).relative_to(run)
            dirs[:] = [name for name in dirs if not _hidden(name)]
            for name in dirs:
                if (Path(parent) / name).is_symlink():
                    raise ValueError(f"Linked run directory: {rel / name}")
            (root / rel).mkdir(exist_ok=True)
            for name in files:
                if _hidden(name):
                    continue
                path = rel / name
                _copy(run / path, root / path)
                self.original.add(path.as_posix())

    def _protected(self, name: str) -> bool:
        return name in self.frozen or name.split("/")[0] in self.trees

    def _publish(self, source: Path, before: set[str], after: set[str]) -> None:
        changed = set()
        for name in after:
            src, dst = source / name, self.run / name
            if name in before and dst.is_file() and _equal(src, dst):
                continue
            changed.add(name)
        for name in changed | (before - after):
            if self._protected(name) or any(_hidden(part) for part in Path(name).parts):
                raise ValueError(f"Executor changed a protected path: {name}")
            dest = self.run / name
            if dest.resolve() != dest or dest.is_symlink():
                raise ValueError(f"Unsafe controller destination: {name}")
        for name in before - after:
            (self.run / name).unlink()
        for name in changed:
            _copy(source / name, self.run / name)

    def publish(self, spec: SandboxSpec) -> None:
        spec.validate_paths()
        files = {p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file()}
        ignore = self.ignored_outputs
        self._publish(self.root, self.original.difference(ignore), files.difference(ignore))


class PaperWorkspace(StagedWorkspace):
    """Only sim/ and the registration handshake cross while the VM is alive."""

    ignored_outputs = ("scratch/" + _RECEIPT,)  # The controller owns receipts.

    def __init__(self, run: Path, root: Path, guard: dict):
        super().__init__(run, root, guard)
        # The controller audits and repairs unauthorized protocol edits.
        self.frozen.discard("sim/protocol.json")

    def _exchange_dir(self) -> int:
        return os.open(self.root / "scratch", os.O_DIRECTORY | os.O_NOFOLLOW)

    def request(self) -> bytes | None:
        fd = self._exchange_dir()
        try:
            return _read_at(fd, _REQUEST)
        except FileNotFoundError:
            return None
        finally:
            os.close(fd)

    def receipt(self) -> None:
        data = (self.run / "scratch" / _RECEIPT).read_bytes()
        fd = self._exchange_dir()
        try:
            name = "." + uuid4().hex
            out = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=fd)
            with os.fdopen(out, "wb") as stream:
                stream.write(data)
            os.replace(name, _RECEIPT, src_dir_fd=fd, dst_dir_fd=fd)
        finally:
            os.close(fd)

    def _sim_files(self):
        for parent, dirs, files, fd in os.fwalk(self.root / "sim", follow_symlinks=False):
            for name in dirs:
                if not stat.S_ISDIR(os.stat(name, dir_fd=fd, follow_symlinks=False).st_mode):
                    raise ValueError("Unsafe directory under sim/")
            for name in files:
                relative = (Path(parent) / name).relative_to(self.root)
                if any(_hidden(part) for part in relative.parts):
                    raise ValueError(f"Private entry under sim/: {relative}")
                yield relative.as_posix(), _read_at(fd, name)

    def stage_registration(self, request: bytes, *, first: bool) -> None:
        if first and os.path.lexists(self.root / "results.json"):
            raise ValueError("Registration request arrived after results")
        # A stable snapshot is needed for Git and both Docker replays.
        with tempfile.TemporaryDirectory(prefix="wi-registration-") as td:
            snapshot = Path(td)
            names = set()
            for name, data in self._sim_files():
                target = snapshot / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                names.add(name)
            if "sim/protocol.json" not in names:
                raise ValueError("Missing regular sim/protocol.json")
            previous = {p for p in self.original if p.startswith("sim/")}
            self._publish(snapshot, previous, names)
            self.original.difference_update(previous)
            self.original.update(names)
        (self.run / "scratch" / _REQUEST).write_bytes(request)

    def _previous_results(self) -> bytes:
        fd = os.open(self.root, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            return _read_at(fd, "results.json")
        finally:
            os.close(fd)

    def stage_previous_results(self) -> None:
        # A redesign can happen in the same invocation as its predecessor.
        # The controller needs its results to checkpoint that evaluation.
        with tempfile.TemporaryDirectory(prefix="wi-previous-") as td:
            (Path(td) / "results.json").write_bytes(self._previous_results())
            self._publish(Path(td), self.original & {"results.json"}, {"results.json"})
            self.original.add("results.json")

    def verify_registration(self, expected: dict, *, first: bool) -> None:
        actual = {name: hashlib.sha256(raw).hexdigest() for name, raw in self._sim_files()}
        changed = (os.path.lexists(self.root / "results.json") if first else
                   self._previous_results() != (self.run / "results.json").read_bytes())
        if actual != expected or changed:
            raise ValueError("Staged simulation or results changed during preflight")
