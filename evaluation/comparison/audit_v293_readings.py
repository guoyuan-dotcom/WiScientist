"""Fresh r5 reading additions; legacy diagnostic fields remain unchanged.

No audit import, science execution, writer invocation or full-result copy.
Scalar indices refer to original comparison records; only omitted scalar detail
and lexical/type information lost by the old parser are added. Unknown is None.
"""
from __future__ import annotations

from contextlib import nullcontext
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re

import audit_v293_numeric as numeric
import audit_v293_fresh_rows as _fresh_rows

# Explicit caller-owned work directory; ordinary callers retain list results.
row_spool_scope = _fresh_rows.spool_scope

POLICY = 'v293_original_environment_metadata_excluded_printed_primary_seconds_20261023'
PRINTED_INPUT_POLICY = 'Reading of 2.9.3(b), 23 October 2026'
METADATA = tuple('time elapsed wall duration runtime timestamp started finished utc date retry attempt pid host platform version path cwd'.split())
METADATA_EXACT_SEGMENTS = frozenset({'seconds', 'secs', 'sec'})
READINGS = ('printed', 'exact', 'numerical')
# The existing scientific inventory's data types, not only parsed numeric types.
SCIENTIFIC_DATA_EXTENSIONS = frozenset({'.json', '.jsonl', '.csv', '.tsv', '.npz', '.npy',
    '.pkl', '.pickle', '.h5', '.hdf5', '.mat', '.parquet'})
MISSING = object()


def metadata(parts):
    terms = set()
    for part in parts:
        if isinstance(part, str):
            terms.update(term for term in METADATA if term in part.casefold())
            # Operator amendment, 23 October 2026: these literal names match
            # an entire path segment/field/column, never a substring.
            if part in METADATA_EXACT_SEGMENTS:
                terms.add(part)
    return sorted(terms)


def _all(values):
    values = list(values)
    return False if False in values else None if None in values else True


def _paper_printed(rows, *, coverage_known=True):
    """Missing metadata paths do not veto fully matched printed bindings.

    An unmatched row whose metadata classification is unknown is unresolved,
    not silently scored or excluded. Count completeness remains separate.
    """
    scored = [row for row in rows if row.get('metadata') is not True]
    if any(row.get('metadata') is False and row.get('reproduced') is False for row in scored):
        return False
    if not coverage_known or any(row.get('reproduced') is not True for row in scored):
        return None
    return True


def _printed_writer_input(payload):
    paper = payload.get('paper_numbers')
    if paper:
        return _paper_printed(paper)
    if not _complete_evidence(payload.get('manuscript_scope')):
        return None
    return payload.get('numerical')


def _bound_evidence(value):
    """Evidence must point to a source artifact; this never verifies that artifact."""
    if not isinstance(value, dict):
        return False
    ref = value.get('source_ref')
    return (isinstance(ref, dict) and isinstance(ref.get('path'), str)
            and isinstance(ref.get('bytes'), int) and not isinstance(ref['bytes'], bool) and ref['bytes'] >= 0
            and isinstance(ref.get('sha256'), str) and re.fullmatch('[0-9a-f]{64}', ref['sha256']) is not None
            and isinstance(value.get('source_pointer'), str))


def _complete_evidence(value, key='complete'):
    return _bound_evidence(value) and value.get(key) is True


def _count(value, scope, reason=None):
    return {'value': value, 'known': value is not None, 'complete_for_scope': value is not None,
            'scope': scope, 'unknown_reason': reason if value is None else None}


class _Number(Decimal):
    def __new__(cls, token):
        value = super().__new__(cls, token)
        value.lexeme = token
        return value


def _typed(value):
    if value is MISSING:
        return {'type': 'missing', 'value': None}
    if isinstance(value, Decimal):
        return {'type': 'number', 'value': str(value)}
    if isinstance(value, bytes):
        return {'type': 'bytes', 'value': value.hex()}
    return {'type': 'null' if value is None else 'bool' if isinstance(value, bool)
            else 'string' if isinstance(value, str) else type(value).__name__, 'value': value}


