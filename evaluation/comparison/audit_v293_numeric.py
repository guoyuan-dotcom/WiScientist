"""Version 2.9 structured numerical reading, additional to strict byte/pixels.

Data values are paired by original structural paths, never by a new value set.
Legacy A2 rows carry match={file,saved_value,scale}, without a field path. For
these rows every exact original-value candidate is recorded and ALL paired new
fields must meet that row's printed tolerance. Ambiguity remains explicit.
An explicit JSON-pointer field_path on the row or its match avoids ambiguity.

JSON numeric-looking strings and CSV/TSV cells are numeric; bool is not. Object
key order and numeric dtype width do not matter. Numeric field paths and
list/array shapes containing numeric positions remain paired. Nonnumeric
comments/labels and purely nonnumeric branches are recorded separately and do
not impose an additional numerical equality rule. Fixed substrings match case-insensitively in actual
field components (including enclosing named fields), not filenames or indices.
Every excluded leaf is listed, even when absent in one side. Manuscript number
checks take precedence over exclusions. Complex array components are compared
separately; corresponding NaNs and same-sign infinities compare equal while
their legacy nonfinite gap records remain available as separate diagnostics.
Other nonfinite pairs remain explicit comparison gaps. Text formats are
supported only for genuinely bound manuscript numbers at paired line/token
positions, with no inference from other textual numbers or byte equality.
"""
from __future__ import annotations

import copy
import csv
from decimal import Decimal, InvalidOperation, localcontext
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
import zipfile

from audit_v29_safe_copy import read_regular_bytes, UnsafeInput
import audit_v293_json_stream as _json_stream

# Explicit private recovery binding; ordinary callers retain their old lists.
# This callback only selects representation, never comparison rules.
_legacy_result_arrays = None


POLICY = 'v2.9_structural_numeric_comparison'
SET_ASIDE_SUBSTRINGS = ('time', 'elapsed', 'wall', 'duration', 'timestamp', 'utc',
    'date', 'retry', 'attempt', 'pid', 'host', 'platform', 'version', 'path', 'cwd')
DATA_EXTENSIONS = frozenset({'.json', '.csv', '.tsv', '.npz', '.npy'})
FIGURE_EXTENSIONS = frozenset({'.pdf', '.png', '.jpg', '.jpeg', '.svg', '.eps'})
TEXT_EXTENSIONS = frozenset({'.tex', '.txt', '.md', '.log', '.out', '.err'})
_NUMBER = re.compile(r'[+-]?(?:(?:\d{1,3}(?:,\d{3})+)|\d+)(?:\.\d*)?(?:[eE][+-]?\d+)?|[+-]?\.\d+(?:[eE][+-]?\d+)?')
_NONFINITE_LITERAL = re.compile(r'[+-]?(?:inf(?:inity)?|nan)', re.IGNORECASE)


def _decimal(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float, Decimal)):
        return Decimal(str(value))
    if isinstance(value, str) and _NUMBER.fullmatch(value.strip()):
        return Decimal(value.strip().replace(',', ''))
    if isinstance(value, str) and _NONFINITE_LITERAL.fullmatch(value.strip()):
        return Decimal(value.strip())
    return None


def _same_nonfinite(left, right):
    if left is None or right is None:
        return False
    return (left.is_nan() and right.is_nan()) or (
        left.is_infinite() and right.is_infinite()
        and left.is_signed() == right.is_signed())


def _display(value):
    if isinstance(value, Decimal): return str(value)
    if isinstance(value, bytes): return {'bytes_hex': value.hex()}
    return value


def _shift(value, exponent):
    parts = value.as_tuple()
    return Decimal((parts.sign, parts.digits, parts.exponent + exponent))


def _within(left, right, tolerance):
    if not all(value.is_finite() for value in (left, right, tolerance)): return False
    # Preserve exact JSON decimals even beyond the process's default precision.
    high = max(value.adjusted() for value in (left, right, tolerance))
    low = min(value.as_tuple().exponent for value in (left, right, tolerance))
    with localcontext() as context:
        context.prec = max(28, high - low + 3)
        return abs(left - right) <= tolerance


