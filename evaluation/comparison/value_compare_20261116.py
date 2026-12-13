"""Independent closure comparison and manuscript Table 1 result-value reading."""
from collections import Counter
from decimal import Decimal, localcontext
import gzip
import hashlib
from itertools import zip_longest
import json
import mmap
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
from zipfile import BadZipFile

SSD = Path(__file__).resolve().parents[2]
FROZEN = Path(__file__).resolve().parent
OLD_VALUES = FROZEN
sys.dont_write_bytecode = True
for directory in (OLD_VALUES, FROZEN):
    sys.path.insert(0, str(directory))
import audit_v293_numeric as numeric
import audit_v293_readings as readings
import live_compare_values as old_values

MISSING = object()
TOKEN = re.compile(rb'"[^"\\]*(?:\\.[^"\\]*)*"|[{}\[\]]', re.DOTALL)
WHITESPACE = re.compile(rb'\s*')
SCALAR = re.compile(rb'[^\s,}\]]+')
BLOCK_BYTES = 1024 * 1024
EAGER_LIMIT = 2 * BLOCK_BYTES
SUPPORTED = numeric.DATA_EXTENSIONS | {'.jsonl'}
FIGURES = numeric.FIGURE_EXTENSIONS
DATA_EXTENSIONS = readings.SCIENTIFIC_DATA_EXTENSIONS


def _safe_file(root, relative):
    component = PurePosixPath(relative)
    if component.is_absolute() or not component.parts or '..' in component.parts or str(component) != relative:
        raise ValueError(f'Invalid closure-relative path: {relative}')
    absolute = root
    for part in component.parts:
        absolute /= part
        if absolute.is_symlink():
            raise ValueError(f'Symbolic link in closure path: {absolute}')
    try:
        info = absolute.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or getattr(info, 'st_flags', 0) & 0x40000000:
        raise ValueError(f'Closure path is non-regular or dataless: {absolute}')
    return absolute


def _reference(path):
    def signature():
        d = path.stat()
        return d.st_dev, d.st_ino, d.st_size, d.st_mtime_ns
    before = signature()
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(BLOCK_BYTES), b''):
            digest.update(block)
    if signature() != before:
        raise ValueError(f'File changed during SHA-256 calculation: {path}')
    return {'path': str(path), 'bytes': before[2], 'sha256': digest.hexdigest()}


def _json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'Duplicate JSON object key {key!r}')
        result[key] = value
    return result


def _load_json(raw):
    return json.loads(raw, parse_float=readings._Number, parse_int=readings._Number,
                      parse_constant=readings._Number, object_pairs_hook=_json_object)


def _scalar(record, left, right, path):
    before = old_values.MISSING if left is MISSING else old_values.typed(left)
    after = old_values.MISSING if right is MISSING else old_values.typed(right)
    record.scalar(path, before, after)


def _walk_json(left, right, path, record):
    if isinstance(left, dict) and isinstance(right, dict):
        for key in sorted(left.keys() | right.keys()):
            _walk_json(left.get(key, MISSING), right.get(key, MISSING), path + (key,), record)
        return
    if isinstance(left, list) and isinstance(right, list):
        record.shape(path, ('array', len(left)), ('array', len(right)))
        for index, (old, new) in enumerate(zip_longest(left, right, fillvalue=MISSING)):
            _walk_json(old, new, path + (index,), record)
        return
    if isinstance(left, (dict, list)) or isinstance(right, (dict, list)):
        def container(value):
            if isinstance(value, dict):
                return ('object',)
            if isinstance(value, list):
                return ('array', len(value))
            return None
        record.shape(path, container(left), container(right))
        # A scalar may be replaced by a container. Retain both the scalar and all new children.
        if any(value is not MISSING and not isinstance(value, (dict, list)) for value in (left, right)):
            _scalar(record, MISSING if container(left) else left, MISSING if container(right) else right, path)
        a = left if isinstance(left, dict) else dict(enumerate(left)) if isinstance(left, list) else {}
        b = right if isinstance(right, dict) else dict(enumerate(right)) if isinstance(right, list) else {}
        for key in sorted(a.keys() | b.keys(), key=lambda key: (type(key).__name__, key)):
            _walk_json(a.get(key, MISSING), b.get(key, MISSING), path + (key,), record)
        return
    _scalar(record, left, right, path)