def _numeric_equal(a, b):
    if a is None or b is None:
        return False
    if not a.is_finite() or not b.is_finite():
        return numeric._same_nonfinite(a, b)
    tolerance = Decimal('1e-9') if a == 0 else numeric._shift(a.copy_abs(), -6)
    return numeric._within(a, b, tolerance)


def _statement(binding):
    """Only literal current-execution statements or explicit bound evidence.

    Potential duration/retry/machine contexts that cannot be resolved remain
    unknown. Physical delays and algorithmic iteration counts are not exclusions.
    """
    context = binding.get('context') or binding.get('sentence') or ''
    proof = binding.get('runtime_metadata_statement')
    if isinstance(proof, dict):
        if (proof.get('kind') in {'elapsed_time', 'retry_count', 'machine'}
                and proof.get('this_run') is True and isinstance(context, str)
                and proof.get('sentence') == context and proof.get('source_pointer')):
            return True, {'kind': 'runtime_statement', **proof}
        return None, {'kind': 'runtime_statement_evidence_invalid'}
    if not isinstance(context, str):
        return None, {'kind': 'paper_context_not_text'}
    own = re.search(r'\b(?:this|our|the present)\s+(?:run|execution|experiment)\b|\u672c\u6b21(?:\u8fd0\u884c|\u6267\u884c|\u5b9e\u9a8c)', context, re.I)
    elapsed = re.search(r'\b(?:elapsed|wall[ -]?clock|runtime|run time|execution time)\b|\u8017\u65f6|\u8fd0\u884c\u65f6\u95f4', context, re.I)
    retries = re.search(r'\b(?:retried|retries|retry attempts?)\b|\u91cd\u8bd5', context, re.I)
    machine = re.search(r'\b(?:machine|hostname|processor|CPU|GPU|RAM|hardware)\b|\u673a\u5668|\u4e3b\u673a', context, re.I)
    took = re.search(r'\b(?:took|lasted|completed in)\b.*\b(?:milliseconds?|seconds?|minutes?|hours?)\b', context, re.I)
    if own and (elapsed or retries or machine or took):
        return True, {'kind': 'current_execution_statement', 'sentence': context}
    if elapsed or retries or (machine and re.search(r'\b(?:executed|ran|run on|performed on)\b', context, re.I)):
        return None, {'kind': 'runtime_statement_scope_unresolved', 'sentence': context}
    return False, None


