"""Read the archived numeric differences with an independent, timing-only exclusion."""

from collections import Counter, defaultdict
from decimal import Decimal, localcontext
import gzip
import json
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SSD = ROOT.parent
Q = ROOT / 'discovery_deviation_20261120/new_queue'
TOOLS = HERE
sys.path.insert(0, str(TOOLS))
import value_compare_20261116 as values


CLOCK_KEYS = {
    'seconds', 'elapsed_s', 'elapsed_seconds', 'runtime_s', 'runtime_seconds', 'wall_seconds', 'time_seconds',
    'run_seconds', 'compute_seconds', 'solve_seconds', 'solver_seconds', 'additional_seconds',
    'predicted_evaluation_seconds', 'estimated_evaluation_seconds', 'estimated_seconds', 'evaluation_seconds',
    'development_seconds', 'evaluation_compute_seconds', 'evaluation_unit_seconds', 'stage_seconds',
    'mean_unit_seconds', 'unit_seconds', 'trace_seconds', 'solve_scene_seconds', 'benchmark_seconds',
    'elapsed_before_freeze_seconds', 'elapsed_to_aggregation', 'complete_unit_table_seconds', 'pilot_seconds',
    'tuning_seconds', 'expected_seconds', 'pilot_seconds_per_unit', 'unit_runtime_seconds',
    'seconds_per_deployment_by_family', 'seconds_this_invocation', 'wall_time_seconds',
    'aggregation_seconds', 'evaluation_wall_seconds',
    'unix_time', 'time_unix', 'start_unix', 'end_unix', 'frozen_unix', 'frozen_at_unix', 'finished_unix',
    'frozen_unix_time', 'start_epoch', 'end_epoch', 'started_unix', 'elapsed_wall_seconds',
}
TIME_SUMMARY = {'mean', 'median', 'ci', 'ci95', 'low', 'high', 'p95', 'min', 'max', 'std', 'se', 'total'}
TIME_CONTEXT = {'timing', 'timings', 'runtime', 'development_timing', 'evaluation_timing'}
CONTEXT_CLOCKS = {'start', 'end', 'started', 'finished', 'evaluation', 'development', 'aggregation', 'diagnostics', 'pilot'}
EXACT_TIME_FIELDS = {
    ('U', 'sk_T3-05'): {('scratch/evaluation/completed.json', '/finished')},
    ('U', 'sk_T3-A10'): {('scratch/evaluation_timing.json', '/start'), ('scratch/evaluation_timing.json', '/end')},
}
WRITER_PROOFS = {
    'sk_T3-08': Q / 'U_sk_T3-08_TIMING_WRITER_SUPPLEMENT_20261121.json',
    'sk_T3-A10': Q / 'u_t3a10_regenerated_closure_supplement_01/SUPPLEMENT.json',
    'sk_T5-01': Q / 'U_T5-01_V2_FROZEN_SCENES_AND_OUTCOMES_20261123.json',
    'sk_T7-06': Q / 'U_T7-06_SHELL_02_AGGREGATE_PROTOCOL_AND_PHASE_B_PINS_20261123.json',
    'sk_T7-A10': Q / 'U_T7-A10_FULL_EVALUATION_AND_OUTCOME_SUPPLEMENT_20261122.json',
}
SUPPLEMENTAL = {
    'sk_T3-08': Q / 'U_sk_T3-08_SEMANTIC_TIMING_REVIEW_20261121.json',
    'sk_T3-A10': Q / 'U_sk_T3-A10_SEMANTIC_TIMING_REVIEW_20261122.json',
    'sk_T6-09': Q / 'U_sk_T6-09_TIMING_AND_AUTHOR_REPORTING_20261122.json',
    'sk_T1-10': Q / 'U_T1-10_REGISTERED_OUTCOMES_AND_PDF_PIXEL_EVIDENCE_20261123.json',
}
DATA = values.SUPPORTED
NUMERIC_LABELS = {'identical', 'within_tolerance', 'differs', 'required_result_file_not_regenerated', 'not_reexecutable', 'undecided'}


def ref(path):
    path = Path(path)
    if not path.is_relative_to(SSD) or path.resolve(strict=True) != path or not path.is_file():
        raise ValueError(f'Unbound SSD evidence {path}')
    return values._reference(path)


def check(reference):
    path = Path(reference['path'])
    actual = ref(path)
    if actual['sha256'] != reference['sha256'] or ('bytes' in reference and actual['bytes'] != reference['bytes']):
        raise ValueError(f'Changed evidence {path}')
    return path


def read(path):
    return json.loads(Path(path).read_bytes())


def verified(reference):
    return read(check(reference))