def _space(buffer, offset):
    return WHITESPACE.match(buffer, offset).end()


def _value_end(buffer, start):
    char = buffer[start:start + 1]
    if char not in {b'[', b'{', b'"'}:
        token = SCALAR.match(buffer, start)
        if token is None:
            raise ValueError(f'Missing JSON value at offset {start}')
        return token.end()
    if char == b'"':
        token = TOKEN.match(buffer, start)
        if token is None:
            raise ValueError(f'Invalid JSON string at offset {start}')
        return token.end()
    depth = 0
    for token in TOKEN.finditer(buffer, start):
        symbol = token.group(0)[:1]
        if symbol in {b'[', b'{'}:
            depth += 1
        elif symbol in {b']', b'}'}:
            depth -= 1
            if not depth:
                return token.end()
    raise ValueError(f'Unterminated JSON container at offset {start}')


def _children(buffer, span, kind):
    if span is None:
        return
    start, end = span
    pos = _space(buffer, start + 1)
    closer = b'}' if kind == b'{' else b']'
    if buffer[pos:pos + 1] == closer:
        return
    array_index = 0
    while pos < end - 1:
        if kind == b'{':
            if buffer[pos:pos + 1] != b'"':
                raise ValueError(f'Missing JSON key at offset {pos}')
            key_end = _value_end(buffer, pos)
            key = json.loads(buffer[pos:key_end])
            pos = _space(buffer, key_end)
            if buffer[pos:pos + 1] != b':':
                raise ValueError(f'Missing JSON colon at offset {pos}')
            pos = _space(buffer, pos + 1)
        else:
            key = array_index
            array_index += 1
        stop = _value_end(buffer, pos)
        if stop >= end:
            raise ValueError(f'JSON member out of bounds at offset {pos}')
        yield key, (pos, stop)
        pos = _space(buffer, stop)
        if buffer[pos:pos + 1] == closer:
            if pos != end - 1:
                raise ValueError(f'JSON container closes at unexpected offset {pos}')
            return
        if buffer[pos:pos + 1] != b',':
            raise ValueError(f'Missing JSON separator at offset {pos}')
        pos = _space(buffer, pos + 1)
    raise ValueError(f'JSON trailing comma or unmatched delimiter at offset {pos}')


def _root_span(buffer):
    start = 3 if buffer[:3] == b'\xef\xbb\xbf' else 0
    start = _space(buffer, start)
    stop = _value_end(buffer, start)
    if _space(buffer, stop) != len(buffer):
        raise ValueError(f'Unexpected JSON trailing material at offset {stop}')
    return start, stop


def _size(span):
    return span[1] - span[0] if span is not None else 0


def _read_span(buffer, span):
    return MISSING if span is None else _load_json(buffer[slice(*span)])


def _kind(buffer, span):
    if span is None:
        return None
    char = buffer[span[0]:span[0] + 1]
    return char if char in {b'{', b'['} else None


def _key_index(buffer, span):
    rows = {}
    for key, value in _children(buffer, span, b'{'):
        if key in rows:
            raise ValueError(f'Duplicate JSON object key {key!r}')
        rows[key] = value
    return rows


def _walk_spans(left, right, a, b, path, record):
    if max(_size(a), _size(b)) <= EAGER_LIMIT:
        if a is not None and b is not None and left[slice(*a)] == right[slice(*b)]:
            if not record.numeric_seen and not readings.metadata(path):
                record.observe(_read_span(left, a), path)
            return
        _walk_json(_read_span(left, a), _read_span(right, b), path, record)
        return
    ka, kb = _kind(left, a), _kind(right, b)
    if ka == kb == b'[' or (ka == b'[' and b is None) or (kb == b'[' and a is None):
        old_n = new_n = 0
        for index, (old, new) in enumerate(zip_longest(_children(left, a, b'['),
                                                     _children(right, b, b'['))):
            old_n += old is not None
            new_n += new is not None
            _walk_spans(left, right, old[1] if old else None, new[1] if new else None,
                        path + (index,), record)
        record.shape(path, ('array', old_n) if a is not None else None,
                     ('array', new_n) if b is not None else None)
        return
    if ka == kb == b'{' or (ka == b'{' and b is None) or (kb == b'{' and a is None):
        old = _key_index(left, a)
        new = _key_index(right, b)
        record.shape(path, ('object',) if a is not None else None, ('object',) if b is not None else None)
        for key in sorted(old.keys() | new.keys()):
            _walk_spans(left, right, old.get(key), new.get(key), path + (key,), record)
        return
    if ka is None and kb is None:
        _walk_json(_read_span(left, a), _read_span(right, b), path, record)
        return
    # Different containers can have no common child paths (integer array indices vs object keys).
    _walk_spans(left, right, a, None, path, record)
    _walk_spans(left, right, None, b, path, record)