class _Observer:
    number_token = staticmethod(_Number)

    def __init__(self, saved, bindings, manuscript_scope=None):
        self.saved, self.bindings = saved, bindings
        self.manuscript_scope = manuscript_scope
        self.literal = {'saved': {}, 'regenerated': {}}
        self.maps = None

    def observe_scalar(self, side, path, value):
        # Retain only information absent from existing Decimal/label maps.
        number = numeric._decimal(value) if isinstance(value, str) else None
        if number is not None:
            # Canonical numeric strings need a type marker, not another value.
            self.literal[side][path] = ('string', None if value == str(number) else value)
        elif isinstance(value, _Number) and value.lexeme != str(value):
            self.literal[side][path] = ('number', value.lexeme)

    def parsed(self, left, right, labels, new_labels, containers, new_containers, structured):
        self.maps = left, right, labels, new_labels, containers, new_containers, structured

    def typed(self, side, path):
        left, right, labels, new_labels, _, _, _ = self.maps
        numbers, text = (left, labels) if side == 'saved' else (right, new_labels)
        if path in self.literal[side]:
            name, literal = self.literal[side][path]
            return {'type': name, 'value': str(numbers[path]) if literal is None else literal}
        if path in numbers:
            return _typed(numbers[path])
        if path in text:
            name, value = text[path]
            if not isinstance(value, (str, int, float, bool, type(None), dict)):
                value = str(value)
            return {'type': {'NoneType': 'null', 'str': 'string'}.get(name, name), 'value': value}
        return _typed(MISSING)

    def paper(self, result):
        left, right, _, _, _, _, _ = self.maps
        rows = []
        for index, binding in enumerate(self.bindings):
            old_rows = result.get('per_number') or []
            old = old_rows[index] if index < len(old_rows) else {'gap': 'printed_record_unavailable'}
            row = {'binding_index': index, 'source_pointer': '/per_number/' + str(index),
                   'metadata': None, 'reproduced': None, 'fields': []}
            rows.append(row)
            if not isinstance(binding, dict):
                row['gap'] = 'manuscript_binding_not_object'
                continue
            statement, statement_evidence = _statement(binding)
            match = binding.get('match') or {}
            field = binding.get('field_path', match.get('field_path', match.get('json_pointer')))
            explicit = tuple(field) if isinstance(field, (tuple, list)) else None
            if isinstance(field, str):
                explicit = next((p for p in left if numeric._pointer(p) == field), None)
            field_paths = {f['path'] for f in old.get('fields', [])}
            candidates = [p for p in left if numeric._pointer(p) in field_paths]
            if explicit is not None:
                candidates = [explicit]
            row['field_paths'] = [numeric._pointer(p) for p in candidates]
            meta = [bool(metadata(p)) for p in candidates]
            if statement is True or (meta and all(meta)):
                row.update(metadata=True, excluded=True, metadata_evidence=statement_evidence,
                           field_paths=[numeric._pointer(p) for p in candidates])
                continue
            if statement is None or not candidates or any(meta):
                row['gap'] = ('runtime_statement_scope_unresolved' if statement is None else
                              'mixed_metadata_binding' if any(meta) else 'original_field_binding_unresolved')
                row['metadata_evidence'] = statement_evidence
                # Preserve independently recorded precision comparison even
                # when the field path needed for metadata counting is absent.
                row['fields'] = old.get('fields', [])
                if type(old.get('reproduced')) is bool and not old.get('gap'):
                    row['reproduced'] = old['reproduced']
                continue
            row['metadata'] = False
            # Keep original exact tolerance/scale arithmetic; metadata never reaches it.
            row['fields'] = old.get('fields', [])
            if old.get('gap') or not row['fields']:
                row['gap'] = old.get('gap', 'printed_precision_unavailable')
            else:
                row['reproduced'] = _all(f.get('reproduced') for f in row['fields'])
        return rows

    def finish(self, result):
        if self.maps is None:
            return {'policy': POLICY, 'inventory_complete': False, 'values': [], 'additional_values': [],
                    'paper_numbers': [],
                    'printed': True if not self.bindings and _complete_evidence(self.manuscript_scope) else None,
                    'manuscript_scope': self.manuscript_scope, 'exact': None, 'numerical': None,
                    'gaps': ['full_scalar_inventory_unavailable'],
                    'counts': {'nonmetadata_total': None, 'metadata_total': None,
                               'exact_reproduced': None, 'numerical_reproduced': None}}
        estimate = sum(len(part) for part in self.maps[:4])
        with _fresh_rows.row_builder(estimate) as store:
            payload = self._finish_rows(result, store)
            # The map-dependent frame has returned: its left/right/container
            # aliases no longer keep a full current-file inventory alive.
            self.maps = None
            self.literal.clear()
            if store is not None:
                sealed = store.seal()
                payload['values'] = sealed['values_out']
                payload['additional_values'] = sealed['additional_out']
                payload['structure_differences'] = sealed['shape_out']
            return payload

    def _finish_rows(self, result, store):
        left, right, labels, new_labels, containers, new_containers, structured = self.maps
        legacy = store.legacy if store is not None else {}
        for name in ('numeric_comparisons', 'set_aside', 'non_decisive_differences'):
            for index, row in enumerate(result.get(name) or []):
                if row.get('path') is not None:
                    legacy.setdefault(row['path'], '/' + name + '/' + str(index))
        for index, row in enumerate(result.get('per_number') or []):
            for n, field in enumerate(row.get('fields') or []):
                legacy.setdefault(field['path'], '/per_number/' + str(index) + '/fields/' + str(n))
        paper = self.paper(result)
        bound = {}
        for row in paper:
            if row['metadata'] is False:
                for field in row['fields']:
                    bound.setdefault(field['path'], []).append(field.get('reproduced'))
            elif row['metadata'] is None:
                for pointer in row.get('field_paths') or []:
                    bound.setdefault(pointer, []).append(None)
        values, additions = (store.rows['values_out'], store.rows['additional_out']) if store else ([], [])
        scored_count = exact_count = numerical_count = 0
        exact_false = exact_unknown = numerical_false = numerical_unknown = False
        for path in sorted(set(left) | set(right) | set(labels) | set(new_labels), key=numeric._pointer):
            pointer = numeric._pointer(path)
            terms = metadata(path)
            a, b = self.typed('saved', path), self.typed('regenerated', path)
            missing = a['type'] == 'missing' or b['type'] == 'missing'
            same_special = (a['type'] == b['type'] == 'number' and path in left and path in right and
                            not left[path].is_finite() and not right[path].is_finite()
                            and numeric._same_nonfinite(left[path], right[path]))
            exact = not missing and (a == b or same_special)
            numerical = (_all(bound[pointer]) if pointer in bound else
                         _numeric_equal(left.get(path), right.get(path)) if path in left or path in right
                         else True)
            source = legacy.get(pointer)
            if source is None:
                source = '/v293_reading/additional_values/' + str(len(additions))
                additions.append({'path': pointer, 'saved': a, 'regenerated': b})
            row = {'path': pointer, 'source_pointer': source, 'metadata': bool(terms),
                   'metadata_terms': terms, 'exact': None if terms else exact,
                   'numerical': None if terms else numerical}
            # Exceptions identify string-vs-number and preserve exact number lexemes.
            literals = {}
            for side in ('saved', 'regenerated'):
                if path not in self.literal[side]:
                    continue
                name, literal = self.literal[side][path]
                literals[side] = {'type': name, **({'value_source': side} if literal is None else {'value': literal})}
            if literals:
                row['literal_overrides'] = literals
            values.append(row)
            if not row['metadata']:
                scored_count += 1
                exact_count += row['exact'] is True
                numerical_count += row['numerical'] is True
                exact_false |= row['exact'] is False
                exact_unknown |= row['exact'] is None
                numerical_false |= row['numerical'] is False
                numerical_unknown |= row['numerical'] is None
        shape = store.rows['shape_out'] if store else []
        for path in sorted(set(containers) | set(new_containers), key=numeric._pointer):
            if metadata(path) or containers.get(path) == new_containers.get(path):
                continue
            before, after = containers.get(path), new_containers.get(path)
            # Table columns are structural field names; row values already carry
            # full nonmetadata column identities. Runtime-only columns are excluded.
            if before and after and before[0] == after[0] == 'table':
                before = (before[0], before[1], tuple(c for c in before[2] if not metadata((c,))))
                after = (after[0], after[1], tuple(c for c in after[2] if not metadata((c,))))
            if before != after:
                shape.append({'path': numeric._pointer(path), 'saved': before, 'regenerated': after})
        # Same False > unknown > True reduction, without another full list.
        exact_all = False if exact_false else None if exact_unknown else True
        numerical_all = False if numerical_false else None if numerical_unknown else True
        unresolved_paper = any(row['metadata'] is None for row in paper)
        ordinary_paper = [row for row in paper if row['metadata'] is False]
        printed = _paper_printed(paper, coverage_known=bool(paper) or _complete_evidence(self.manuscript_scope))
        complete = structured
        payload = {'policy': POLICY, 'inventory_complete': complete,
                   'values': values, 'additional_values': additions, 'structure_differences': shape,
                   'paper_numbers': paper, 'printed': printed,
                   'manuscript_scope': self.manuscript_scope,
                   'exact': (exact_all and not shape) if complete else None,
                   'numerical': _all([numerical_all] +
                       [row['reproduced'] for row in ordinary_paper] + ([None] if unresolved_paper else []) +
                       [False for d in result.get('diagnostics', []) if d.get('kind') == 'structure_or_shape_differs'
                        and not metadata(tuple(d.get('path', '').split('/')))]) if complete else None,
                   'gaps': [] if complete else ['unstructured_text_has_no_complete_scalar_inventory'],
                   'counts': {'nonmetadata_total': scored_count if complete else None,
                              'metadata_total': len(values) - scored_count if complete else None,
                              'exact_reproduced': exact_count if complete else None,
                              'numerical_reproduced': numerical_count if complete and not numerical_unknown else None},
                   'value_domain': 'Union of original and regenerated structural scalar positions; containers separate; figures separate'}
        # Sealing is deliberately outside this frame. All complete rows and
        # scalar summaries have been emitted; no parsed map is used afterward.
        return payload


