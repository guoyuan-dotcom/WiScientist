"""Runtime CPython audit events. Installing the hook never imports study code."""
from __future__ import annotations

import hashlib
import atexit
import json
import os
from pathlib import Path
import re
import subprocess
import stat
import sys
import threading
import time
import zlib

VERSION = 1
_state = threading.local()
_installed = False
_fd = None
_settings = {}
_compressor = None
_lock = threading.RLock()
_failed = None
_original_popen_init = subprocess.Popen.__init__


def _reject_symlink_ancestors(path):
    path = Path(os.path.abspath(path))
    for candidate in (path, *path.parents):
        if candidate.is_symlink():
            raise ValueError('Audit instrumentation refuses symlink path components: ' + str(candidate))


def _absolute(value, cwd=None):
    if isinstance(value, bytes):
        value = os.fsdecode(value)
    if not isinstance(value, str):
        return None
    return os.path.abspath(os.path.join(cwd or os.getcwd(), value))


def _within(path, root):
    try:
        return os.path.commonpath([path, root]) == root
    except (ValueError, TypeError):
        return False


def _stack():
    """Retain study frames and the nearest library frame, without reading code."""
    result, external = [], []
    frame = sys._getframe(0)
    for _ in range(100):
        if frame is None:
            break
        filename = frame.f_code.co_filename
        path = _absolute(filename) if not filename.startswith('<') else None
        if path and path != __file__ and not _within(path, _settings['bootstrap']):
            row = {'path': path, 'line': frame.f_lineno, 'function': frame.f_code.co_name}
            if _within(path, _settings['run_dir']) and len(result) < 8:
                result.append(row)
            elif len(external) < 1:
                external.append(row)
        frame = frame.f_back
    return {'study_frames': result, 'nearest_library_frames': external}


def _emit(row):
    global _failed
    payload = {**row, 'hook_version': VERSION, 'pid': os.getpid(),
               'ppid': os.getppid(), 'command_id': _settings['command_id'],
               'time_ns': time.time_ns(), 'monotonic_ns': time.monotonic_ns()}
    def serializable(value):
        if isinstance(value, bytes):
            return os.fsdecode(value)
        if isinstance(value, os.PathLike):
            return os.fsdecode(os.fspath(value))
        raise TypeError('Unsupported value in audit event: ' + type(value).__name__)
    raw = (json.dumps(payload, ensure_ascii=False, separators=(',', ':'), default=serializable) + '\n').encode()
    # Full events are retained losslessly; compression avoids repeated import
    # paths taking gigabytes across thousands of ordinary Python workers.
    try:
        with _lock:
            _write(_compressor.compress(raw))
    except BaseException as exc:
        _failed = str(exc)
        raise


def _write(data):
    while data:
        count = os.write(_fd, data)
        if count <= 0:
            raise RuntimeError('Audit hook could not append its event log.')
        data = data[count:]


def _finish():
    _state.active = True
    try:
        if _fd is not None:
            if _failed:
                _emit({'event': 'logger_failure', 'reason': _failed})
            _emit({'event': 'process_end', 'normal_atexit': True, 'logger_failed': bool(_failed)})
            with _lock:
                _write(_compressor.flush(zlib.Z_FINISH))
                os.close(_fd)
    except BaseException as exc:
        os.write(2, ('AUDIT_HOOK_LOGGING_FAILED: ' + str(exc) + '\n').encode())
    finally:
        _state.active = False


def _access(mode, flags):
    mode = mode if isinstance(mode, str) else None
    flags = flags if isinstance(flags, int) else None
    if mode is not None:
        readable = mode.startswith('r') or '+' in mode
        writable = any(x in mode for x in 'wax+')
        truncating = mode.startswith('w') or mode.startswith('x')
    elif flags is not None:
        access = flags & os.O_ACCMODE
        readable = access in (os.O_RDONLY, os.O_RDWR)
        writable = access in (os.O_WRONLY, os.O_RDWR)
        truncating = bool(flags & os.O_TRUNC)
    else:
        readable = writable = truncating = None
    return {'mode': mode, 'flags': flags, 'read_capable': readable,
            'write_capable': writable, 'input_read_candidate': bool(readable and not truncating),
            'truncating': truncating}