def pointer(field):
    return re.sub(r'/\d+(?=/|$)', '/[*]', field)


def clock_key(subject, file, field):
    if (file, field) in EXACT_TIME_FIELDS.get(subject, set()):
        return field.rsplit('/', 1)[-1]
    parts = [p for p in field.strip('/').replace('~1', '/').split('/') if p and p != '[*]' and not p.isdecimal()]
    if not parts:
        return None
    last = parts[-1]
    if last in {'n', 'count', 'denominator', 'independent_blocks', 'comparison_count', 'attempted', 'units'}:
        return None
    for i, part in enumerate(parts):
        if part == 'stage_seconds' and subject == ('U', 'sk_T5-A20'):
            return part
        if (part in CLOCK_KEYS or part.endswith('.seconds')) and all(t in TIME_SUMMARY | CONTEXT_CLOCKS | {'value'} for t in parts[i + 1:]):
            return part
    if last in CONTEXT_CLOCKS and (set(parts) & TIME_CONTEXT or ('timing' in Path(file).stem and last in {'start', 'end'})):
        return last
    return None


def amended_equal(left, right):
    if values.numeric._same_nonfinite(left, right):
        return True
    if not left.is_finite() or not right.is_finite():
        return False
    cutoff = Decimal('1e-12')
    if left.copy_abs() < cutoff and right.copy_abs() < cutoff:
        return (left - right).copy_abs() <= cutoff
    return values.readings._numeric_equal(left, right)


class NumericDifferences:
    def __init__(self, subject):
        self.subject = subject
        self.file_rows = Counter()
        self.timing = defaultdict(Counter)
        self.other = defaultdict(Counter)
        self.clock_tokens = set()
        self.restored_legacy_terms = defaultdict(Counter)
        self.samples = {}
        self.nonnumeric = Counter()

    def consume(self, row):
        file = row['file']
        self.file_rows[file] += 1
        if row['kind'] != 'scalar':
            self.nonnumeric[row['kind']] += 1
            return
        field = pointer(row['field'])
        pair = row['saved'], row['regenerated']
        if any(word in field.lower() for word in ('hash', 'sha256')) and all(v['type'] in {'string', 'missing'} for v in pair):
            self.nonnumeric['text_or_digest'] += 1
            return
        left, right = map(values.old_values.numeric_value, pair)
        if left is None and right is None:
            self.nonnumeric['text_or_other_scalar'] += 1
            return
        if left is not None and right is not None and (left == right or values.numeric._same_nonfinite(left, right)):
            return
        token = clock_key(self.subject, file, field)
        optional_clock = all(number is not None or value['type'] == 'missing' for number, value in zip((left, right), pair))
        if token and optional_clock:
            self.timing[field]['count'] += 1
            self.clock_tokens.add(token)
            return
        item = self.other[field]
        item['count'] += 1
        missing = left is None or right is None
        if missing:
            item['one_sided_or_type_change'] += 1
        else:
            with localcontext() as context:
                context.prec = 80
                item['above_amended_tolerance'] += not amended_equal(left, right)
        if field not in self.samples:
            self.samples[field] = {'file': file, 'field': row['field'], 'old': pair[0], 'new': pair[1]}
        if row.get('metadata') is True:
            for term in row.get('metadata_terms') or ['legacy_metadata']:
                self.restored_legacy_terms[field][term] += 1

    def detail(self):
        return {field: {'sample': self.samples[field], **totals,
                        'legacy_exclusion_tags_rechecked': dict(self.restored_legacy_terms[field])}
                for field, totals in sorted(self.other.items(), key=lambda x: (-x[1]['count'], x[0]))}


def compare_file_differences(relative, old, new, consume, expected_rows=None):
    original, replay = check(old), check(new)
    suffix = Path(relative).suffix.lower()
    emitted = 0

    def count(row):
        nonlocal emitted
        emitted += 1
        consume(row)

    record = values.Measurements(relative, count)
    if original.stat().st_size == 0 or replay.stat().st_size == 0:
        raise ValueError(f'Empty structured comparison {relative}')
    if suffix == '.json':
        if max(old['bytes'], new['bytes']) <= values.EAGER_LIMIT:
            values._walk_json(values._load_json(original.read_bytes()), values._load_json(replay.read_bytes()), (), record)
        else:
            values._json_files(original, replay, record)
    elif suffix == '.jsonl':
        values._json_lines(original, replay, record)
    else:
        values.old_values.compare_values(original, replay, suffix, (old, new), record, HERE / 'closure_comparison_work')
    if expected_rows is not None and emitted != expected_rows:
        raise ValueError(f'Full archived difference count differs for {relative}: {emitted} != {expected_rows}')
    return emitted


