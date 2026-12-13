"""Finite, non-dereferencing Windows audit inventory and fresh-copy helpers.

Only ordinary files are read.  Symlinks, including Windows LX symlinks that
Python 3.11 reports as ordinary files, are metadata-only exclusions.  No link
target text or target content is read, and credentials never enter a new copy.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import stat
import sys


LX_SYMLINK = 0xA000001D
WINDOWS_SYMLINK = 0xA000000C
REPARSE_ATTRIBUTE = 0x400
PRIVATE_DIRECTORIES = {".git", ".executor", ".codex", ".audit_trace_bootstrap",
                       ".audit_windows_compat", ".audit_logs", "__pycache__"}
CREDENTIAL_NAMES = {"auth.json", "sandbox_users.json"}


class UnsafeInput(RuntimeError):
    pass


def _relative(value):
    if not isinstance(value, str) or not value or "\\" in value:
        raise UnsafeInput("Expected an ordinary relative POSIX path")
    p = PurePosixPath(value)
    if p.is_absolute() or PureWindowsPath(value).drive or any(x in ("", ".", "..") for x in value.split("/")):
        raise UnsafeInput("Unsafe relative input path")
    return p.as_posix()


def _exclusion(relative):
    parts = [x.casefold() for x in PurePosixPath(relative).parts]
    if any(x in CREDENTIAL_NAMES for x in parts):
        return "credential_filename_never_copied"
    if any(x in PRIVATE_DIRECTORIES or x.startswith(".audit_") for x in parts):
        return "private_or_git_metadata_not_scientific_input"
    return None


def _kind(st):
    attributes = getattr(st, "st_file_attributes", 0)
    tag = getattr(st, "st_reparse_tag", 0)
    if attributes & REPARSE_ATTRIBUTE:
        if tag in (LX_SYMLINK, WINDOWS_SYMLINK):
            return "symlink"
        raise UnsafeInput(f"Unsupported reparse metadata tag 0x{tag:x}")
    if stat.S_ISLNK(st.st_mode):
        return "symlink"
    if stat.S_ISDIR(st.st_mode):
        return "directory"
    if stat.S_ISREG(st.st_mode):
        return "file"
    raise UnsafeInput("Non-regular input object refused")


def _signature(st):
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns,
            stat.S_IFMT(st.st_mode), getattr(st, "st_file_attributes", 0),
            getattr(st, "st_reparse_tag", 0))


def _record(relative, st, kind):
    return {"path": relative, "kind": kind, "bytes": st.st_size,
            "mode": st.st_mode, "mtime_ns": st.st_mtime_ns,
            "atime_ns": st.st_atime_ns, "device": st.st_dev, "inode": st.st_ino,
            "file_attributes": getattr(st, "st_file_attributes", 0),
            "reparse_tag": getattr(st, "st_reparse_tag", 0)}


def _plain_root(path):
    path = Path(path).absolute()
    for parent in reversed((path, *path.parents)):
        st = parent.lstat()
        if _kind(st) != "directory":
            raise UnsafeInput(f"Input root ancestor is not a plain directory: {parent}")
    return path


def metadata_inventory(root, relative_paths=None, *, maximum_entries=500000):
    """Inventory a finite tree or explicit finite paths using lstat only.

    Private subtrees are represented by their excluded prefix and never entered.
    A link directory is recorded but never traversed.  Unknown reparse tags fail
    closed rather than falling back to stat/readlink/target inspection.
    """
    root = _plain_root(root)
    if type(maximum_entries) is not int or maximum_entries <= 0:
        raise UnsafeInput("A positive finite inventory limit is required")
    result = {"root": str(root), "entries": [], "excluded_private_metadata": [],
              "symlinks_not_dereferenced": [], "link_targets_read": False,
              "credential_contents_read": False, "maximum_entries": maximum_entries}
    seen = {}

    def visit(relative):
        relative = _relative(relative)
        key = relative.casefold()
        if key in seen:
            if seen[key] != relative:
                raise UnsafeInput("Case-colliding input paths refused")
            return
        seen[key] = relative
        if len(seen) > maximum_entries:
            raise UnsafeInput("Finite inventory entry bound exceeded")
        why = _exclusion(relative)
        if why:
            result["excluded_private_metadata"].append({"path": relative, "reason": why,
                "subtree_not_entered": True, "metadata_or_contents_read": False})
            return
        path = root / relative
        # Explicit descendants cannot use a link/private ancestor to enter a tree.
        for parent in PurePosixPath(relative).parents:
            if parent.as_posix() == ".":
                continue
            if _kind((root / parent.as_posix()).lstat()) != "directory":
                raise UnsafeInput("Input descendant has a non-directory or link ancestor")
        st = path.lstat()
        kind = _kind(st)
        record = _record(relative, st, kind)
        result["entries"].append(record)
        if kind == "symlink":
            result["symlinks_not_dereferenced"].append({**record,
                "reason": "lstat-only; no readlink, stat, target read or link recreation"})
        elif kind == "directory":
            with os.scandir(path) as iterator:
                names = sorted(x.name for x in iterator)
            for name in names:
                visit(relative + "/" + name)

    if relative_paths is None:
        with os.scandir(root) as iterator:
            initial = sorted(x.name for x in iterator)
    else:
        initial = sorted(_relative(x) for x in relative_paths)
        if len(initial) != len(set(initial)):
            raise UnsafeInput("Duplicate explicit input paths")
    for relative in initial:
        visit(relative)
    result["entries"].sort(key=lambda x: x["path"])
    result["scan_complete"] = True
    return result


def regular_files(root):
    """Return ordinary Path objects, without descending .git or any link."""
    inventory = metadata_inventory(root)
    return [Path(inventory["root"]) / x["path"] for x in inventory["entries"] if x["kind"] == "file"]


def _exfat_handle_attributes(kernel, handle, original_error):
    """Class-9 ERROR_INVALID_PARAMETER on a confirmed exFAT handle only."""
    import ctypes
    from ctypes import wintypes

    if original_error != 87:
        raise ctypes.WinError(original_error)
    volume = kernel.GetVolumeInformationByHandleW
    volume.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD,
                       ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD),
                       ctypes.POINTER(wintypes.DWORD), wintypes.LPWSTR, wintypes.DWORD]
    volume.restype = wintypes.BOOL
    label, filesystem = ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(256)
    serial, maximum_component, flags = wintypes.DWORD(), wintypes.DWORD(), wintypes.DWORD()
    if (not volume(handle, label, len(label), ctypes.byref(serial),
                   ctypes.byref(maximum_component), ctypes.byref(flags),
                   filesystem, len(filesystem)) or filesystem.value != "exFAT"):
        raise ctypes.WinError(original_error)

    class ByHandleInformation(ctypes.Structure):
        _fields_ = [("dwFileAttributes", wintypes.DWORD),
                    ("ftCreationTime", wintypes.FILETIME),
                    ("ftLastAccessTime", wintypes.FILETIME),
                    ("ftLastWriteTime", wintypes.FILETIME),
                    ("dwVolumeSerialNumber", wintypes.DWORD),
                    ("nFileSizeHigh", wintypes.DWORD), ("nFileSizeLow", wintypes.DWORD),
                    ("nNumberOfLinks", wintypes.DWORD),
                    ("nFileIndexHigh", wintypes.DWORD), ("nFileIndexLow", wintypes.DWORD)]

    legacy = kernel.GetFileInformationByHandle
    legacy.argtypes = [wintypes.HANDLE, ctypes.POINTER(ByHandleInformation)]
    legacy.restype = wintypes.BOOL
    information = ByHandleInformation()
    if not legacy(handle, ctypes.byref(information)):
        raise ctypes.WinError(ctypes.get_last_error())
    if information.dwVolumeSerialNumber != serial.value:
        raise UnsafeInput("Same-handle filesystem and file volume differ")
    return information.dwFileAttributes


def _open_regular(path):
    """Open the final source object without following a reparse point."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        import msvcrt

        class AttributeTag(ctypes.Structure):
            _fields_ = [("FileAttributes", wintypes.DWORD), ("ReparseTag", wintypes.DWORD)]

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        create = kernel.CreateFileW
        create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                           wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        create.restype = wintypes.HANDLE
        close = kernel.CloseHandle
        close.argtypes = [wintypes.HANDLE]
        close.restype = wintypes.BOOL
        info = kernel.GetFileInformationByHandleEx
        info.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
        info.restype = wintypes.BOOL
        handle = create(str(path), 0x80000000, 1, None, 3, 0x00200000 | 0x08000000, None)
        if handle == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            attributes = AttributeTag()
            if not info(handle, 9, ctypes.byref(attributes), ctypes.sizeof(attributes)):
                attributes.FileAttributes = _exfat_handle_attributes(
                    kernel, handle, ctypes.get_last_error())
            if attributes.FileAttributes & (REPARSE_ATTRIBUTE | 0x10):
                raise UnsafeInput("Source handle is a reparse point or directory")
            descriptor = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
            handle = None  # ownership transferred exactly once to the CRT fd
            return os.fdopen(descriptor, "rb")
        finally:
            if handle is not None:
                close(handle)
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    return os.fdopen(descriptor, "rb")