def _pointer(parts):
    return '/' + '/'.join(str(part).replace('~', '~0').replace('/', '~1') for part in parts) if parts else ''


def _excluded(parts):
    for part in parts:
        if isinstance(part, str):
            matches = [word for word in SET_ASIDE_SUBSTRINGS if word in part.casefold()]
            if matches: return {'field': part, 'substrings': matches}
    return None


def _file(path):
    path = Path(path)
    before = path.lstat()
    try:
        raw = read_regular_bytes(path)
    except UnsafeInput as error:
        raise ValueError('Input is not an ordinary file: ' + str(error)) from error
    after = path.lstat()
    identity = lambda row: (row.st_dev, row.st_ino, row.st_size, row.st_mtime_ns,
        row.st_mode, getattr(row, 'st_file_attributes', 0), getattr(row, 'st_reparse_tag', 0))
    if identity(before) != identity(after) or len(raw) != before.st_size:
        raise ValueError('File changed during numerical reading')
    return raw, {'path': str(path), 'sha256': hashlib.sha256(raw).hexdigest(), 'bytes': len(raw)}


def _json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result: raise ValueError('Duplicate JSON field: ' + key)
        result[key] = value
    return result


def _structured(raw, suffix, *, reading_observer=None, side=None):
    numbers, labels, containers = {}, {}, {}
    def visit(value, path=()):
        if reading_observer is not None:
            reading_observer.observe_scalar(side, path, value)
        number = _decimal(value)
        if number is not None:
            numbers[path] = number
        elif isinstance(value, dict):
            containers[path] = ('object',)
            for key, child in value.items(): visit(child, path + (str(key),))
        elif isinstance(value, (list, tuple)):
            containers[path] = ('array', len(value))
            for index, child in enumerate(value): visit(child, path + (index,))
        else:
            labels[path] = (type(value).__name__, _display(value))
    if suffix == '.json':
        number = Decimal if reading_observer is None else reading_observer.number_token
        visit(json.loads(raw.decode('utf-8-sig'), parse_float=number, parse_int=number,
            parse_constant=number, object_pairs_hook=_json_object))
    elif suffix in {'.csv', '.tsv'}:
        rows = list(csv.reader(io.StringIO(raw.decode('utf-8-sig')), delimiter='\t' if suffix == '.tsv' else ','))
        width = len(rows[0]) if rows else 0
        if any(len(row) != width for row in rows): raise ValueError('Ragged CSV/TSV rows')
        header = bool(rows and rows[0] and all(cell and _decimal(cell) is None for cell in rows[0])
                      and len(set(rows[0])) == width)
        names = rows[0] if header else list(range(width))
        data = rows[1:] if header else rows
        containers[()] = ('table', len(data), tuple(names))
        for index, row in enumerate(data):
            for name, value in zip(names, row): visit(value, ('rows', index, name))
    else:
        import numpy as np
        def array(value, path):
            if not isinstance(value, np.ndarray): raise ValueError('NPY/NPZ member is not an array')
            if value.dtype.hasobject: raise ValueError('Object arrays are not deserialized')
            containers[path] = ('ndarray', tuple(value.shape))
            if value.dtype.names:
                for name in value.dtype.names: array(value[name], path + (name,))
                return
            for index in np.ndindex(value.shape):
                cell = value[index].item()
                if isinstance(cell, complex):
                    visit(cell.real, path + index + ('real',)); visit(cell.imag, path + index + ('imag',))
                else: visit(cell, path + index)
        if suffix == '.npy':
            array(np.load(io.BytesIO(raw), allow_pickle=False), ())
        else:
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                names = archive.namelist()
                if len(names) != len(set(names)): raise ValueError('Duplicate NPZ archive member')
            with np.load(io.BytesIO(raw), allow_pickle=False) as archive:
                for name in archive.files: array(archive[name], ('arrays', name))
    return numbers, labels, containers