def stream_receipt(independent):
    return independent.get('differences') or independent.get('difference_samples')


def clock_source_evidence(row, tokens):
    source = Path(row['source'])
    paths = sorted((*source.glob('*.py'), *(source / 'sim').rglob('*.py'), *(source / 'src').rglob('*.py'),
                    *(source / 'code').rglob('*.py')))
    matches = []
    pending = set(tokens)
    for path in paths:
        if not pending or not path.is_file() or path.is_symlink() or path.stat().st_size > 512_000:
            continue
        snippets = []
        for line_number, line in enumerate(path.read_text(errors='replace').splitlines(), start=1):
            if not ('time.' in line or 'perf_counter' in line or 'elapsed' in line or 'seconds' in line or 'epoch' in line):
                continue
            keys = {token for token in pending if re.search(r'(?<![\w])' + re.escape(token) + r'(?![\w])', line)}
            if keys:
                snippets.append({'line': line_number, 'fields': sorted(keys), 'source_text': line.strip()[:1200]})
                pending -= keys
        if snippets:
            matches.append({'source': ref(path), 'producer_excerpts': snippets})
    return matches, sorted(pending)


def audit_numeric(row, *, fresh=None):
    selected = fresh or row
    subject = row['arm'], row['unit']
    category = selected['table1']['category']
    if category not in NUMERIC_LABELS:
        raise ValueError(f'Unexpected manuscript category for {subject}: {category}')
    native_basis = selected.get('independent_source')
    result = {'value': category, 'reason': selected['table1'].get('reason'), 'evidence': [selected['unit_receipt']],
              'timing_fields': {}, 'non_timing_fields': {}, 'coverage': False}
    if not native_basis:
        return result
    binding = verified(native_basis)['pre_amendment']
    independent = verified(binding)
    result['evidence'].extend([native_basis, binding])
    if subject == ('U', 'sk_T3-A10') and not fresh:
        proof = WRITER_PROOFS[subject[1]]
        document = read(proof)
        if (document['subject'] != {'arm': 'U', 'unit': 'sk_T3-A10'} or document['science_commands_dispatched'] != 0
                or document['post_compare_verification']['compared_count'] != row['closure_file_count']):
            raise ValueError('Unexpected historical comparison')
        binding = document['independent_comparison']
        independent = verified(binding)
        result['evidence'].extend([ref(proof), binding])
    gaps = independent.get('comparison_gaps') or []
    missing = independent.get('missing_or_not_regenerated') or []
    stream = stream_receipt(independent)
    if not stream or category in {'required_result_file_not_regenerated', 'not_reexecutable'} and subject != ('U', 'sk_T7-06'):
        return {**result, 'gaps': gaps, 'missing': missing, 'reason': result['reason'] or 'A complete paired reading was not established.'}
    result['evidence'].append(stream)
    diffs = NumericDifferences(subject)
    files = independent['file_comparisons']
    with check(files).open('rb') as source:
        file_rows = {item['path']: item for item in map(json.loads, source)}
    result['evidence'].append(files)
    truncated = {name for name, item in file_rows.items()
                 if item.get('one_pass_difference_summary', {}).get('difference_rows_omitted_from_storage', 0)}
    read_rows = 0
    with gzip.open(check(stream), 'rb') as source:
        for line in source:
            item = json.loads(line)
            read_rows += 1
            if item['file'] not in truncated:
                diffs.consume(item)
    expected_samples = independent.get('difference_stream', {}).get('sampled_rows', independent.get('observed_counts', {}).get('emitted_difference_rows'))
    if expected_samples is not None and read_rows != expected_samples:
        raise ValueError(f'Archived stream row count mismatch for {subject}: {read_rows} != {expected_samples}')
    reviewed = []
    for name in sorted(truncated):
        item = file_rows[name]
        count = compare_file_differences(name, item['saved'], item['regenerated'], diffs.consume,
                                         item['one_pass_difference_summary']['difference_rows'])
        reviewed.append({'file': name, 'count': count, 'original': item['saved'], 'regenerated': item['regenerated']})
    remaining_gaps = []
    proof = gap_proof(subject, selected, gaps, file_rows)
    if proof:
        result['evidence'].extend(proof['evidence'])
    for gap in gaps:
        name = gap['path']
        if proof and name in proof['paths']:
            item = file_rows[name]
            count = compare_file_differences(name, item['saved'], item['regenerated'], diffs.consume)
            reviewed.append({'file': name, 'count': count, 'original': item['saved'], 'regenerated': item['regenerated'], 'writer_proof': proof['evidence']})
        else:
            remaining_gaps.append(gap)
    if subject[0] == 'U' and subject[1] in SUPPLEMENTAL:
        result['evidence'].append(ref(SUPPLEMENTAL[subject[1]]))
    clocks, unmapped_tokens = clock_source_evidence(row, diffs.clock_tokens)
    count = sum(v['count'] for v in diffs.other.values())
    over = sum(v['above_amended_tolerance'] for v in diffs.other.values())
    type_gaps = sum(v['one_sided_or_type_change'] for v in diffs.other.values())
    timings = sum(v['count'] for v in diffs.timing.values())
    complete = bool(independent['numeric_evidence_observed']) and not remaining_gaps and not missing
    if count and (over or type_gaps):
        choice, detail = 'differs', f'Verified {count:,} changes of non-timing values, {over:,} beyond the tolerance, {type_gaps:,} without a counterpart.'
    elif complete and count:
        choice, detail = 'within_tolerance', f'All {count:,} changes of non-timing values lie within the original tolerance.'
    elif complete:
        choice, detail = 'identical', f'The pairing is complete. All {timings:,} numeric differences are measured run times, estimated run times or timestamps.' if timings else 'The pairing is complete and no numeric difference was found.'
    else:
        choice, detail = 'undecided', f'Checked {timings:,} timing values; {len(remaining_gaps):,} comparison gaps and {len(missing):,} missing files remain, or there is no comparable value.'
    return {**result, 'value': choice, 'reason': detail, 'coverage': complete,
            'original_published_category_for_selected_attempt': category,
            'timing_fields': dict(sorted(diffs.timing.items())), 'timing_value_count': timings,
            'non_timing_fields': diffs.detail(), 'non_timing_value_count': count,
            'non_timing_overtolerance_count': over, 'non_timing_type_gaps': type_gaps,
            'nonnumeric_records': dict(diffs.nonnumeric), 'missing': missing, 'gaps': remaining_gaps,
            'clock_source_excerpts': clocks, 'clock_tokens_without_direct_line_match': unmapped_tokens,
            'source_file_rechecks': reviewed, 'old_sample_row_count': read_rows}