def _consume_regular(path, consume):
    path = Path(path).absolute()
    if _exclusion(path.as_posix()):
        raise UnsafeInput("Private/credential file content read refused")
    _plain_root(path.parent)
    before = path.lstat()
    if _kind(before) != "file":
        raise UnsafeInput("Content read requires an ordinary file")
    with _open_regular(path) as stream:
        opened = os.fstat(stream.fileno())
        if not stat.S_ISREG(opened.st_mode) or (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino):
            raise UnsafeInput("Source identity changed while opening")
        value = consume(stream)
        after = os.fstat(stream.fileno())
    if (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns) != (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) or _signature(path.lstat()) != _signature(before):
        raise UnsafeInput("Source changed while reading")
    return value


def read_regular_bytes(path):
    """A1/driver helper: read one proven ordinary file, never a credential."""
    return _consume_regular(path, lambda stream: stream.read())


def hash_regular_file(path):
    """Hash an ordinary file in bounded memory using the same native guard."""
    return _consume_regular(path, lambda stream: hashlib.file_digest(stream, "sha256").hexdigest())


def _make_parent(path):
    path = Path(path).absolute()
    missing = []
    current = path
    while True:
        try:
            st = current.lstat()
            if _kind(st) != "directory":
                raise UnsafeInput("Copy parent is not a plain directory")
            _plain_root(current)
            break
        except FileNotFoundError:
            missing.append(current)
            current = current.parent
    for directory in reversed(missing):
        directory.mkdir(exist_ok=False)