def _json_files(saved, replay, record):
    with saved.open('rb') as before, replay.open('rb') as after:
        with mmap.mmap(before.fileno(), 0, access=mmap.ACCESS_READ) as left, mmap.mmap(after.fileno(), 0, access=mmap.ACCESS_READ) as right:
            _walk_spans(left, right, _root_span(left), _root_span(right), (), record)


def _json_lines(saved, replay, record):
    with saved.open('rb') as before, replay.open('rb') as after:
        for index, (left, right) in enumerate(zip_longest((x for x in before if x.strip()),
                                                        (x for x in after if x.strip()))):
            if left == right:
                if not record.numeric_seen:
                    record.observe(_load_json(left), (index,))
                continue
            if left is None or right is None:
                record.shape((index,), ('jsonl_row',) if left is not None else None,
                             ('jsonl_row',) if right is not None else None)
            _walk_json(_load_json(left) if left is not None else MISSING,
                       _load_json(right) if right is not None else MISSING, (index,), record)


def _metadata(path, *values):
    terms = readings.metadata(path)
    if terms:
        return terms
    # The numeric-only manuscript lane ignores file hashes even if a particular
    # hexadecimal digest's characters happen to all be decimal digits.
    if path and isinstance(path[-1], str) and ('hash' in path[-1].lower() or 'sha256' in path[-1].lower()):
        present = [v for v in values if v['type'] != 'missing']
        if present and all(v['type'] == 'string' and re.fullmatch(r'[0-9a-fA-F]{64}', v['value']) for v in present):
            return ['file_hash']
    return []


class Measurements(old_values.Differences):
    def __init__(self, relative, emit):
        super().__init__(relative, emit)
        self.numeric_seen = False
        self.absolute_maximum = None
        self.numeric_counts = Counter()

    def observe(self, value, path):
        if self.numeric_seen or readings.metadata(path):
            return
        if isinstance(value, dict):
            for key, child in value.items():
                self.observe(child, path + (key,))
                if self.numeric_seen:
                    return
        elif isinstance(value, list):
            for index, child in enumerate(value):
                self.observe(child, path + (index,))
                if self.numeric_seen:
                    return
        else:
            typed = old_values.typed(value)
            self.numeric_seen |= (not _metadata(path, typed) and old_values.numeric_value(typed) is not None)

    def scalar(self, path, before, after):
        super().scalar(path, before, after)
        if _metadata(path, before, after):
            return
        left, right = old_values.numeric_value(before), old_values.numeric_value(after)
        if left is None and right is None:
            return
        self.numeric_seen |= left is not None and right is not None
        if left is None or right is None:
            self.numeric_counts['numeric_missing_or_type_gaps'] += 1
            return
        if left.is_finite() and right.is_finite():
            if left == right:
                return
            with localcontext() as context:
                context.prec = max(60, max(left.adjusted(), right.adjusted()) -
                                   min(left.as_tuple().exponent, right.as_tuple().exponent) + 8)
                absolute = abs(left - right)
            detail = {'file': self.relative, 'field': numeric._pointer(path),
                      'saved': str(left), 'regenerated': str(right), 'absolute_error': str(absolute)}
            if self.absolute_maximum is None or absolute > self.absolute_maximum[0]:
                self.absolute_maximum = (absolute, detail)
        elif numeric._same_nonfinite(left, right):
            return
        self.numeric_counts['differing_numeric_values'] += 1
        if not readings._numeric_equal(left, right):
            self.numeric_counts['numeric_over_tolerance'] += 1