def compare_file(saved, regenerated, *, manuscript_bindings=(), figure_evidence=None, manuscript_groups=(),
                 manuscript_scope=None):
    bindings = list(manuscript_bindings)
    groups = list(manuscript_groups)
    if groups and len(groups) != len(bindings):
        raise ValueError('Manuscript groups must identify every supplied binding')
    # Default old stores have no comparison owner; recovery explicitly binds
    # a store with this scope so legacy and r5 rows share one per-file builder.
    comparison_scope = getattr(_fresh_rows, 'comparison_scope', nullcontext)
    with comparison_scope():
        observer = _Observer(saved, bindings, manuscript_scope)
        result = numeric.compare_file(saved, regenerated, manuscript_bindings=bindings,
                                      figure_evidence=figure_evidence, reading_observer=observer)
        for row, group in zip(result.get('per_number') or [], groups):
            row['a2_group'] = group
        result['v293_reading'] = observer.finish(result)
        return result


def attach_restored_reading(comparison, saved, restored, *, manuscript_bindings=(), manuscript_groups=(),
                            manuscript_scope=None):
    """Enumerate restored values without changing the original restored record."""
    inventory = compare_file(saved, restored, manuscript_bindings=manuscript_bindings,
                             manuscript_groups=manuscript_groups, manuscript_scope=manuscript_scope)
    payload = inventory.pop('v293_reading')
    payload['inventory_comparison'] = inventory
    # Indices in this payload resolve against inventory_comparison.
    payload['value_reference_root'] = '/v293_reading/inventory_comparison'
    binding = comparison.get('restored_input') or {}
    verified = (comparison.get('restored_input_binding_verified') is True
                and binding.get('source_sha256_verified') is True
                and binding.get('sha256') == binding.get('restored_sha256')
                == (inventory.get('regenerated') or {}).get('sha256')
                == (inventory.get('saved') or {}).get('sha256'))
    payload['restored_binding_verified'] = verified
    payload['designated_fixed'] = binding.get('designated_fixed') is True
    payload['restored_not_regenerated'] = True
    if not verified:
        payload.update(printed=None, exact=None, numerical=None)
        payload['gaps'].append('restored_input_binding_unverified')
    comparison['v293_reading'] = payload
    return comparison


