"""Compare selected scientific result fields from retained original/replay pairs."""

from collections import Counter, defaultdict
from contextlib import ExitStack
import csv
from decimal import Decimal, InvalidOperation, localcontext
from fnmatch import translate
from functools import lru_cache
from itertools import zip_longest
import json
import mmap
from pathlib import Path, PurePosixPath
import re
import stat
import sys


HERE = Path(__file__).resolve().parent
SSD = HERE.parent.parent
sys.path.insert(0, str(HERE))
from numeric_review import clock_key, values
from paper_sources import source_pointers
from archived_values import audit_pairs

MISSING = object()
WILD = '[*]'
ABS_TOL = Decimal('1e-8')
REL_TOL = Decimal('1e-5')
NUMTEXT = re.compile(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?')
ITERATIONS = frozenset('iteration iterations iteration_count num_iterations n_iter n_iterations nit solver_iters solver_iterations n_solver_iterations iterations_used iters num_iters iterations_to_convergence iterations_taken simplex_iterations inner_iterations outer_iterations optimization_iterations solver_iteration'.split())
CONVERGENCE = frozenset('solver_status solver_message solver_success converged convergence_status convergence_flag convergence_reason termination_status termination_reason stop_reason stopping_reason solver_returncode solver_exit_code optimization_status solve_status optimizer_status solve_success'.split())
SELECTION = frozenset('selected_index selected_indices selected_idx chosen_index chosen_indices chosen_idx winner_index best_index best_idx chosen_action_index selected_action_index selected_candidate_index selected_tuning_index selected_config_index chosen_candidate_index chosen_mask_index selected_mask_index selected_probe_index selected_probe_indices selected_beam_idx selection_index argmin argmax row_index eval_index scene_index scenario_index configuration_index'.split())
REPLAY_METADATA = frozenset('seed seeds seed_id seed_base rng_seed random_seed bootstrap_seed evaluation_seed replay_seed git_commit sha256 checksum artifact_hash results_hash result_hash version schema_version schema epoch cli_version'.split())
CONFIGURATION_BRANCHES = frozenset('protocol registration registration_receipt frozen_config configuration model_parameters source_hashes artifact_hashes environment runtime_environment reproducibility git metadata'.split())
OTHER_TIMING = frozenset('timestamp_utc created_at_utc started_at_utc finished_at_utc evaluated_at_utc aggregate_utc creation_time_utc generated_at_utc wall_time_s wall_time elapsed_time elapsed_time_s elapsed_time_seconds pilot_seconds_per_family actual_wall_seconds created_unix'.split())


def read(path):
    with path.open('rb') as stream:
        return json.load(stream)


def write_new(path, document):
    with path.open('x', encoding='utf-8') as stream:
        json.dump(document, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write('\n')


def safe(path, directory=False):
    path = Path(path)
    if not path.is_absolute() or not path.is_relative_to(SSD) or path.resolve(strict=True) != path:
        raise ValueError(f'Nonliteral SSD evidence path: {path}')
    record = path.stat()
    if getattr(record, 'st_flags', 0) & 0x40000000:
        raise ValueError(f'Placeholder evidence path: {path}')
    if not (stat.S_ISDIR(record.st_mode) if directory else stat.S_ISREG(record.st_mode)):
        raise ValueError(f'Wrong evidence path type: {path}')
    return path


@lru_cache(maxsize=8192)
def bound(path):
    return values._reference(safe(path))


def verified(binding):
    actual = bound(Path(binding['path']))
    if actual['sha256'] != binding['sha256'] or ('bytes' in binding and actual['bytes'] != binding['bytes']):
        raise ValueError(f'Evidence bytes differ from the archived hash: {binding["path"]}')
    return Path(actual['path'])


def location(root, path):
    key = PurePosixPath(path)
    if key.is_absolute() or '..' in key.parts or not key.parts or str(key) != path:
        raise ValueError(f'Invalid relative evidence path: {path}')
    return root / key


def pointer(parts, group=False):
    return '/' + '/'.join(WILD if group and isinstance(key, int) else str(key).replace('~', '~0').replace('/', '~1') for key in parts)


@lru_cache(maxsize=32768)
def matcher(pattern):
    return re.compile(translate(pattern.replace('[*]', '[[]*[]]')))


def matches(pattern, exact, normalized):
    return bool(matcher(pattern).fullmatch(exact) or matcher(pattern).fullmatch(normalized))


def timing_key(subject, file, location):
    if key := clock_key(subject, file, location):
        return key
    return next((part for part in location.lower().split('/') if part in OTHER_TIMING), None)


def evidence(records):
    checked = []
    for item in records:
        item = {'path': item} if isinstance(item, str) else dict(item)
        try:
            actual = bound(Path(item['path']))
            if item.get('sha256', actual['sha256']) != actual['sha256']:
                raise ValueError('SHA-256 mismatch')
            checked.append({**item, **actual})
        except (OSError, ValueError) as error:
            checked.append({**item, 'error': str(error)})
    return checked


def number(value, strings=False):
    if type(value) is int or isinstance(value, Decimal):
        return value
    if strings and isinstance(value, str):
        value = value.strip()
        if NUMTEXT.fullmatch(value) or value in {'NaN', 'nan', 'inf', '-inf', '+inf', 'Infinity', '-Infinity'}:
            return Decimal(value)
    return None


def identical(a, b):
    if a is MISSING or b is MISSING:
        return a is b
    if isinstance(a, Decimal) and isinstance(b, Decimal) and a.is_nan() and b.is_nan():
        return True
    return type(a) is type(b) and a == b or type(a) is not bool and type(b) is not bool and a == b


class Scope:
    def __init__(self, subject, file, spec, bindings):
        self.subject, self.file, self.spec = subject, file, spec
        self.bindings = {entry['field']: entry for entry in bindings}
        self.stats = Counter()
        self.research = Counter()
        self.process = {}
        self.outliers = []
        self.maximum = None
        self.selected_patterns = set()
        self.resolved_bindings = set()
        self.archived_pairs = {}
        self.pruned = set()
        self._lane_cache = {}
        self._exact_rules = any(re.search(r'/\d+(?=/|$)', str(p)) for p in (
            *spec.get('select', ()), *spec.get('exclude', ()), *spec.get('research_override', ()),
            *(rule['select'] for rule in spec.get('process', ())),
            *(rule['select'] if isinstance(rule, dict) else rule for rule in spec.get('timing', ())),
        ))

    def time_rule(self, exact, normalized):
        return next((rule for rule in self.spec.get('timing', ())
                     if matches(rule['select'] if isinstance(rule, dict) else rule, exact, normalized)), None)

    def prune(self, parts):
        options = self.spec.get('omit_subtrees', ())
        if not options or not parts:
            return False
        exact, group = pointer(parts), pointer(parts, True)
        if any(field == exact or field.startswith(exact + '/') for field in self.bindings):
            return False
        for rule in options:
            pattern = rule['select'] if isinstance(rule, dict) else rule
            if matches(pattern, exact, group):
                self.pruned.add(group)
                return True
        return False

    def lane(self, parts):
        exact = pointer(parts)
        normalized = pointer(parts, True)
        if once := self.bindings.get(exact):
            self.resolved_bindings.add(exact)
            if rule := self.time_rule(exact, normalized):
                return 'timing', normalized, 'The source file states that this field records measured computation time.', rule.get('evidence', ()) if isinstance(rule, dict) else ()
            if key := timing_key(self.subject, self.file, normalized):
                return 'timing', normalized, key, ()
            return 'research', normalized, once['basis'], once.get('evidence', ())
        cache_key = exact if self._exact_rules else normalized
        if cache_key in self._lane_cache:
            return self._lane_cache[cache_key]
        lane, reason, support = self.get_lane(parts, exact, normalized)
        answer = lane, normalized, reason, support
        self._lane_cache[cache_key] = answer
        return answer

    def get_lane(self, parts, exact, normalized):
        if rule := self.time_rule(exact, normalized):
            return 'timing', 'The source file states that this field records measured computation time.', rule.get('evidence', ()) if isinstance(rule, dict) else ()
        if key := timing_key(self.subject, self.file, normalized):
            return 'timing', key, ()
        for rule in self.spec.get('process', ()):
            if matches(rule['select'], exact, normalized):
                return 'process', rule['reason'], rule.get('evidence', ())
        if any(matches(p, exact, normalized) for p in self.spec.get('research_override', ())):
            return 'research', self.spec['basis'], self.spec.get('evidence', ())
        fields = tuple(str(k).lower() for k in parts if not isinstance(k, int))
        last = fields[-1] if fields else ''
        if any(k in ITERATIONS for k in fields):
            return 'process', 'The field records the iteration count or the iteration sequence of a solver.', ()
        if any(k in CONVERGENCE for k in fields):
            return 'process', 'The field records the convergence, termination or status of a solver.', ()
        if any(k in SELECTION for k in fields):
            return 'process', 'The field records an internal index or a selected position.', ()
        if self.spec['role'] == 'process':
            return 'process', self.spec['basis'], self.spec.get('evidence', ())
        if last in REPLAY_METADATA or any(k in CONFIGURATION_BRANCHES for k in fields[:-1]):
            return 'excluded', 'configuration or audit identifier', ()
        if any(matches(p, exact, normalized) for p in self.spec.get('exclude', ())):
            return 'excluded', 'existing semantic exclusion', ()
        if self.spec['role'] == 'binding_only':
            return 'excluded', 'only confirmed manuscript fields', ()
        if selectors := self.spec.get('select', ()):
            found = {p for p in selectors if matches(p, exact, normalized)}
            if not found:
                return 'excluded', 'no selected result role', ()
            self.selected_patterns.update(found)
        return 'research', self.spec['basis'], self.spec.get('evidence', ())

    def proc(self, normalized, reason, support):
        if normalized not in self.process:
            self.process[normalized] = {'reason': reason, 'evidence': evidence(support or self.spec.get('evidence', ())), 'counts': Counter()}
        return self.process[normalized]['counts']

    def scalar(self, parts, a, b, strings=False):
        if a is MISSING and b is MISSING:
            return
        lane, normalized, reason, support = self.lane(parts)
        if b is MISSING and self.archived_pairs:
            pair = self.archived_pairs.get(pointer(parts))
            if pair and number(a, strings) == pair[0]:
                b = pair[1]
            elif pair:
                self.stats['archived_source_value_mismatch'] += 1
        if lane == 'process':
            counts = self.proc(normalized, reason, support)
            counts['original'] += a is not MISSING
            counts['replay'] += b is not MISSING
            if a is not MISSING and b is not MISSING:
                counts['compared'] += 1
                counts['changed'] += not identical(a, b)
            return
        a, b = number(a, strings), number(b, strings)
        if a is None and b is None:
            return
        if lane != 'research':
            self.stats[lane] += 1
            return
        if a is None or b is None:
            self.stats['unpaired'] += 1
            if len(self.outliers) < 12:
                self.outliers.append({'field': pointer(parts), 'a': str(a), 'b': str(b), 'kind': 'unpaired'})
            return
        self.stats['compared'] += 1
        self.research[normalized] += 1
        a_finite = not isinstance(a, Decimal) or a.is_finite()
        b_finite = not isinstance(b, Decimal) or b.is_finite()
        if not (a_finite and b_finite):
            self.stats['nonfinite'] += 1
            if not identical(a, b):
                self.stats['incompatible_nonfinite'] += 1
            return
        if a == b:
            if self.maximum is None:
                self.record_max(parts, a, b, Decimal(0), Decimal(0))
            return
        self.stats['different'] += 1
        d = abs(Decimal(a) - Decimal(b))
        over = d > ABS_TOL + REL_TOL * abs(b)
        self.stats['above_tolerance'] += over
        if over and len(self.outliers) < 12:
            self.outliers.append({'field': pointer(parts), 'a': str(a), 'b': str(b), 'absolute_difference': str(d), 'kind': 'above_tolerance'})
        relative = d / abs(b) if b else Decimal('Infinity')
        self.record_max(parts, a, b, d, relative)

    def record_max(self, parts, a, b, difference, relative):
        if self.maximum is None or relative > Decimal(self.maximum['relative_difference']):
            self.maximum = {'field': pointer(parts), 'a': str(a), 'b': str(b), 'absolute_difference': str(difference), 'relative_difference': str(relative)}


def json_load(payload):
    return json.loads(payload, parse_float=Decimal, parse_constant=Decimal, object_pairs_hook=values._json_object)


def keyed(items, fields):
    result = {}
    for index, item in enumerate(items):
        if not isinstance(item, dict) or not all(field in item and type(item[field]) in (int, str, Decimal) for field in fields):
            return None
        key = tuple(item[field] for field in fields)
        if key in result:
            return None
        result[key] = (index, item)
    return result


def walk(a, b, scope, parts=(), strings=False):
    if scope.prune(parts):
        return
    container_a = isinstance(a, (dict, list))
    container_b = isinstance(b, (dict, list))
    if not (container_a or container_b):
        scope.scalar(parts, a, b, strings)
        return
    if isinstance(a, dict) or isinstance(b, dict):
        ad = a if isinstance(a, dict) else {}
        bd = b if isinstance(b, dict) else {}
        for k in dict.fromkeys((*ad, *bd)):
            walk(ad.get(k, MISSING), bd.get(k, MISSING), scope, (*parts, k), strings)
    if isinstance(a, list) or isinstance(b, list):
        al = a if isinstance(a, list) else []
        bl = b if isinstance(b, list) else []
        fields = scope.spec.get('identity', ())
        ak, bk = (keyed(al, fields), keyed(bl, fields)) if fields and (al or bl) else (None, None)
        if ak is not None and bk is not None:
            for key in dict.fromkeys((*ak, *bk)):
                oi, old = ak.get(key, (None, MISSING))
                ni, new = bk.get(key, (None, MISSING))
                walk(old, new, scope, (*parts, oi if oi is not None else ni), strings)
        else:
            if fields and not parts and al and bl:
                scope.stats['identity_unresolved'] += 1
                for index, x in enumerate(al):
                    walk(x, MISSING, scope, (*parts, index), strings)
                for index, y in enumerate(bl):
                    walk(MISSING, y, scope, (*parts, index), strings)
            else:
                for index, (x, y) in enumerate(zip_longest(al, bl, fillvalue=MISSING)):
                    walk(x, y, scope, (*parts, index), strings)
    if not container_a and a is not MISSING:
        scope.scalar(parts, a, MISSING, strings)
    if not container_b and b is not MISSING:
        scope.scalar(parts, MISSING, b, strings)


def walk_spans(a, b, sa, sb, scope, parts=()):
    if scope.prune(parts):
        return
    size = max(values._size(sa), values._size(sb))
    if size <= 2_097_152:
        walk(json_load(a[slice(*sa)]) if sa is not None else MISSING,
             json_load(b[slice(*sb)]) if sb is not None else MISSING, scope, parts,
             scope.spec.get('numeric_strings', False))
        return
    ka, kb = values._kind(a, sa), values._kind(b, sb)
    if (ka, kb) in {(b'{', b'{'), (b'{', None), (None, b'{')}:
        da = values._key_index(a, sa) if sa is not None else {}
        db = values._key_index(b, sb) if sb is not None else {}
        for k in dict.fromkeys((*da, *db)):
            walk_spans(a, b, da.get(k), db.get(k), scope, (*parts, k))
    elif (ka, kb) in {(b'[', b'['), (b'[', None), (None, b'[')}:
        if scope.spec.get('identity') and not parts:
            raise ValueError('Large JSON root array requires author-ordered rows or a bounded table export for identity matching')
        rows = zip_longest(values._children(a, sa, b'['), values._children(b, sb, b'['))
        for index, (left, right) in enumerate(rows):
            walk_spans(a, b, left[1] if left else None, right[1] if right else None, scope, (*parts, index))
    elif ka is not None and kb is not None:
        walk_spans(a, b, sa, None, scope, parts)
        walk_spans(a, b, None, sb, scope, parts)
    else:
        walk(json_load(a[slice(*sa)]) if sa is not None else MISSING,
             json_load(b[slice(*sb)]) if sb is not None else MISSING, scope, parts,
             scope.spec.get('numeric_strings', False))


def json_pair(a, b, scope):
    with ExitStack() as stack:
        streams = [stack.enter_context(p.open('rb')) if p else None for p in (a, b)]
        arrays = [stack.enter_context(mmap.mmap(x.fileno(), 0, access=mmap.ACCESS_READ)) if x else None for x in streams]
        left, right = (values._root_span(x) if x is not None else None for x in arrays)
        walk_spans(*arrays, left, right, scope)


def line_pair(a, b, scope, suffix):
    with ExitStack() as stack:
        def rows(path):
            if path is None:
                return iter(())
            if suffix == '.jsonl':
                stream = stack.enter_context(path.open('rb'))
                return (json_load(row) for row in stream if row.strip())
            stream = stack.enter_context(path.open('r', encoding='utf-8-sig', newline=''))
            source = csv.DictReader(stream, delimiter='\t' if suffix == '.tsv' else ',')
            if not source.fieldnames or len(set(source.fieldnames)) != len(source.fieldnames):
                raise ValueError('Missing or repeated table column names')
            return source

        al, bl = rows(a), rows(b)
        if scope.spec.get('identity'):
            walk(list(al), list(bl), scope, strings=suffix != '.jsonl')
        else:
            for i, (x, y) in enumerate(zip_longest(al, bl, fillvalue=MISSING)):
                if any(isinstance(row, dict) and None in row for row in (x, y)):
                    raise ValueError('At least one table row has surplus cells')
                walk(x, y, scope, (i,), strings=suffix != '.jsonl')


def np_pair(a, b, scope, suffix):
    from numpy import load
    with ExitStack() as stack:
        def arrays(path):
            if not path:
                return {}
            if suffix == '.npy':
                return {'values': load(path, allow_pickle=False, mmap_mode='r')}
            return stack.enter_context(load(path, allow_pickle=False))

        old, new = arrays(a), arrays(b)
        for name in dict.fromkeys((*old, *new)):
            array_pair(old[name] if name in old else None, new[name] if name in new else None, scope, ('arrays', name))


def array_pair(a, b, scope, parts):
    import numpy as np
    size_a, size_b = (int(x.size) if x is not None else 0 for x in (a, b))
    lane, grouped, reason, support = scope.lane(parts)
    if lane == 'excluded' and any(field.startswith(pointer(parts) + '/') for field in scope.bindings):
        for field in scope.bindings:
            prefix = pointer(parts) + '/'
            if not field.startswith(prefix):
                continue
            index = tuple(map(int, field[len(prefix):].split('/')))
            def at(array):
                if array is None or len(index) != array.ndim or any(i < 0 or i >= size for i, size in zip(index, array.shape)):
                    return MISSING
                value = array[index].item()
                return Decimal(str(value)) if type(value) is float else value
            scope.scalar((*parts, *index), at(a), at(b))
        return
    if lane == 'timing':
        scope.stats[lane] += max(size_a, size_b)
    if lane not in {'research', 'process'}:
        return
    compatible = a is not None and b is not None and a.shape == b.shape
    if lane == 'process':
        counts = scope.proc(grouped, reason, support)
        counts['original'] += size_a
        counts['replay'] += size_b
        if compatible:
            counts['compared'] += size_a
            counts['changed'] += int(np.count_nonzero(a != b))
        return
    a_numeric, b_numeric = (x is not None and x.dtype.kind in 'iufc' for x in (a, b))
    if not compatible or not (a_numeric and b_numeric):
        if a_numeric or b_numeric:
            scope.stats['unpaired'] += (size_a if a_numeric else 0) + (size_b if b_numeric else 0)
        return
    aa, bb = a.flat, b.flat
    for offset in range(0, size_a, 262_144):
        dtype = np.clongdouble if a.dtype.kind == 'c' or b.dtype.kind == 'c' else np.longdouble
        x, y = (np.asarray(flat[offset:offset + 262_144], dtype=dtype) for flat in (aa, bb))
        finite = np.isfinite(x) & np.isfinite(y)
        equal = (x == y) | (np.isnan(x) & np.isnan(y))
        scope.stats['compared'] += x.size
        scope.research[grouped] += x.size
        scope.stats['nonfinite'] += int(np.count_nonzero(~finite))
        scope.stats['incompatible_nonfinite'] += int(np.count_nonzero(~(finite | equal)))
        with np.errstate(all='ignore'):
            delta = np.abs(x - y)
            magnitude = np.abs(y)
            over = finite & (delta > np.longdouble('1e-8') + np.longdouble('1e-5') * magnitude)
            ratio = np.divide(delta, magnitude, out=np.full(delta.shape, np.inf, dtype=np.longdouble), where=magnitude != 0)
        scope.stats['different'] += int(np.count_nonzero(finite & ~equal))
        scope.stats['above_tolerance'] += int(np.count_nonzero(over))
        if np.any(finite):
            ratio[~finite] = -1
            ratio[finite & equal] = 0
            pos = int(np.argmax(ratio))
            indices = tuple(int(i) for i in np.unravel_index(offset + pos, a.shape))
            scope.record_max((*parts, *indices), x[pos], y[pos], delta[pos], Decimal(str(ratio[pos])))


def compare_pair(a, b, scope):
    path = a or b
    if not path:
        return
    suffix = path.suffix.lower()
    with localcontext() as ctx:
        ctx.prec = 80
        if suffix == '.json':
            json_pair(a, b, scope)
        elif suffix in {'.jsonl', '.csv', '.tsv'}:
            line_pair(a, b, scope, suffix)
        elif suffix in {'.npz', '.npy'}:
            np_pair(a, b, scope, suffix)
        else:
            raise ValueError(f'Structured data format not supported: {suffix}')


def writer_paths(spec, bindings, replay):
    if replay is None:
        return set()
    files = {Path(x['path']) for x in bindings if 'error' not in x}
    if recorded := spec.get('replay_receipt'):
        files.add(verified(recorded) if isinstance(recorded, dict) else safe(recorded))
    if not spec.get('skip_neighbor_receipts'):
        for newer in (replay, *list(replay.parents)[:4]):
            p = newer / 'REPLAY_COMPLETE.json'
            if p.is_file() and not p.is_symlink():
                files.add(safe(p))
    found = set()
    for p in sorted(files):
        if p.name not in {'UNIT_RESULT.json', 'REPLAY_COMPLETE.json', 'NEW_READING_EVIDENCE.json'} or p.stat().st_size > 64_000_000:
            continue
        doc = read(p)
        if doc.get('arm') not in (spec['arm'], None) or doc.get('unit') not in (spec['unit'], None):
            continue
        if p.name == 'NEW_READING_EVIDENCE.json':
            result = doc.get('unit_result')
            if not result:
                continue
            doc = read(verified(result))
        found.update((doc.get('closure_successfully_written') or ()))
        if doc.get('scratch') and Path(doc['scratch']) != replay:
            continue
        for command in (doc.get('all_commands') or doc.get('commands') or ()):
            if command.get('returncode') != 0:
                continue
            for v in command.get('regenerated_paths') or ():
                if isinstance(v, str) and not v.startswith('/'):
                    found.add(v)
            for row in command.get('v29_successful_writes') or ():
                event = row.get('event', {})
                pth = Path(event.get('path', '/'))
                if pth.is_relative_to(replay) and event.get('success') is True and event.get('write_capable') is True:
                    found.add(pth.relative_to(replay).as_posix())
    return found


def literal_root(v):
    return safe(v, directory=True) if v else None


def select_files(spec, source, replay):
    work = {}
    missing_patterns = []
    for rule in spec.get('files', ()):
        field = rule['path']
        if not rule.get('basis') or rule['role'] not in {'research', 'process', 'binding_only'}:
            raise ValueError(f'Invalid role specification for {field}')
        if not any(c in field for c in '*?['):
            work[field] = rule.copy()
            continue
        if field.startswith('/') or '..' in Path(field).parts:
            raise ValueError(f'Invalid relative file glob {field}')
        paths = {file.relative_to(root).as_posix() for root in (source, replay) if root
                 for file in root.glob(field) if file.is_file() and not file.is_symlink()}
        if rule.get('must_match') and not paths:
            missing_patterns.append({'pattern': field, 'reason': 'The selected result file pattern has no match.'})
        for path in sorted(paths):
            work[path] = {**rule, 'path': path}
    return work, missing_patterns


def add_paper_bindings(entries, work):
    found = defaultdict(list)
    distinct = {(entry['path'], entry['field']): entry for entry in entries}
    for entry in distinct.values():
        file = entry['path']
        found[file].append(entry)
        if file not in work:
            work[file] = {'role': 'binding_only', 'path': file, 'basis': 'A manuscript binding points to a field of this file.',
                          'evidence': entry.get('evidence', ())}
    return found


def manuscript_audits(subject, spec):
    arm, unit = subject
    archived = (SSD / 'full-cohort-wara2-20261115/regen-20261116/m1b_20261116' / f'{arm}_{unit}.json',)
    current = HERE.parent / 'audits' / arm / unit / 'source'
    return [*archived, current / 'M1B.json', current / 'SOURCE_A1_A2.json', *map(Path, spec.get('paper_audits', ()))]


def get_file(root, path):
    candidate = location(root, path) if root and path else None
    if not candidate:
        return None
    try:
        return safe(candidate)
    except FileNotFoundError:
        return None


def measure_file(subject, source, replay, relative, rule, paper, written, archived=None):
    issues = []
    support = evidence(rule.get('evidence', ()))
    errors = [item for item in support if 'error' in item]
    research = rule['role'] != 'process' or bool(paper)
    if errors and research:
        issues.extend({'reason': 'The basis of the result field cannot be verified.', 'evidence': item} for item in errors)
    scope = Scope(subject, relative, rule, paper)
    before = after = None
    before_ref = after_ref = None
    freshness = 'not_paired'
    try:
        before = get_file(source, relative)
        alternative = rule.get('replay_path', relative)
        after = get_file(replay, alternative)
        before_ref = bound(before) if before else None
        after_ref = bound(after) if after else None
        for key, actual in [('original_sha256', before_ref), ('replay_sha256', after_ref)]:
            if rule.get(key) and (not actual or actual['sha256'] != rule[key]):
                raise ValueError(f'Paired bytes do not match expected {key}')
        if before and after:
            if before == after:
                raise ValueError('Same physical path selected for original and replay')
            hinted = rule.get('fresh')
            if hinted is False:
                after = None
                freshness = 'not_regenerated'
            elif alternative in written:
                freshness = 'recorded_write'
            elif hinted is True and support and not errors:
                freshness = 'linked_replay_proof'
            elif before_ref['sha256'] != after_ref['sha256']:
                freshness = 'different_staged_output'
            else:
                freshness = 'identical_without_write_proof'
        if before and not after and archived:
            if before_ref['sha256'] == archived['original_sha256']:
                if archived['exact']:
                    after = before
                    freshness = 'archived_equal_regenerated_bytes'
                elif archived['numbers']:
                    scope.archived_pairs = archived['numbers']
                    freshness = 'archived_value_pairs'
                    if not archived['complete']:
                        issues.append({'reason': 'Only part of the paired values of the earlier audit record was retained.'})
            elif research:
                issues.append({'reason': 'The hash of the original file in the earlier comparison record does not match the existing original file.'})
        if research and (not before or not after and not scope.archived_pairs):
            issues.append({'reason': 'The result file lacks a verifiable pair of original and re-executed versions.', 'available_original': bool(before), 'available_replay': bool(after)})
        compare_pair(before, after, scope)
    except (OSError, EOFError, ValueError, TypeError, KeyError, InvalidOperation) as error:
        issues.append({'reason': 'The structured file cannot be read or verified completely.', 'error': str(error)})
    for field in sorted(scope.bindings.keys() - scope.resolved_bindings):
        issues.append({'reason': 'A field bound to the manuscript was not located.', 'field': field})
    if research and before and after and scope.stats['compared'] == 0 and scope.stats['unpaired'] == 0:
        issues.append({'reason': 'No selected comparable value was verified in the file.'})
    if research and scope.stats['compared'] and freshness == 'identical_without_write_proof':
        issues.append({'reason': 'Both sides are byte-identical, but the existing records do not confirm that the re-execution wrote the file.'})
    return {'path': relative, 'role': rule['role'], 'basis': rule['basis'], 'evidence': support,
            'original': before_ref, 'replay': after_ref, 'freshness': freshness,
            'archived_comparison': {k: v for k, v in archived.items() if k != 'numbers'} if archived else None,
            'selected': rule.get('select'), 'aligned_by': rule.get('identity') or 'declared file order and matching keys',
            'timing_exclusions': rule.get('timing', ()),
            'pruned_subtrees': sorted(scope.pruned), 'omit_subtrees_basis': rule.get('omit_subtrees', ()),
            'paper_bindings': paper, 'counts': dict(scope.stats), 'research_fields': dict(scope.research),
            'process_fields': scope.process, 'max_relative_difference': scope.maximum,
            'outlier_samples': scope.outliers, 'issues': issues}


def compare_unit(spec):
    subject = spec['arm'], spec['unit']
    notes = list(spec.get('issues', ()))
    support = evidence(spec.get('evidence', ()))
    roots = []
    for name in ('source', 'replay'):
        try:
            roots.append(literal_root(spec.get(name)))
        except (OSError, ValueError) as error:
            notes.append(f'The evidence for the {name} path cannot be verified. {error}')
            roots.append(None)
    source, replay = roots
    written = writer_paths(spec, support, replay)
    todo, patterns = select_files(spec, source, replay)
    linked, manuscript = source_pointers(source, manuscript_audits(subject, spec), bound)
    fixed_macros = []
    for item in spec.get('excluded_config_macros', ()):
        links = evidence(item.get('evidence', ()))
        if links and any('sha256' in proof for proof in item['evidence']) and all('error' not in link for link in links):
            fixed_macros.append({**item, 'evidence': links})
    config_names = {item['macro'] for item in fixed_macros}
    manuscript['excluded_configuration_macros'] = fixed_macros
    manuscript['unresolved_report_macros'] = [name for name in manuscript.get('unresolved_report_macros', ()) if name not in config_names]
    linked = [item for item in linked if item.get('macro') not in config_names]
    paper = add_paper_bindings([*linked, *spec.get('paper_bindings', ())], todo)
    archived = {}
    if stored := spec.get('archived_audit'):
        try:
            audit = verified(stored) if isinstance(stored, dict) else safe(stored)
            needed = {rel for rel in todo if replay is None or not (replay / rel).is_file()}
            if needed:
                archived = audit_pairs(audit, needed, bound)
        except (OSError, ValueError) as error:
            notes.append(f'The paired values of the earlier audit record could not be read completely. {error}')
    results = [measure_file(subject, source, replay, rel, rule, paper[rel], written, archived.get(rel)) for rel, rule in sorted(todo.items())]
    stats = Counter()
    maximum = None
    blocked = list(patterns)
    if spec.get('coverage_gaps'):
        blocked.extend({'reason': reason} for reason in spec['coverage_gaps'])
    if manuscript.get('unresolved_report_macros'):
        blocked.append({'reason': 'A macro used in the manuscript text lacks a verifiable numeric source.', 'macros': manuscript['unresolved_report_macros']})
    for result in results:
        stats.update(result['counts'])
        witness = result['max_relative_difference']
        if witness and (maximum is None or Decimal(witness['relative_difference']) > Decimal(maximum['relative_difference'])):
            maximum = {'path': result['path'], **witness}
        if result['role'] != 'process' or result['paper_bindings']:
            blocked.extend({'path': result['path'], **item} for item in result['issues'])
    incomplete = bool(blocked or stats['unpaired'] or stats['incompatible_nonfinite'] or stats['identity_unresolved'] or stats['archived_source_value_mismatch'])
    if stats['above_tolerance']:
        category = 'beyond_tolerance'
    elif stats['compared'] == stats['nonfinite'] or incomplete:
        category = 'undecided'
    else:
        category = 'within_tolerance'
    return {'arm': spec['arm'], 'unit': spec['unit'], 'cohort': spec['cohort'], 'source': str(source) if source else None,
            'replay': str(replay) if replay else None, 'evidence': support, 'issues': notes, 'coverage_gaps': blocked,
            'coverage_complete': not incomplete and stats['compared'] > stats['nonfinite'], 'readout': category,
            'compared_numeric_values': int(stats['compared'] - stats['nonfinite']),
            'above_tolerance': int(stats['above_tolerance']), 'unpaired_numeric_values': int(stats['unpaired']),
            'nonfinite_pairs': int(stats['nonfinite']), 'max_relative_difference': maximum, 'counts': dict(stats),
            'manuscript_trace': manuscript, 'files': results}


def compare_arm(spec_path, output):
    implementation = [bound(HERE / name) for name in ('research_compare.py', 'paper_sources.py', 'archived_values.py')]
    method = bound(HERE / 'METHOD.md')
    data = read(safe(spec_path))
    arm = data['arm']
    if arm not in {'WARA2', 'U', 'P'} or not data['units']:
        raise ValueError('Invalid arm selection')
    todo = [{**item, 'arm': arm} for item in data['units']]
    if len({item['unit'] for item in todo}) != len(todo):
        raise ValueError('Duplicate cohort unit keys')
    if not output.is_relative_to(HERE) or not output.parent.is_dir():
        raise ValueError('Report must be written inside this task directory')
    results = []
    for item in todo:
        result = compare_unit(item)
        results.append(result)
        print(arm, item['unit'], result['readout'], result['compared_numeric_values'], result['above_tolerance'], flush=True)
    bound.cache_clear()
    if any(bound(Path(item['path'])) != item for item in (*implementation, method)):
        raise ValueError('The research comparison code or method changed during a readout')
    report = {'arm': arm, 'specification': bound(spec_path), 'method': method,
              'implementation': implementation[0], 'supporting_readers': implementation[1:], 'units': results}
    write_new(output, report)
    return report


if __name__ == '__main__':
    from argparse import ArgumentParser
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('specification', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    compare_arm(args.specification.absolute(), args.output.absolute())