def gap_proof(subject, row, gaps, files):
    """Accept only explicitly selected earlier original-to-replay writer evidence."""
    if subject[0] != 'U' or not gaps or subject[1] not in WRITER_PROOFS:
        return None
    unit = subject[1]
    proof_path = WRITER_PROOFS[unit]
    document = read(proof_path)
    crossed = {x['path'] for x in gaps if x['reason'] == 'Retained registered input changed'}
    if unit == 'sk_T3-08':
        approved = {'scratch/development_timing.json', 'scratch/evaluation_timing.json'}
    elif unit == 'sk_T5-01':
        approved = {x for x in crossed if re.fullmatch(r'scratch/evaluation_v2/scene_\d+\.json', x)}
        if document['distinct_event_path_counts']['5/v29_successful_writes']['scene'] != len(approved) or len(approved) != 320:
            raise ValueError('Historical T5-01 scene writer evidence count differs')
    elif unit == 'sk_T7-A10':
        approved = {'scratch/evaluation/timing.json'}
    elif unit == 'sk_T7-06':
        approved = {'scratch/development_timing.json', 'scratch/evaluation_timing.json'}
        return {'paths': crossed & approved, 'evidence': [ref(proof_path), *t706_timing_trace(row, crossed & approved, files)]}
    else:
        return None
    if (document.get('arm'), document.get('unit')) != subject:
        raise ValueError('Historical writer evidence belongs to another study')
    return {'paths': crossed & approved, 'evidence': [ref(proof_path)]}


def t706_timing_trace(row, paths, file_rows):
    work = Path(row['fresh_working_copy'])
    recorded = {
        'scratch/development_timing.json': ('04_opens/52620.jsonl.gz', 48820),
        'scratch/evaluation_timing.json': ('07_opens/57270.jsonl.gz', 24660),
    }
    evidence = []
    for relative in sorted(paths):
        file, index = recorded[relative]
        log = work / '.audit_logs/runtime_v29_894f26ad495a' / file
        trace_reference = ref(log)
        with gzip.open(log, 'rb') as stream:
            event = next(json.loads(line) for number, line in enumerate(stream, 1) if number == index)
        actual = Path(file_rows[relative]['regenerated']['path'])
        if Path(event['path']) != actual or event.get('success') is not True or event.get('write_capable') is not True:
            raise ValueError('Retained plot-audit timing file was not verified as newly written')
        evidence.append({**trace_reference, 'line': index})
    return evidence