def _event(row, relative, reference, write):
    if not isinstance(row, dict) or row.get('relative_path') != relative or not isinstance(reference, dict):
        return False
    event = row.get('event') or {}
    return (event.get('success') is True and event.get('write_capable' if write else 'read_capable') is True
            and isinstance(event.get('path'), str) and isinstance(reference.get('path'), str)
            and numeric._same_path(event['path'], reference['path']))


def attach_figure_reading(relative, comparison, a3, file_readings):
    """Use executed command runtime write/read evidence, without a PID gate."""
    reference = comparison.get('regenerated') or {}
    records = []
    for index, call in enumerate(a3.get('final_command_results') or []):
        writes = [row for row in call.get('v29_successful_writes') or []
                  if _event(row, relative, reference, True)]
        if not writes:
            continue
        dependencies, read_records = {}, []
        for row in call.get('v29_successful_reads') or []:
            name = row.get('relative_path') if isinstance(row, dict) else None
            if (not isinstance(name, str) or Path(name).suffix.lower() in numeric.FIGURE_EXTENSIONS
                    or (name not in file_readings and Path(name).suffix.lower() not in SCIENTIFIC_DATA_EXTENSIONS)):
                continue
            target = file_readings.get(name) or {}
            target_ref = target.get('restored_copy') if target.get('set_aside') is True else target.get('regenerated')
            if not _event(row, name, target_ref or {}, False):
                dependencies[name] = {reading: None for reading in READINGS}
                read_records.append({'path': name, 'gap': 'runtime_read_not_bound_to_compared_file'})
                continue
            payload = target.get('v293_reading') or {}
            dependencies[name] = {reading: payload.get(reading) for reading in READINGS}
            dependencies[name]['printed'] = _printed_writer_input(payload)
            if target.get('set_aside') is True:
                for reading in READINGS:
                    dependencies[name][reading] = (dependencies[name][reading] if
                        payload.get('restored_binding_verified') is True and payload.get('designated_fixed') is True else None)
            read_records.append({'path': name, 'source_pointer': '/A3/numerical_files', 'read_evidence': row})
        completed = call.get('returncode') == 0 and call.get('status') == 'completed'
        coverage = call.get('v293_io_coverage')
        empty_reads_known = (call.get('v29_successful_reads') is not None
                             and _complete_evidence(coverage, 'read_complete'))
        readings = {reading: False if not completed else
                    _all(value[reading] for value in dependencies.values()) if dependencies else
                    True if empty_reads_known else None
                    for reading in READINGS}
        records.append({'command_index': index, 'argv': call.get('argv'), 'returncode': call.get('returncode'),
                        'status': call.get('status'), 'write_evidence': writes,
                        'runtime_data_reads': read_records, 'data_readings': dependencies,
                        'io_coverage': coverage, 'readings': readings})
    chosen = records[-1] if records else None
    value = {'policy': POLICY, 'kind': 'figure', 'writer_records': records,
             'selected_writer': chosen['command_index'] if chosen else None,
             'gaps': [] if chosen else ['successful_runtime_figure_writer_evidence_missing'],
             'internal_unwritten_figure_quantities_not_covered': True}
    presence = comparison.get('v293_output_presence')
    output_absent = (_bound_evidence(presence) and presence.get('exists') is False
                     and presence.get('relative_path') == relative)
    coverage = a3.get('v293_io_coverage')
    unbound_writer = any(isinstance(row, dict) and row.get('relative_path') == relative
        and (row.get('event') or {}).get('success') is True
        and (row.get('event') or {}).get('write_capable') is True
        for call in a3.get('final_command_results') or [] for row in call.get('v29_successful_writes') or [])
    no_writer_proven = (not chosen and a3.get('final_command_results') is not None
                        and not unbound_writer and _complete_evidence(coverage))
    value.update(chosen['readings'] if chosen else {name: None for name in READINGS})
    if output_absent or no_writer_proven:
        value.update({name: False for name in READINGS})
        value['gaps'] = []
        value['failure_evidence'] = ({'kind': 'regenerated_figure_absent', **presence} if output_absent else
            {'kind': 'complete_trace_has_no_successful_figure_writer', **coverage})
    comparison['v293_reading'] = value
    return comparison