def _add_snapshot_directories(projection, snapshot_paths):
    """Merge metadata-only ancestors; a snapshot file's bytes are never read."""
    by_path = {row["path"]: row for row in projection["directories"]}
    skipped = projection["excluded_snapshot_members"]
    for value in snapshot_paths:
        relative = _relative(value)
        reason = _exclusion(relative)
        if reason or any(part.startswith(".audit_") for part in PurePosixPath(relative).parts):
            row = {"path": relative, "reason": reason or "private_audit_metadata",
                   "subtree_not_entered": True, "contents_read": False}
            if row not in skipped:
                skipped.append(row)
            continue
        for parent in PurePosixPath(relative).parents:
            name = parent.as_posix()
            if name == ".":
                continue
            row = by_path.setdefault(name, {"path": name, "origins": [],
                                           "snapshot_parent_of": []})
            if "snapshot_file_ancestor" not in row["origins"]:
                row["origins"].append("snapshot_file_ancestor")
            parents = row.setdefault("snapshot_parent_of", [])
            if relative not in parents:
                parents.append(relative)
    projection["directories"] = sorted(by_path.values(), key=lambda row: (row["path"].count("/"), row["path"]))
    projection["directory_paths"] = [row["path"] for row in projection["directories"]]
    return projection


def _directory_projection(source, inventory, snapshot_paths=()):
    directories = []
    for row in inventory["entries"]:
        if row["kind"] != "directory":
            continue
        directories.append({"path": row["path"], "origins": ["original_run_directory"],
                            "source_metadata": dict(row)})
    result = {"source_root": str(Path(source).absolute()), "directories": directories,
              "directory_paths": [row["path"] for row in directories],
              "excluded_private_metadata": list(inventory["excluded_private_metadata"]),
              "symlinks_not_dereferenced": inventory["symlinks_not_dereferenced"],
              "excluded_snapshot_members": [], "file_contents_read": False,
              "original_empty_directories_preserved": True,
              "phase_b_file_contents_staged_early": False}
    return _add_snapshot_directories(result, snapshot_paths)


def project_replay_directories(source, snapshot_paths=()):
    """Read-only directory projection used by both staging and static preflight.

    Preserve every ordinary original working directory, including empty ones,
    plus ancestors represented by snapshot files. Private/credential trees and
    symlinks are excluded by the same finite, non-dereferencing inventory.
    """
    source = _plain_root(source)
    return _directory_projection(source, metadata_inventory(source), snapshot_paths)


def preserve_directory_projection(destination, projection):
    """Materialize only directory names inside a new/owned replay copy."""
    source, destination = _plain_root(projection["source_root"]), _plain_root(destination)
    if source == destination or source in destination.parents or destination in source.parents:
        raise UnsafeInput("Source/directory-copy root overlap refused")
    records = []
    for row in projection["directories"]:
        relative = _relative(row["path"])
        if _exclusion(relative) or any(part.startswith(".audit_") for part in PurePosixPath(relative).parts):
            raise UnsafeInput("Private directory cannot enter replay projection: " + relative)
        original = row.get("source_metadata")
        if original is not None:
            current = (source / relative).lstat()
            if (_kind(current) != "directory" or current.st_dev != original["device"]
                    or current.st_ino != original["inode"]):
                raise UnsafeInput("Original directory identity changed: " + relative)
            _plain_root((source / relative).parent)
        target = destination / relative
        try:
            existed = target.lstat() is not None
        except FileNotFoundError:
            existed = False
        _make_parent(target)
        if _kind(target.lstat()) != "directory":
            raise UnsafeInput("Projected directory is not a plain directory: " + relative)
        records.append({"path": relative, "origins": list(row["origins"]),
                        "created": not existed, "plain_directory_verified": True,
                        "file_contents_copied": False})
    return records


