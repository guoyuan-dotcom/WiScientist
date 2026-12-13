"""Opt-in v2.7 open outcomes; the original CPython open_attempt stream is retained."""
from __future__ import annotations
import builtins
import io
import os
import audit_open_hook as hook

_installed = False


def _wrapper(original, interface):
    def opened(file, *args, **kwargs):
        if getattr(hook._state, 'active', False):
            return original(file, *args, **kwargs)
        try:
            raw = os.fspath(file)
            path = hook._absolute(raw)
        except TypeError:
            path = None
        local = path is not None and hook._within(path, hook._settings['run_dir'])
        mode = (args[0] if args else kwargs.get('mode', 'r')) if interface != 'os.open' else None
        flags = (args[0] if args else kwargs.get('flags')) if interface == 'os.open' else None
        access = hook._access(mode, flags)
        try:
            result = original(file, *args, **kwargs)
        except OSError as exc:
            if local:
                hook._state.active = True
                try:
                    hook._emit({'event': 'open_result', 'interface': interface, 'path': path,
                                'cwd': os.getcwd(), 'success': False, 'errno': exc.errno,
                                'exception': type(exc).__name__, **access, **hook._stack()})
                finally:
                    hook._state.active = False
            raise
        if local:
            hook._state.active = True
            try:
                hook._emit({'event': 'open_result', 'interface': interface, 'path': path,
                            'cwd': os.getcwd(), 'success': True, 'errno': None,
                            **access, **hook._stack()})
            finally:
                hook._state.active = False
        return result
    return opened


def install():
    global _installed
    if not _installed:
        builtins.open = _wrapper(builtins.open, 'builtins.open')
        io.open = _wrapper(io.open, 'io.open')
        os.open = _wrapper(os.open, 'os.open')
        _installed = True