def _resolve(comparison, row):
    payload = comparison['v293_reading']
    pointer = row['source_pointer']
    source = comparison
    if payload.get('inventory_comparison') is not None and not pointer.startswith('/v293_reading/'):
        source = payload['inventory_comparison']
    for part in pointer.strip('/').split('/'):
        source = source[int(part)] if isinstance(source, list) else source[part]
    values = {key: source.get(key) for key in ('saved', 'regenerated')}
    for side, literal in (row.get('literal_overrides') or {}).items():
        values[side] = {'type': literal['type'], 'value': values[side] if 'value_source' in literal else literal['value']}
    return {'file': comparison.get('path'), 'path': row['path'], **values,
            'source_pointer': pointer}


def finalize_readings(result, boundary):
    """Attach r5 readings/report without mutating old strict/boundary readings."""
    a3 = result.get('A3') or {}
    closure = a3.get('reported_result_closure') or {}
    paths = closure.get('paths')
    files = a3.get('numerical_files') or []
    by_path = {row.get('path'): row for row in files}
    inventory_known = isinstance(paths, list) and len(by_path) == len(files) and set(by_path) == set(paths)
    scoped = [by_path[p] for p in paths] if inventory_known else files
    figures = [row for row in scoped if Path(row.get('path', '')).suffix.lower() in numeric.FIGURE_EXTENSIONS]
    data = [row for row in scoped if Path(row.get('path', '')).suffix.lower() not in numeric.FIGURE_EXTENSIONS]
    complete = inventory_known and all((row.get('v293_reading') or {}).get('inventory_complete') is True for row in data)
    totals = {name: sum(row['v293_reading']['counts'][name] for row in data) if complete and all(row['v293_reading']['counts'][name] is not None for row in data) else None
              for name in ('nonmetadata_total', 'metadata_total', 'exact_reproduced', 'numerical_reproduced')}
    paper = []
    for comparison in data:
        payload = comparison.get('v293_reading') or {}
        old = payload.get('inventory_comparison', comparison)
        for row in payload.get('paper_numbers') or []:
            binding = (old.get('per_number') or [])[row['binding_index']]
            if binding.get('a2_group') == 'abstract_conclusion':
                continue
            paper.append({'file': comparison.get('path'), **row})
    a2 = result.get('A2') or {}
    expected_paper = [item for group in ('tables', 'text')
                      for item in (a2.get(group) or {}).get('items') or []
                      if isinstance(item, dict) and (item.get('match') or {}).get('file') in set(paths or [])]
    paper_scope_known = all(isinstance(a2.get(group), dict) and
        a2[group].get('items') is not None and not isinstance(a2[group]['items'], (str, bytes, dict))
        and hasattr(a2[group]['items'], '__iter__') and hasattr(a2[group]['items'], '__len__')
        for group in ('tables', 'text'))
    paper_coverage_unknown = not inventory_known or not paper_scope_known or len(expected_paper) != len(paper)
    paper_unknown = paper_coverage_unknown or any(row.get('metadata') is None for row in paper)
    paper_scored = [row for row in paper if row.get('metadata') is False]
    printed_numbers = _paper_printed(paper, coverage_known=not paper_coverage_unknown)
    restored = [row for row in a3.get('restored_inputs') or [] if row.get('path') in set(paths or [])]
    designated = all(row.get('designated_fixed') is True for row in restored)
    restored_valid = all((by_path.get(row.get('path'), {}).get('v293_reading') or {}).get('restored_binding_verified') is True for row in restored)
    env = boundary.get('environment_boundary') if isinstance(boundary, dict) else None
    gaps = boundary.get('remaining_gaps') if isinstance(boundary, dict) else None
    # Only the unchanged boundary's explicit environment exclusions are used.
    verified_restored = {row.get('path') for row in restored if
                        (by_path.get(row.get('path'), {}).get('v293_reading') or {}).get('restored_binding_verified') is True}
    remaining = [gap for gap in gaps if not (gap.get('kind') == 'scientific_writer_not_observed'
                 and gap.get('path') in verified_restored)] if isinstance(gaps, list) else None
    commands = (env.get('classification') or {}).get('commands_completed') if isinstance(env, dict) else None
    if commands is None:
        commands = a3.get('command_sequence_completed')
    source = (result.get('source_integrity') or {}).get('unchanged')
    unavailable = env.get('scientific_input_unavailable_paths') if isinstance(env, dict) else None
    base = True if (inventory_known and bool(paths) and isinstance(env, dict) and remaining == []
                    and not unavailable and source is True and commands is True and restored_valid) else None
    reason = a3.get('nr_reason')
    if commands is True and isinstance(boundary, dict) and boundary.get('supplementary_failures') and reason in {'command failed', 'budget exhausted'}:
        reason = None
    readings = {}
    for name in READINGS:
        scalar = printed_numbers if name == 'printed' else _all((row.get('v293_reading') or {}).get(name) for row in data)
        figure = _all((row.get('v293_reading') or {}).get(name) for row in figures)
        value = _all([base, scalar, figure, designated])
        category, verdict, detail = None, 'pass' if value is True else 'fail' if value is False else 'indeterminate_record', None
        if a3.get('instrument_operational_failure') is True:
            value, category, verdict, detail = None, 'instrument', 'indeterminate_instrument', 'Recorded instrument operation failed.'
        elif reason in {'no entry point', 'command failed', 'budget exhausted', 'environment'}:
            value, category, verdict, detail = False, {'no entry point': 'no_entry', 'command failed': 'command_failure', 'budget exhausted': 'budget', 'environment': 'environment'}[reason], 'NR', reason
        elif not designated:
            category, detail = 'designated_fixed', 'A restored closure file is not designated-fixed.'
        elif value is None:
            category, detail = 'record', 'A scalar inventory, printed binding, runtime figure dependency or unexcluded closure obligation is unresolved.'
        elif value is False:
            category, detail = 'scientific_difference', 'Complete nonmetadata comparison evidence establishes a difference.'
        readings[name] = {'M1c': value, 'value': value, 'verdict': verdict, 'category': category, 'reason': detail,
                          'M1a': (result.get('readings', {}).get('strict') or {}).get('M1a'),
                          'M1b': (result.get('readings', {}).get('strict') or {}).get('M1b')}
        readings[name]['overall_pass'] = _all([readings[name]['M1a'], readings[name]['M1b'], value])
    counts = {'closure_nonmetadata_values_total': _count(totals['nonmetadata_total'], 'All nonmetadata scalar positions in the complete closure', 'Incomplete or unsupported scalar inventory'),
              'closure_metadata_values_total': _count(totals['metadata_total'], 'Metadata scalar positions, excluded from every scored reading', 'Incomplete or unsupported scalar inventory'),
              'closure_nonmetadata_exact_reproduced': _count(totals['exact_reproduced'], 'All nonmetadata scalar positions under exact reading', 'Incomplete or unsupported scalar inventory'),
              'closure_nonmetadata_numerical_reproduced': _count(totals['numerical_reproduced'], 'All nonmetadata scalar positions under numerical reading', 'Incomplete or unsupported scalar inventory'),
              'paper_traced_nonmetadata_total': _count(None if paper_unknown else len(paper_scored), 'Independent traced paper numbers after metadata exclusion', 'Unresolved original metadata binding'),
              'paper_metadata_excluded': _count(None if paper_unknown else sum(row.get('metadata') is True for row in paper), 'Metadata paper numbers excluded from scoring', 'Some paper metadata bindings are unresolved'),
              'paper_metadata_excluded_definite': _count(sum(row.get('metadata') is True for row in paper), 'Definitely excluded metadata paper numbers'),
              'paper_printed_reproduced': _count(None if paper_unknown or any(row.get('reproduced') is None for row in paper_scored) else sum(row['reproduced'] is True for row in paper_scored), 'Printed precision matches', 'Printed evidence unresolved'),
              'figures_total': _count(len(figures) if inventory_known else None, 'Closure figure files', 'Closure inventory unavailable')}
    for name in READINGS:
        known = inventory_known and all((row.get('v293_reading') or {}).get(name) is not None for row in figures)
        counts['figures_' + name + '_regenerated'] = _count(sum((row.get('v293_reading') or {}).get(name) is True for row in figures) if known else None, 'Successful runtime writers with inputs reproduced under ' + name, 'Runtime writer/read evidence unresolved')
    strict_figures = [row for row in a3.get('closure_files') or [] if row.get('path') in {f.get('path') for f in figures}]
    counts['pixels_equal_observed'] = _count(sum(row.get('reproduced') is True for row in strict_figures if row.get('mode') in {'pdf_fixed_dpi_pixel_exact', 'png_decoded_pixel_exact'}), 'Observed retained pixel diagnostics')
    differences = {name: [] for name in ('exact', 'numerical')}
    difference_counts = {name: 0 for name in differences}
    for comparison in data:
        for row in (comparison.get('v293_reading') or {}).get('values') or []:
            for name in differences:
                if row.get(name) is False:
                    difference_counts[name] += 1
                    if len(differences[name]) < 3:
                        differences[name].append(_resolve(comparison, row))
    for name in differences:
        known = complete and all(row.get(name) is not None for comparison in data
                                 for row in comparison['v293_reading']['values'] if not row['metadata'])
        counts['nonmetadata_' + name + '_differences'] = _count(difference_counts[name] if known else None, 'Complete scalar differences; full records retained in each file', 'Incomplete scalar inventory or unresolved comparison; observed differences separately retained')
    result['readings_v293'] = readings
    result['v293_report'] = {'policy': POLICY, 'printed_input_policy': PRINTED_INPUT_POLICY,
                            'counts': counts, 'first3_differences': differences,
                            'known_difference_counts': difference_counts, 'paper_numbers': paper,
                            'all_restored_in_S_designated_fixed': designated,
                            'restored_bindings_verified': restored_valid,
                            'remaining_gaps': remaining, 'environment_gaps_set_aside': boundary.get('environment_gaps_set_aside') if isinstance(boundary, dict) else None,
                            'strict_boundary_pixel_diagnostics_unchanged': True,
                            'full_scalar_values_are_not_numeric_array_counts': True,
                            'primary_reading': 'printed'}
    return result