def safe_fresh_copy(source, scratch, excluded_result_files=(), relative_paths=None):
    """Create a new non-results copy; never overwrite, follow, or recreate links."""
    source = _plain_root(source)
    scratch = Path(scratch).absolute()
    if any(x.casefold() in CREDENTIAL_NAMES for x in scratch.parts):
        raise UnsafeInput("Credential-named copy destination refused")
    if scratch == source or source in scratch.parents or scratch in source.parents:
        raise UnsafeInput("Source/copy root overlap refused")
    if scratch.exists() or scratch.is_symlink():
        raise FileExistsError("Fresh-copy root already exists")
    inventory = metadata_inventory(source, relative_paths)
    excluded = {_relative(x) for x in excluded_result_files}
    _make_parent(scratch.parent)
    scratch.mkdir(exist_ok=False)
    directory_projection = _directory_projection(source, inventory)
    preserved_directories = preserve_directory_projection(scratch, directory_projection)
    policy = {"copied_non_result_files": [], "excluded_result_files": sorted(excluded),
              "excluded_private_metadata": inventory["excluded_private_metadata"],
              "symlink_gaps": inventory["symlinks_not_dereferenced"],
              "symlinks_not_dereferenced": inventory["symlinks_not_dereferenced"],
              "copied_records": [], "history_retained": False,
              "history_note": "Git/private metadata excluded from new scientific scratch; phase planner uses original bound source history exports/Git.",
              "source_contents_modified": False, "link_targets_read": False,
              "credential_contents_read": False,
              "directory_projection": directory_projection,
              "preserved_directories": preserved_directories,
              "source_access_time_changes": []}
    for entry in inventory["entries"]:
        relative = entry["path"]
        if relative in excluded or entry["kind"] == "symlink":
            continue
        target = scratch / relative
        if entry["kind"] == "directory":
            _make_parent(target)
            continue
        path = source / relative
        current = path.lstat()
        current_record = _record(relative, current, _kind(current))
        differences = {key: {"inventory": entry.get(key), "current": current_record.get(key)}
                       for key in set(entry) | set(current_record)
                       if key != "atime_ns" and entry.get(key) != current_record.get(key)}
        if differences:
            raise UnsafeInput("Source metadata changed after inventory: " + relative
                              + "; changed_fields=" + ",".join(sorted(differences)))
        if current_record["atime_ns"] != entry["atime_ns"]:
            policy["source_access_time_changes"].append({"path": relative,
                "inventory_atime_ns": entry["atime_ns"], "current_atime_ns": current_record["atime_ns"],
                "reason": "Read-access timestamp only; identity, write metadata and content verification remain enforced"})
        _plain_root(path.parent)
        _make_parent(target.parent)
        digest = hashlib.sha256()
        copied = 0
        with _open_regular(path) as reader:
            opened = os.fstat(reader.fileno())
            if not stat.S_ISREG(opened.st_mode) or (opened.st_dev, opened.st_ino, opened.st_size, opened.st_mtime_ns) != (current.st_dev, current.st_ino, current.st_size, current.st_mtime_ns):
                raise UnsafeInput("Source identity changed at copy open")
            with target.open("xb") as writer:
                for block in iter(lambda: reader.read(1024 * 1024), b""):
                    writer.write(block)
                    digest.update(block)
                    copied += len(block)
                writer.flush()
                os.fsync(writer.fileno())
            after = os.fstat(reader.fileno())
        if (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns) != (current.st_dev, current.st_ino, current.st_size, current.st_mtime_ns) or _signature(path.lstat()) != _signature(current):
            raise UnsafeInput("Source changed during copy")
        if copied != entry["bytes"]:
            raise UnsafeInput("Source copy length differs")
        os.utime(target, ns=(entry["atime_ns"], entry["mtime_ns"]))
        check = hash_regular_file(target)
        if check != digest.hexdigest():
            raise UnsafeInput("New copy verification failed")
        policy["copied_non_result_files"].append(relative)
        policy["copied_records"].append({"path": relative, "bytes": copied, "sha256": check})
    policy["copied_non_result_files"].sort()
    return policy


def files(run):
    return regular_files(run)


def fresh_copy(run, scratch, inv):
    return safe_fresh_copy(run, scratch, excluded_result_files=inv["result"])