def _hook(event, args):
    if getattr(_state, 'active', False):
        return
    if event not in {'open', 'os.rename', 'subprocess.Popen', 'os.exec', 'os.posix_spawn', 'os.fork'}:
        return
    _state.active = True
    try:
        if event == 'open':
            value = args[0] if args else None
            path = _absolute(value)
            if path == _settings['log_path']:
                return
            access = _access(args[1] if len(args) > 1 else None,
                             args[2] if len(args) > 2 else None)
            fd_kind = None
            if isinstance(value, int):
                try:
                    mode = os.fstat(value).st_mode
                    fd_kind = ('fifo' if stat.S_ISFIFO(mode) else 'socket' if stat.S_ISSOCK(mode)
                               else 'regular' if stat.S_ISREG(mode) else 'character' if stat.S_ISCHR(mode)
                               else 'other')
                except OSError:
                    fd_kind = 'unavailable'
            _emit({'event': 'open_attempt', 'raw_path': os.fsdecode(value) if isinstance(value, (str, bytes)) else None,
                   'fd': value if isinstance(value, int) else None, 'fd_kind': fd_kind, 'path': path,
                   'cwd': os.getcwd(), **access, **_stack()})
        elif event == 'os.rename':
            _emit({'event': 'rename_attempt', 'source': _absolute(args[0]),
                   'destination': _absolute(args[1]),
                   'source_dir_fd': args[2] if len(args) > 2 else None,
                   'destination_dir_fd': args[3] if len(args) > 3 else None, **_stack()})
        else:
            executable = args[0] if args else None
            argv = args[1] if len(args) > 1 else None
            _emit({'event': 'child_launch_attempt', 'audit_event': event,
                   'executable': os.fsdecode(executable) if isinstance(executable, (str, bytes)) else None,
                   'argv': list(argv) if isinstance(argv, (list, tuple)) else None,
                   'cwd': args[2] if event == 'subprocess.Popen' and len(args) > 2 and isinstance(args[2], str) else None,
                   **_stack()})
    except BaseException as exc:
        os.write(2, ('AUDIT_HOOK_LOGGING_FAILED: ' + str(exc) + '\n').encode())
        raise
    finally:
        _state.active = False


def install():
    """Called by a private sitecustomize in each ordinary Python child."""
    global _installed, _fd, _settings, _compressor
    if _installed:
        return
    run_dir = os.environ.get('WARA_AUDIT_RUN_DIR')
    log_dir = os.environ.get('WARA_AUDIT_OPEN_LOG_DIR')
    command_id = os.environ.get('WARA_AUDIT_COMMAND_ID')
    bootstrap = os.environ.get('WARA_AUDIT_BOOTSTRAP')
    if not all((run_dir, log_dir, command_id, bootstrap)):
        raise RuntimeError('Audit hook bootstrap settings are incomplete.')
    log_path = os.path.join(log_dir, str(os.getpid()) + '.jsonl.gz')
    _settings = {'run_dir': os.path.abspath(run_dir), 'command_id': command_id,
                 'bootstrap': os.path.abspath(bootstrap), 'log_path': log_path}
    _state.active = True
    try:
        _fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, 'O_BINARY', 0), 0o600)
        _compressor = zlib.compressobj(1, zlib.DEFLATED, 31)
        _installed = True
        sys.addaudithook(_hook)
        # The native Popen audit event precedes creation and has no PID. Keep
        # its raw event, and append a successful-creation event binding PID to
        # the same argv, without changing launch arguments or environments.
        subprocess.Popen.__init__ = _traced_popen_init
        _emit({'event': 'process_start', 'origin': 'sitecustomize', 'argv': list(sys.argv), 'executable': sys.executable,
               'cwd': os.getcwd(), 'run_dir': _settings['run_dir'],
               'coverage': 'CPython audit open attempts, including ordinary inherited Python subprocesses. Direct native/C++ IO is not covered.'})
        atexit.register(_finish)
        if hasattr(os, 'register_at_fork'):
            os.register_at_fork(after_in_child=_after_fork)
    finally:
        _state.active = False


def _traced_popen_init(self, args, *positional, **keywords):
    _original_popen_init(self, args, *positional, **keywords)
    _state.active = True
    try:
        _emit({'event': 'child_spawn_result', 'child_pid': self.pid,
               'argv': list(args) if isinstance(args, (tuple, list)) else args,
               'cwd': keywords.get('cwd'), **_stack()})
    finally:
        _state.active = False


