#!/usr/bin/env python3
"""Read-only binary numeric adapters, invoked separately from reproduction."""
import builtins
import importlib
import io
import json
import math
import os
from pathlib import Path
import pickle
import pickletools
import re
import sys

NUMERIC_STRING = re.compile(r'[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?')


class RestrictedNumericUnpickler(pickle.Unpickler):
    """No arbitrary module/class resolution or external persistent IDs."""
    BUILTINS = {'dict', 'list', 'tuple', 'set', 'frozenset', 'str', 'bytes', 'bytearray',
                'int', 'float', 'complex', 'bool', 'slice', 'range'}
    NUMPY = {('numpy', 'ndarray'), ('numpy', 'dtype'),
             ('numpy.core.multiarray', '_reconstruct'), ('numpy._core.multiarray', '_reconstruct'),
             ('numpy.core.multiarray', 'scalar'), ('numpy._core.multiarray', 'scalar'),
             ('numpy.core.numeric', '_frombuffer'), ('numpy._core.numeric', '_frombuffer')}

    def find_class(self, module, name):
        if module == 'builtins' and name in self.BUILTINS:
            return getattr(builtins, name)
        if (module, name) in self.NUMPY:
            return getattr(importlib.import_module(module), name)
        raise pickle.UnpicklingError(f'Forbidden pickle global: {module}.{name}')

    def persistent_load(self, pid):
        raise pickle.UnpicklingError('External persistent pickle IDs are forbidden')


def restricted_pickle(path):
    payload = path.read_bytes()
    # Extension registries may bypass find_class if populated by another library.
    for opcode, _, _ in pickletools.genops(payload):
        if opcode.name in {'EXT1', 'EXT2', 'EXT4', 'PERSID', 'BINPERSID'}:
            raise pickle.UnpicklingError(f'Unsupported external/extension pickle opcode: {opcode.name}')
    return RestrictedNumericUnpickler(io.BytesIO(payload)).load()


def collect_numbers(value, values, seen=None):
    seen = set() if seen is None else seen
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, (int, float)):
        number = float(value)
        if math.isfinite(number):
            values.add(number)
        return
    if isinstance(value, complex):
        collect_numbers(value.real, values, seen)
        collect_numbers(value.imag, values, seen)
        return
    if isinstance(value, str):
        if NUMERIC_STRING.fullmatch(value.strip()):
            collect_numbers(float(value), values, seen)
        return
    if isinstance(value, (dict, list, tuple, set, frozenset)):
        if id(value) in seen:
            return
        seen.add(id(value))
        for child in value.values() if isinstance(value, dict) else value:
            collect_numbers(child, values, seen)
        return
    # Only actual NumPy containers/scalars created by the explicit whitelist.
    if type(value).__module__.split('.')[0] == 'numpy':
        import numpy as np
        if isinstance(value, np.ndarray):
            if id(value) in seen:
                return
            seen.add(id(value))
            if value.dtype.names:
                for field in value.dtype.names:
                    collect_numbers(value[field], values, seen)
            else:
                for child in value.flat:
                    if isinstance(child, np.generic):
                        child = child.item()
                    collect_numbers(child, values, seen)
        elif isinstance(value, np.generic):
            if value.dtype.names:
                for field in value.dtype.names:
                    collect_numbers(value[field], values, seen)
            else:
                collect_numbers(value.item(), values, seen)