def _text_numbers(raw):
    values = {}
    for line_number, line in enumerate(raw.decode('utf-8-sig').splitlines(), 1):
        for token_number, match in enumerate(_NUMBER.finditer(line)):
            values[('line', line_number, 'token', token_number)] = _decimal(match.group(0))
    return values, {}, {}


def _same_path(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _binding_for_file(binding, saved):
    match = binding.get('match')
    if not isinstance(match, dict) or not isinstance(match.get('file'), str): return False
    name = match['file'].replace('\\', '/')
    if '..' in name.split('/'): return False
    if os.path.isabs(match['file']): return _same_path(match['file'], saved)
    return str(saved).replace('\\', '/').endswith('/' + name) or str(saved).replace('\\', '/') == name


def _printed_checks(bindings, saved, left, right):
    rows, gaps = [], []
    pointers = {_pointer(path): path for path in left}
    for binding in bindings:
        row = {'binding': copy.deepcopy(binding), 'reproduced': False, 'fields': []}
        rows.append(row)
        try:
            if not isinstance(binding, dict) or not _binding_for_file(binding, saved):
                raise ValueError('Manuscript binding does not identify this original file')
            match = binding['match']
            field = binding.get('field_path', match.get('field_path', match.get('json_pointer')))
            if isinstance(field, (list, tuple)): field = _pointer(field)
            if field is not None:
                if not isinstance(field, str) or field not in pointers: raise ValueError('Explicit bound field path absent')
                candidates = [pointers[field]]; row['path_resolution'] = 'explicit_original_field_path'
            else:
                original = _decimal(match.get('saved_value'))
                if original is None or not original.is_finite(): raise ValueError('Original A2 saved value unavailable')
                # Old A2 stored floats, including values originally read from binary arrays.
                candidates = [path for path, value in left.items() if value.is_finite() and
                    (value == original or (type(match.get('saved_value')) is float and float(value) == match['saved_value']))]
                if not candidates: raise ValueError('No original structural field matches the saved A2 value')
                row['path_resolution'] = 'all_original_saved_value_candidates'
            row['ambiguous_original_field'] = len(candidates) > 1
            row['ambiguity_policy'] = 'Every original candidate must pass at the same regenerated field path'
            center, tolerance = _decimal(binding.get('value')), _decimal(binding.get('tolerance'))
            if center is None or tolerance is None or not center.is_finite() or not tolerance.is_finite() or tolerance < 0:
                raise ValueError('Original printed value/tolerance unavailable')
            scale = match.get('scale', 'printed_value')
            if scale == 'fraction_to_percent': center = _shift(center, -2); tolerance = _shift(tolerance, -2)
            elif scale != 'printed_value': raise ValueError('Unsupported original A2 scale')
            for path in candidates:
                actual = right.get(path)
                original_matches = _within(left[path], center, tolerance)
                passed = original_matches and actual is not None and _within(actual, center, tolerance)
                row['fields'].append({'path': _pointer(path), 'saved': str(left[path]),
                    'regenerated': str(actual) if actual is not None else None,
                    'printed_center_in_data_units': str(center), 'tolerance_in_data_units': str(tolerance),
                    'original_within_printed_precision': original_matches, 'reproduced': passed})
            row['reproduced'] = bool(row['fields']) and all(value['reproduced'] for value in row['fields'])
        except (ValueError, TypeError, InvalidOperation, OverflowError) as error:
            row['gap'] = str(error); gaps.append({'kind': 'manuscript_binding_unresolved', 'detail': str(error)})
    return rows, gaps


def _has_event(evidence, path, write):
    if not isinstance(evidence, list): return False
    for row in evidence:
        if not isinstance(row, dict): continue
        event = row.get('event') if isinstance(row.get('event'), dict) else row
        if (isinstance(event.get('path'), str) and _same_path(event['path'], path)
                and event.get('success') is True
                and event.get('write_capable' if write else 'read_capable') is True): return True
    return False


def _figure(raw, regenerated_ref, evidence):
    gaps = []
    if not isinstance(evidence, dict): return [{'kind': 'figure_provenance_missing'}]
    command = evidence.get('command', {})
    source = command.get('source') if isinstance(command, dict) else None
    documented = source == 'documentation' or isinstance(source, dict) and source.get('kind') == 'documentation'
    if (not documented or command.get('returncode') != 0 or not isinstance(command.get('argv'), list)
            or not command['argv']): gaps.append({'kind': 'figure_documented_command_missing'})
    outputs = command.get('written_outputs', []) if isinstance(command, dict) else []
    matches = [row for row in outputs if isinstance(row, dict) and
        all(row.get(key) == regenerated_ref[key] for key in ('path', 'sha256', 'bytes'))]
    if not matches or not any(_has_event(row.get('write_evidence'), regenerated_ref['path'], True) for row in matches):
        gaps.append({'kind': 'figure_bound_successful_write_missing'})
    upstream = evidence.get('upstream')
    if not isinstance(upstream, list) or not upstream: gaps.append({'kind': 'figure_numeric_data_dependencies_missing'})
    else:
        for row in upstream:
            comparison = row.get('comparison', {}) if isinstance(row, dict) else {}
            restored = comparison.get('set_aside') is True
            data_ref = comparison.get('restored_copy' if restored else 'regenerated') or {}
            binding = comparison.get('restored_input') or {}
            if restored:
                # Section 2.7(i) sets a verified restored input aside without
                # pretending it was regenerated. Designation is the separate
                # final M1(c) condition. The figure still needs an observed
                # read of those exact retained bytes.
                valid = (comparison.get('restored_input_binding_verified') is True
                    and binding.get('source_sha256_verified') is True
                    and binding.get('sha256') == binding.get('restored_sha256') == data_ref.get('sha256'))
            else:
                valid = comparison.get('numerically_reproduced') is True
            valid = valid and comparison.get('policy') == POLICY
            try:
                _, actual = _file(data_ref['path'])
                valid = valid and all(actual[key] == data_ref.get(key) for key in ('path', 'sha256', 'bytes'))
                valid = valid and _has_event(row.get('read_evidence'), actual['path'], False)
            except (OSError, ValueError, KeyError, TypeError): valid = False
            if not valid: gaps.append({'kind': 'figure_upstream_not_verified_numerically', 'path': data_ref.get('path')})
    suffix = Path(regenerated_ref['path']).suffix.lower()
    try:
        if suffix in {'.png', '.jpg', '.jpeg'}:
            from PIL import Image
            with Image.open(io.BytesIO(raw)) as image:
                if image.width <= 0 or image.height <= 0: raise ValueError('Empty image')
                if image.format != ('PNG' if suffix == '.png' else 'JPEG'):
                    raise ValueError('Image format differs from figure extension')
                image.verify()
        elif suffix == '.svg':
            if ET.fromstring(raw).tag.rsplit('}', 1)[-1] != 'svg': raise ValueError('No SVG root')
        elif suffix == '.pdf':
            executable = evidence.get('validator_executable') or shutil.which('pdfinfo')
            if not executable: raise ValueError('No PDF validator available')
            if Path(executable).name.casefold() not in {'pdfinfo', 'pdfinfo.exe'}:
                raise ValueError('PDF metadata validator must be pdfinfo')
            process = subprocess.run([str(executable), regenerated_ref['path']], capture_output=True,
                timeout=30, check=False)
            if process.returncode or not re.search(rb'(?m)^Pages:\s*[1-9][0-9]*\s*$', process.stdout):
                raise ValueError('PDF validator did not confirm at least one page')
        else: raise ValueError('Unsupported figure decoder: ' + suffix)
    except (OSError, ValueError, ImportError, subprocess.SubprocessError, ET.ParseError) as error:
        gaps.append({'kind': 'figure_invalid_or_unvalidated', 'detail': str(error)})
    return gaps


def compare_file(saved, regenerated, *, manuscript_bindings=(), figure_evidence=None,
                 reading_observer=None):
    """Compare one closure file without executing study code or changing files.

    Figure evidence uses command.{argv,source,returncode,written_outputs}; each
    output is an exact FileRef plus successful write_evidence. Upstream rows
    contain an actual compare_file result and successful read_evidence. The
    driver binds those raw events to the command/complete dependency set.
    """
    result = {'policy': POLICY, 'raw_byte_equal': False, 'numerically_reproduced': False,
        'set_aside': [], 'per_number': [], 'diagnostics': [], 'numeric_comparisons': [],
        'non_decisive_differences': [], 'legacy_nonfinite_diagnostics': []}
    if _legacy_result_arrays is not None:
        _legacy_result_arrays(result)
    try:
        suffix = Path(saved).suffix.lower()
        streamed_json = suffix == '.json' and _json_stream.compatible(reading_observer, globals())
        if streamed_json:
            result['saved'] = _json_stream.file_ref(saved)
            result['regenerated'] = _json_stream.file_ref(regenerated)
            result['raw_byte_equal'] = _json_stream.raw_equal(saved, regenerated,
                result['saved'], result['regenerated'])
        else:
            old_raw, result['saved'] = _file(saved)
            new_raw, result['regenerated'] = _file(regenerated)
            result['raw_byte_equal'] = old_raw == new_raw
        if suffix in FIGURE_EXTENSIONS:
            del old_raw  # Byte equality and saved FileRef are already recorded.
            result['diagnostics'] = _figure(new_raw, result['regenerated'], figure_evidence)
            del new_raw  # Figure validation has consumed its final raw-byte input.
            result['reading_kind'] = 'figure_validity_and_data_provenance'
            # Figures follow §2(v)'s valid-file/data-provenance route. Their
            # PDF bytes and rendered pixels are not numeric field containers.
            # Preserve any A2 association; numeric precision is judged on the
            # data comparisons bound to the figure-writing command.
            result['manuscript_bindings_recorded_without_parsing_figure'] = copy.deepcopy(list(manuscript_bindings))
            result['restored_figure_inputs'] = [
                {'file': copy.deepcopy(row['comparison'].get('restored_copy')),
                 'designated_fixed': (row['comparison'].get('restored_input') or {}).get('designated_fixed') is True,
                 'regenerated': False, 'numerically_reproduced': None,
                 'designation_affects_M1c_separately': True}
                for row in (figure_evidence if isinstance(figure_evidence, dict) else {}).get('upstream') or []
                if isinstance(row, dict) and isinstance(row.get('comparison'), dict)
                and row['comparison'].get('set_aside') is True]
            result['numerically_reproduced'] = not result['diagnostics']
            result['pixel_comparison_judged_by_numerical_reading'] = False
            return result
        structured = suffix in DATA_EXTENSIONS
        if streamed_json:
            left, labels, containers = _json_stream.structured_json(saved, result['saved'], globals(),
                reading_observer=reading_observer, side='saved')
            right, new_labels, new_containers = _json_stream.structured_json(regenerated, result['regenerated'], globals(),
                reading_observer=reading_observer, side='regenerated')
        elif structured:
            if reading_observer is None:
                left, labels, containers = _structured(old_raw, suffix)
            else:
                left, labels, containers = _structured(old_raw, suffix,
                    reading_observer=reading_observer, side='saved')
            del old_raw  # No later branch reads the original raw bytes.
            if reading_observer is None:
                right, new_labels, new_containers = _structured(new_raw, suffix)
            else:
                right, new_labels, new_containers = _structured(new_raw, suffix,
                    reading_observer=reading_observer, side='regenerated')
            del new_raw  # Parsed records retain every required value.
        elif suffix in TEXT_EXTENSIONS and manuscript_bindings:
            left, labels, containers = _text_numbers(old_raw)
            del old_raw
            right, new_labels, new_containers = _text_numbers(new_raw)
            del new_raw
        else:
            result['diagnostics'].append({'kind': 'unsupported_numeric_type_or_no_bound_text_numbers', 'suffix': suffix})
            return result
        if reading_observer is not None:
            reading_observer.parsed(left, right, labels, new_labels,
                containers, new_containers, structured)
        result['per_number'], binding_gaps = _printed_checks(manuscript_bindings, saved, left, right)
        result['diagnostics'].extend(binding_gaps)
        bound_paths = {item['path'] for row in result['per_number'] for item in row['fields']}
        if structured:
            for path in sorted(set(left) | set(right) | set(labels) | set(new_labels), key=_pointer):
                exclusion = _excluded(path)
                if exclusion:
                    result['set_aside'].append({'path': _pointer(path), **exclusion,
                        'saved': _display(left.get(path, labels.get(path))),
                        'regenerated': _display(right.get(path, new_labels.get(path))),
                        'manuscript_precision_still_checked': _pointer(path) in bound_paths})
                    continue
                if path in left or path in right:
                    if _pointer(path) in bound_paths:
                        continue  # Printed precision applies; relative tolerance is for OTHER values.
                    a, b = left.get(path), right.get(path)
                    if any(value is not None and not value.is_finite() for value in (a, b)):
                        legacy = {'kind': 'nonfinite_numeric_value', 'path': _pointer(path)}
                        passed = _same_nonfinite(a, b)
                        result['legacy_nonfinite_diagnostics'].append({
                            **legacy, 'saved': str(a) if a is not None else None,
                            'regenerated': str(b) if b is not None else None,
                            'same_nonfinite': passed,
                            'comparison_rule': 'corresponding_nan_or_same_sign_infinity'})
                        if not passed:
                            result['diagnostics'].append(legacy)
                        result['numeric_comparisons'].append({'path': _pointer(path),
                            'saved': str(a) if a is not None else None,
                            'regenerated': str(b) if b is not None else None,
                            'tolerance': None, 'reproduced': passed})
                        continue
                    tolerance = Decimal('1e-9') if a == 0 else _shift(a.copy_abs(), -6) if a is not None and a.is_finite() else None
                    passed = (a is not None and b is not None and a.is_finite() and b.is_finite()
                              and _within(a, b, tolerance))
                    result['numeric_comparisons'].append({'path': _pointer(path),
                        'saved': str(a) if a is not None else None, 'regenerated': str(b) if b is not None else None,
                        'tolerance': str(tolerance) if tolerance is not None else None, 'reproduced': passed})
                elif labels.get(path) != new_labels.get(path):
                    result['non_decisive_differences'].append({'kind': 'nonnumeric_label_or_type_differs',
                        'path': _pointer(path), 'saved': labels.get(path), 'regenerated': new_labels.get(path),
                        'reason': 'No numerical value occupies this field in either file.'})
            for path in sorted(set(containers) | set(new_containers), key=_pointer):
                if not _excluded(path) and containers.get(path) != new_containers.get(path):
                    before, after = containers.get(path), new_containers.get(path)
                    numeric_positions = [_pointer(position) for position in set(left) | set(right)
                        if position[:len(path)] == path and not _excluded(position)]
                    # Table header labels are already reflected in the exact
                    # numeric field paths. Changing only a nonnumeric column's
                    # label does not add a scientific equality condition.
                    same_table_dimensions = (before is not None and after is not None
                        and before[0] == after[0] == 'table' and before[:2] == after[:2])
                    record = {'kind': 'structure_or_shape_differs', 'path': _pointer(path),
                        'saved': before, 'regenerated': after, 'numeric_positions': sorted(numeric_positions)}
                    if numeric_positions and not same_table_dimensions:
                        result['diagnostics'].append(record)
                    else:
                        result['non_decisive_differences'].append({**record,
                            'reason': 'No affected numerical position or table dimension changed.'})
        result['numerically_reproduced'] = (not result['diagnostics']
            and all(row['reproduced'] for row in result['numeric_comparisons'])
            and all(row['reproduced'] for row in result['per_number']))
    except (OSError, ValueError, TypeError, ImportError, KeyError, InvalidOperation, zipfile.BadZipFile) as error:
        result['diagnostics'].append({'kind': 'numeric_reader_failed', 'detail': str(error)})
    return result