def _after_fork():
    """A fork inherits hooks but must never share compressor/fd with its parent."""
    global _fd, _compressor, _lock, _state, _failed
    _state = threading.local(); _state.active = True
    _lock = threading.RLock(); _failed = None
    try:
        os.close(_fd)
        _settings['log_path'] = os.path.join(os.environ['WARA_AUDIT_OPEN_LOG_DIR'], str(os.getpid()) + '.jsonl.gz')
        _fd = os.open(_settings['log_path'], os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, 'O_BINARY', 0), 0o600)
        _compressor = zlib.compressobj(1, zlib.DEFLATED, 31)
        _emit({'event': 'process_start', 'origin': 'fork', 'argv': list(sys.argv),
               'executable': sys.executable, 'cwd': os.getcwd(), 'run_dir': _settings['run_dir']})
    except BaseException as exc:
        os.write(2, ('AUDIT_HOOK_FORK_FAILED: ' + str(exc) + '\n').encode())
        os._exit(74)
    finally:
        _state.active = False


def prepare_environment(scratch, log_dir, env, command_id, *, v27_outcomes=False):
    """Return (full copied environment, instrumentation manifest); no study edits."""
    scratch, log_dir = Path(scratch).absolute(), Path(log_dir).absolute()
    _reject_symlink_ancestors(scratch); _reject_symlink_ancestors(log_dir)
    if not re.fullmatch(r'[A-Za-z0-9_.-]+', str(command_id)):
        raise ValueError('Unsafe audit command identifier.')
    if not scratch.is_dir() or scratch.is_symlink():
        raise ValueError('Audit scratch must be an existing regular directory.')
    bootstrap = scratch / '.audit_trace_bootstrap'
    for path in (bootstrap, log_dir):
        if path.is_symlink():
            raise ValueError('Audit instrumentation refuses symlink directories.')
        path.mkdir(parents=True, exist_ok=True)
    module_bytes = Path(__file__).read_bytes()
    source = ("import os,sys\ntry:\n from audit_open_hook import install\n install()\n"
              "except BaseException as exc:\n sys.stderr.write('AUDIT_HOOK_BOOTSTRAP_FAILED: '+str(exc)+'\\n')\n os._exit(74)\n")
    bootstrap_files = [(bootstrap / 'audit_open_hook.py', module_bytes)]
    outcome_hash = None
    if v27_outcomes:
        outcome_bytes = Path(__file__).with_name('audit_v27_io_hook.py').read_bytes()
        outcome_hash = hashlib.sha256(outcome_bytes).hexdigest()
        bootstrap_files.append((bootstrap / 'audit_v27_io_hook.py', outcome_bytes))
        source += ("try:\n from audit_v27_io_hook import install as install_outcomes\n install_outcomes()\n"
                   "except BaseException as exc:\n sys.stderr.write('AUDIT_OUTCOME_HOOK_FAILED: '+str(exc)+'\\n')\n os._exit(74)\n")
    bootstrap_files.append((bootstrap / 'sitecustomize.py', source.encode()))
    for path, data in bootstrap_files:
        if path.is_symlink():
            raise ValueError('Audit instrumentation refuses symlink files.')
        if path.exists() and path.read_bytes() != data:
            raise ValueError('Existing audit bootstrap differs; preserve it and choose a new bootstrap directory.')
        if not path.exists():
            with path.open('xb') as stream:
                stream.write(data)
    effective = dict(env)
    original_pythonpath = effective.get('PYTHONPATH')
    effective.update(WARA_AUDIT_RUN_DIR=str(scratch), WARA_AUDIT_OPEN_LOG_DIR=str(log_dir),
                     WARA_AUDIT_COMMAND_ID=str(command_id), WARA_AUDIT_BOOTSTRAP=str(bootstrap))
    effective['PYTHONPATH'] = str(bootstrap) + (os.pathsep + original_pythonpath if original_pythonpath else '')
    return effective, {'method': 'python_audit_hook', 'command_id': str(command_id),
                       'log_dir': str(log_dir), 'bootstrap': str(bootstrap),
                       'log_format': 'lossless_per_PID_gzip_JSONL_level_1',
                       'hook_sha256': hashlib.sha256(module_bytes).hexdigest(),
                       'v27_open_outcomes': v27_outcomes, 'outcome_hook_sha256': outcome_hash,
                       'original_pythonpath': original_pythonpath, 'effective_pythonpath': effective['PYTHONPATH'],
                       'environment_changes': {k: {'original': env.get(k), 'effective': effective[k]}
                                               for k in effective if env.get(k) != effective[k]},
                       'event_semantics': 'open_attempt precedes OS open; it is not proof of successful read or bytes consumed.',
                       'coverage_limits': ['Python -S/-I or replacement child environments can suppress sitecustomize.',
                                           'Direct native/C++ file IO has no CPython open audit event.',
                                           'Source files are unmodified; only private tracing bootstrap settings are added.']}