def hdf5_numbers(path):
    if 'h5py' in sys.modules:
        return [], ['HDF5 binary adapter requires a fresh process so plugin controls are set before importing h5py.'], 'plugin_initialization_unverified'
    os.environ['HDF5_PLUGIN_PRELOAD'] = '::'
    os.environ['HDF5_PLUGIN_PATH'] = ''
    try:
        import h5py
    except ImportError:
        return [], ['HDF5 reader implemented, but h5py is unavailable in the selected read-only audit backend; no dependency was installed.'], 'missing_h5py'
    values, gaps = set(), []
    # HDF5 documents PRELOAD="::" as disabling all dynamic plugins. h5py exposes
    # search-path removal, but current versions do not expose H5PLset_loading_state.
    if not hasattr(h5py, 'h5pl') or not all(hasattr(h5py.h5pl, name) for name in ('size', 'remove')):
        return [], ['Selected h5py backend cannot clear dynamic HDF5 plugin search paths; data reading refused.'], 'unsupported_plugin_control'
    while h5py.h5pl.size():
        h5py.h5pl.remove(0)
    if hasattr(h5py.h5pl, 'set_loading_state'):
        h5py.h5pl.set_loading_state(0)
    with h5py.File(path, 'r', driver='sec2') as handle:
        def attributes(obj):
            for name in obj.attrs:
                collect_numbers(obj.attrs[name], values)
            if isinstance(obj, h5py.Group):
                for name in obj.keys():
                    link = obj.get(name, getlink=True)
                    if isinstance(link, (h5py.ExternalLink, h5py.SoftLink)):
                        gaps.append(f'{obj.name}/{name}: soft/external link was not dereferenced')

        attributes(handle)

        def visitor(name, obj):
            attributes(obj)
            if not isinstance(obj, h5py.Dataset):
                return
            if obj.is_virtual or obj.external:
                gaps.append(f'{name}: external/virtual dataset storage was not accessed')
                return
            properties = obj.id.get_create_plist()
            unsupported = [properties.get_filter(i)[0] for i in range(properties.get_nfilters()) if properties.get_filter(i)[0] not in {1, 2, 3, 4, 5, 6}]
            if unsupported:
                gaps.append(f'{name}: non-builtin HDF5 filters {unsupported} were not loaded or read')
                return
            if obj.shape is None:
                return
            if obj.shape == ():
                collect_numbers(obj[()], values)
            elif obj.chunks:
                for selection in obj.iter_chunks():
                    collect_numbers(obj[selection], values)
            else:
                row_bytes = max(1, math.prod(obj.shape[1:]) * max(1, obj.dtype.itemsize))
                step = max(1, 65536 // row_bytes)
                for start in range(0, obj.shape[0], step):
                    collect_numbers(obj[start:start + step], values)
        # h5py visititems traverses hard-linked objects; soft/external links are ignored.
        handle.visititems(visitor)
    return sorted(values), gaps, 'h5py_read_only_no_external_storage'


def read_binary(path):
    if path.is_symlink():
        raise ValueError('Binary reader does not dereference file symlinks')
    suffix = path.suffix.lower()
    if suffix in {'.h5', '.hdf5'}:
        values, gaps, backend = hdf5_numbers(path)
        return {'values': values, 'gaps': gaps, 'backend': backend}
    if suffix in {'.pickle', '.pkl'}:
        value = restricted_pickle(path)
        values = set()
        collect_numbers(value, values)
        return {'values': sorted(values), 'gaps': [], 'backend': 'restricted_builtin_numpy_pickle'}
    if suffix in {'.yaml', '.yml'}:
        try:
            import yaml
        except ImportError:
            return {'values': [], 'gaps': ['Safe YAML configuration reader unavailable in the selected existing backend; no dependency installed.'], 'backend': 'missing_safe_yaml'}
        value = yaml.safe_load(path.read_text())
        values = set()
        collect_numbers(value, values)
        return {'values': sorted(values), 'gaps': [], 'backend': 'yaml_safe_load_configuration'}
    raise ValueError(f'Unsupported binary adapter format: {suffix}')


def main():
    if len(sys.argv) != 2:
        raise SystemExit('Usage: numeric_readers.py FILE')
    path = Path(sys.argv[1])
    try:
        data = read_binary(path)
    except Exception as exc:
        data = {'values': [], 'gaps': [f'{type(exc).__name__}: {exc}'], 'backend': 'rejected_or_unavailable'}
    print(json.dumps(data, allow_nan=False))


if __name__ == '__main__':
    main()
