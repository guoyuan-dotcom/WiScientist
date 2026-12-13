"""Read auditable original/replay pairs from the prior audit when replay files are gone."""

from collections import defaultdict
from decimal import Decimal
import gzip
import hashlib
import json
import mmap
from pathlib import Path
import re


MARKER = '__v293_compact_array_v1__'
PRIMITIVE = re.compile(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?')


def archive_entry(path, selected):
    result = defaultdict(dict)
    if path.stat().st_size <= 16_000_000:
        doc = json.loads(path.read_bytes())
        core = doc.get('audit') or doc
        a3 = core.get('A3') or core
        for section in ('closure_files', 'numerical_files'):
            area = a3.get(section)
            if area is None and section == 'closure_files':
                area = a3.get('data_files')
            if isinstance(area, dict) and all(isinstance(row, dict) and 'path' not in row for row in area.values()):
                area = [{'path': name, **row} for name, row in area.items() if name in selected]
            if isinstance(area, list):
                for row in area:
                    if row.get('path') in selected:
                        result[row['path']][section] = row
        return result

    # Legacy uncompressed reports were written with fixed indentation for
    # top-level A3 rows. Search for complete path lines, then validate each row.
    with path.open('rb') as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
        a3 = data.find(b'\n  "A3": {')
        end_a3 = data.find(b'\n  },', a3) if a3 >= 0 else -1
        if end_a3 < 0:
            return result
        for section in ('closure_files', 'numerical_files'):
            header = b'\n    ' + json.dumps(section).encode() + b': ['
            start = data.find(header, a3, end_a3)
            if start < 0:
                continue
            end = data.find(b'\n    ]', start, end_a3)
            if end < 0:
                continue
            for relative in sorted(selected):
                key = b'\n        "path": ' + json.dumps(relative).encode()
                pos = data.find(key, start, end)
                if pos < 0 or data[pos + len(key):pos + len(key) + 1] not in (b'\n', b','):
                    continue
                lo = data.rfind(b'\n      {', start, pos)
                hi = data.find(b'\n      }', pos, end)
                if lo < 0 or hi < 0 or hi - lo > 150_000_000:
                    continue
                row = json.loads(data[lo + len(b'\n      '):hi + len(b'\n      }')])
                if row['path'] != relative:
                    raise ValueError('Legacy source pointer matched a different audit row')
                result[relative][section] = row
    return result


def archive_rows(value, audit_path, checked):
    if isinstance(value, list):
        return value, True, []
    marker = value.get(MARKER) if isinstance(value, dict) else None
    if not marker:
        return [], False, []
    comments = []
    if ref := marker.get('sidecar'):
        tail = Path(ref['relative_path'])
        if not tail.is_absolute() and '..' not in tail.parts and len(tail.parts) == 2:
            p = audit_path.parent / tail
            try:
                proof = checked(p)
                if proof['sha256'] != ref['sha256'] or proof['bytes'] != ref['bytes']:
                    raise ValueError('Compact data SHA-256 mismatch')
                if ref['uncompressed_compact_bytes'] <= 32_000_000:
                    with gzip.open(p, 'rb') as stream:
                        payload = stream.read(ref['uncompressed_compact_bytes'] + 1)
                    if (len(payload) != ref['uncompressed_compact_bytes']
                            or hashlib.sha256(payload).hexdigest() != ref['uncompressed_compact_sha256']):
                        raise ValueError('Decompressed data SHA-256 mismatch')
                    rows = json.loads(payload)
                    if isinstance(rows, list) and len(rows) == marker['count']:
                        return rows, True, [proof]
                comments.append({'reason': 'The compressed pair archive exceeds the read-only decoding range of this reading, or contains nested records.', 'evidence': proof})
            except (OSError, ValueError) as problem:
                comments.append({'reason': 'The compressed pair archive cannot be verified.', 'error': str(problem)})
    if marker.get('codec') == 'sealed_sqlite_rows_v1':
        # Moved audit deliveries can contain the marker without its row store.
        # Use the published scalar samples and keep the inventory gap explicit.
        comments.append({'reason': 'The side store of the complete pairs cannot be verified; only the verifiable samples inside the main audit file are used.',
                         'record': marker.get('rowstore', {}).get('seal_ref', {}).get('relative_path')})
    return [item['row'] for item in marker.get('first_different_rows', ()) if 'row' in item], False, comments


def audit_pairs(path, selected, ref):
    binding = ref(path)
    rows = archive_entry(path, selected)
    result = {}
    for relative, items in rows.items():
        closure = items.get('closure_files', {})
        numeric = items.get('numerical_files', {})
        before = closure.get('saved_sha256') or (numeric.get('saved') or {}).get('sha256')
        after = closure.get('regenerated_sha256') or (numeric.get('regenerated') or {}).get('sha256')
        if not before or not after:
            continue
        kept = {'reference': binding, 'original_sha256': before, 'replay_sha256': after,
                'exact': closure.get('raw_byte_equal') is True and closure.get('regenerated') is True and before == after,
                'numbers': {}, 'notes': []}
        result[relative] = kept
        if kept['exact']:
            continue
        scalars, all_pairs, notes = archive_rows(numeric.get('numeric_comparisons'), path, ref)
        # The archived JSON scalar rows use the original field pointer. The
        # diagnostic's JSONPath rows are only an additional bounded fallback.
        for record in scalars:
            pointer = record.get('path')
            a, b = map(str, (record.get('saved'), record.get('regenerated')))
            if isinstance(pointer, str) and pointer.startswith('/') and PRIMITIVE.fullmatch(a) and PRIMITIVE.fullmatch(b):
                kept['numbers'][pointer] = (Decimal(a), Decimal(b))
        if not kept['numbers']:
            for record in (closure.get('structured_diagnostic') or {}).get('first_differences', ()):
                p = record.get('path')
                a, b = map(str, (record.get('saved'), record.get('regenerated')))
                if (isinstance(p, str) and p == record.get('regenerated_path', p) and p.startswith('$.')
                        and PRIMITIVE.fullmatch(a) and PRIMITIVE.fullmatch(b)):
                    key = '/' + re.sub(r'\[([0-9]+)\]', r'.\1', p[2:]).replace('.', '/')
                    kept['numbers'][key] = (Decimal(a), Decimal(b))
        kept['notes'] = notes
        kept['complete'] = all_pairs and bool((numeric.get('v293_reading') or {}).get('inventory_complete'))
    return result