def _hash_disagreements(relative, formal, saved, replay, equal):
    if formal is None:
        return []
    disagreements = []
    for name, independent in [('saved_sha256', saved), ('regenerated_sha256', replay)]:
        if formal.get(name) is not None and formal[name] != (independent or {}).get('sha256'):
            disagreements.append({'path': relative, 'field': name, 'audit': formal[name],
                                  'independent': (independent or {}).get('sha256')})
    if formal.get('raw_byte_equal') is not None and formal['raw_byte_equal'] != equal:
        disagreements.append({'path': relative, 'field': 'raw_byte_equal',
                              'audit': formal['raw_byte_equal'], 'independent': equal})
    return disagreements


def _number_witness(path, suffix, record):
    if suffix == '.json':
        with path.open('rb') as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as buffer:
            def scan(span, parts):
                if readings.metadata(parts) or record.numeric_seen:
                    return
                if _size(span) <= EAGER_LIMIT:
                    record.observe(_read_span(buffer, span), parts)
                    return
                kind = _kind(buffer, span)
                if not kind:
                    record.observe(_read_span(buffer, span), parts)
                    return
                for key, child in _children(buffer, span, kind):
                    scan(child, parts + (key,))
                    if record.numeric_seen:
                        return
            scan(_root_span(buffer), ())
    elif suffix == '.jsonl':
        with path.open('rb') as stream:
            for index, line in enumerate(line for line in stream if line.strip()):
                record.observe(_load_json(line), (index,))
                if record.numeric_seen:
                    return
    elif suffix in {'.csv', '.tsv'}:
        values, _, _ = numeric._structured(path.read_bytes(), suffix)
        record.numeric_seen |= any(not readings.metadata(key) for key in values)
    else:
        import numpy as np
        if suffix == '.npy':
            with path.open('rb') as stream:
                head = np.lib.format.read_magic(stream)
                shape, _, dtype = np.lib.format._read_array_header(stream, head)
            record.numeric_seen |= 0 not in shape and dtype.kind in 'iufc'
        elif suffix == '.npz':
            with np.load(path, allow_pickle=False) as arrays:
                record.numeric_seen |= any(array.size and array.dtype.kind in 'iufc' for array in (arrays[key] for key in arrays.files))


def compare(source, scratch, paths, output, *, restored_inputs=(), formal_rows=(), nr_reason=None):
    """Compare declared S and retain every difference row, including excluded fields.

    Required generated paths, restored-input bindings, and formal provenance are
    provided by the replay/audit driver. This measurement never dispatches study
    commands or supplies a replacement verdict for formal plan readings.
    """
    source, scratch, output = (Path(path).absolute() for path in (source, scratch, output))
    if any(not path.resolve().is_relative_to(SSD) for path in (source, scratch, output)):
        raise ValueError('Comparison inputs and output must be under the records root')
    paths = list(paths)
    if len(paths) != len(set(paths)):
        raise ValueError('Duplicate closure paths')
    formal_rows = list(formal_rows)
    formal = {row['path']: row for row in formal_rows}
    if len(formal) != len(formal_rows):
        raise ValueError('Duplicate formal comparison rows')
    restored = {}
    for item in restored_inputs:
        name = item.get('path', item.get('relative_path')) if isinstance(item, dict) else item
        if not isinstance(name, str) or name in restored:
            raise ValueError('Missing or duplicate restored path in audit records')
        restored[name] = dict(item) if isinstance(item, dict) else {'path': name}
    output.mkdir(parents=True, exist_ok=False)
    totals, numeric_counts = Counter(), Counter()
    missing, gaps, disagreements, verified_restored, retained_inputs = [], [], [], [], []
    numeric_seen = False
    relative_maximum = absolute_maximum = None
    difference = output / 'ALL_DIFFERENCES.jsonl.gz'
    files = output / 'FILE_COMPARISONS.jsonl'
    with difference.open('xb') as raw, gzip.GzipFile(fileobj=raw, mode='wb', mtime=0) as stream, files.open('x', encoding='utf-8') as file_rows:
        def emit(row):
            stream.write((json.dumps(row, ensure_ascii=True, separators=(',', ':'), allow_nan=False) + '\n').encode())
            totals['emitted_difference_rows'] += 1
        for relative in sorted(paths):
            original, replay = _safe_file(source, relative), _safe_file(scratch, relative)
            left, right = _reference(original) if original else None, _reference(replay) if replay else None
            byte_equal = None if left is None or right is None else left['sha256'] == right['sha256'] and left['bytes'] == right['bytes']
            row = {'path': relative, 'saved': left, 'regenerated': right, 'bytes_equal': byte_equal}
            suffix = Path(relative).suffix.lower()
            totals['bytes_equal'] += byte_equal is True
            totals['figures_total'] += suffix in FIGURES
            audit = formal.get(relative)
            disagreements.extend(_hash_disagreements(relative, audit, left, right, byte_equal))
            if formal_rows and audit is None:
                disagreements.append({'path': relative, 'field': 'formal_closure_row_missing'})
            if relative in restored:
                binding = restored[relative]
                designated = binding.get('designated_fixed') is True
                row.update(restored=True, designated_fixed=designated)
                expected_hash = binding.get('restored_sha256') or binding.get('sha256')
                row['restored_expected_sha256'] = expected_hash
                if designated and byte_equal and (not expected_hash or expected_hash == left['sha256']):
                    verified_restored.append(relative)
                else:
                    missing.append(relative)
                    emit({'kind': 'required_file_not_regenerated', 'file': relative, 'reason': 'restored_without_designated_fixed_or_hash_equality'})
            elif original is None or replay is None:
                missing.append(relative)
                emit({'kind': 'file_missing', 'file': relative, 'saved_exists': original is not None,
                      'regenerated_exists': replay is not None})
            elif audit and audit.get('mode') == 'preserved_input_bitwise':
                row['preserved_registered_input'] = True
                retained_inputs.append(relative)
                if not byte_equal:
                    gaps.append({'path': relative, 'reason': 'Retained registered input changed'})
                    emit({'kind': 'retained_input_changed', 'file': relative, 'saved': left, 'regenerated': right})
            elif audit and audit.get('regenerated') is False:
                missing.append(relative)
                emit({'kind': 'required_file_not_regenerated', 'file': relative, 'reason': 'Frozen audit does not recognize a generated producer for this file'})
            elif suffix in FIGURES:
                pixel_equal = None
                if audit and audit.get('mode') in {'pdf_fixed_dpi_pixel_exact', 'png_decoded_pixel_exact'}:
                    pixel_equal = audit.get('reproduced')
                row['pixels_equal'] = pixel_equal
                totals['pixels_equal_known'] += pixel_equal is True
                totals['pixels_compared_known'] += pixel_equal is not None
                if not byte_equal:
                    emit({'kind': 'figure_byte_difference', 'file': relative, 'saved': left, 'regenerated': right,
                          'formal_pixels_equal': pixel_equal})
            elif suffix in SUPPORTED:
                record = Measurements(relative, emit)
                try:
                    if byte_equal:
                        if not numeric_seen:
                            _number_witness(original, suffix, record)
                    elif suffix == '.json':
                        if max(left['bytes'], right['bytes']) <= EAGER_LIMIT:
                            _walk_json(_load_json(original.read_bytes()), _load_json(replay.read_bytes()), (), record)
                        else:
                            _json_files(original, replay, record)
                    elif suffix == '.jsonl':
                        _json_lines(original, replay, record)
                    else:
                        old_values.compare_values(original, replay, suffix, (left, right), record,
                                                  output / 'unused_non_json_sqlite')
                except (OSError, ValueError, TypeError, ArithmeticError, RuntimeError, BadZipFile, EOFError) as error:
                    issue = {'path': relative, 'reason': f'{type(error).__name__}: {error}'}
                    gaps.append(issue)
                    row['parse_gap'] = issue['reason']
                    emit({'kind': 'parse_gap', 'file': relative, 'error': issue['reason']})
                row['counts'] = dict(record.counts)
                row['numeric_counts'] = dict(record.numeric_counts)
                numeric_seen |= record.numeric_seen
                totals.update(record.counts)
                numeric_counts.update(record.numeric_counts)
                if record.maximum and (relative_maximum is None or record.maximum[0] > relative_maximum[0]):
                    relative_maximum = record.maximum
                if record.absolute_maximum and (absolute_maximum is None or record.absolute_maximum[0] > absolute_maximum[0]):
                    absolute_maximum = record.absolute_maximum
                old_structured = (audit or {}).get('structured_diagnostic') or {}
                old_count = old_structured.get('difference_count')
                if not row.get('parse_gap') and isinstance(old_count, int) and old_count != record.counts['scalar_differences']:
                    disagreements.append({'path': relative, 'field': 'difference_count', 'audit': old_count,
                                          'audit_basis': old_structured.get('scope') or old_structured.get('note'),
                                          'independent': record.counts['scalar_differences'],
                                          'independent_basis': 'key-aligned typed scalar values'})
            elif not byte_equal:
                emit({'kind': 'other_file_byte_difference', 'file': relative, 'saved': left, 'regenerated': right})
                if suffix in DATA_EXTENSIONS:
                    gaps.append({'path': relative, 'reason': 'No existing reader for nonidentical structured result format'})
            if original and _reference(original) != left or replay and _reference(replay) != right:
                raise ValueError(f'Closure file changed during comparison: {relative}')
            file_rows.write(json.dumps(row, ensure_ascii=True, separators=(',', ':'), allow_nan=False) + '\n')
    if nr_reason in {'no entry point', 'command failed', 'budget exhausted', 'environment'}:
        category, reason = 'not_reexecutable', nr_reason
    elif nr_reason:
        category, reason = 'undecided', nr_reason
    elif missing:
        category, reason = 'required_result_file_not_regenerated', 'A required closure file lacks a fresh result or a verified designated-fixed binding.'
    elif numeric_counts['numeric_over_tolerance'] or numeric_counts['numeric_missing_or_type_gaps']:
        category, reason = 'differs', 'A nonmetadata numerical value differs beyond the frozen tolerance or lacks a numeric counterpart.'
    elif gaps or not numeric_seen:
        category, reason = 'undecided', 'At least one structured result could not be compared.' if gaps else 'No comparable scientific closure result number was observed.'
    elif numeric_counts['differing_numeric_values']:
        category, reason = 'within_tolerance', 'All paired nonmetadata numerical values agree under the frozen tolerance.'
    else:
        category, reason = 'identical', 'All paired nonmetadata numerical values match exactly.'
    result = {
        'closure_files': len(paths), 'bytes_equal': totals['bytes_equal'], 'figures_total': totals['figures_total'],
        'pixels_equal_known': totals['pixels_equal_known'], 'pixels_compared_known': totals['pixels_compared_known'],
        'difference_count': None if gaps or missing else totals['scalar_differences'],
        'nonexcluded_difference_count': None if gaps or missing else totals['nonexcluded_scalar_differences'],
        'over_tolerance': None if gaps or missing else totals['over_tolerance'],
        'observed_counts': dict(totals), 'manuscript_numeric_counts': dict(numeric_counts),
        'max_relative_error': relative_maximum[1] if relative_maximum else None,
        'max_absolute_error': absolute_maximum[1] if absolute_maximum else None,
        'missing_or_not_regenerated': missing, 'restored_designated_fixed_verified': verified_restored,
        'registered_inputs_retained': retained_inputs,
        'comparison_gaps': gaps, 'audit_independent_disagreements': disagreements,
        'numeric_evidence_observed': numeric_seen,
        'manuscript': {'category': category, 'reason': reason, 'within_tolerance': None if category == 'undecided' else category in {'identical', 'within_tolerance'}, 'exact_values_equal': None if category == 'undecided' else category == 'identical'},
        'differences': _reference(difference), 'file_comparisons': _reference(files),
        'comparison_basis': {'formal_field_exclusion': readings.POLICY, 'manuscript_scope': 'Nonmetadata numeric result values in declared S; images and nonnumeric labels are recorded separately.',
                             'relative_tolerance': '1e-6', 'zero_reference_absolute_tolerance': '1e-9',
                             'reference_reports': [str(SSD / 'm1-regen-retry-20261108/REPORT_DATA.json'), str(SSD / 'm1-undecided-20261109/REPORT_DATA.json')]},
    }
    receipt = output / 'VALUE_COMPARISON.json'
    with receipt.open('x', encoding='utf-8') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write('\n')
    return result
