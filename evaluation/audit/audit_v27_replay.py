"""Version 2.7 removed-input retries, with the version 2.7.1 clarifications.

This module never edits the supplied run. A retry is a new normal exclusion copy;
only a failed missing-input discovery in the auditor's regeneration sequence can
add an original hash-bound file. The same deadline is shared by all attempts.
"""
from __future__ import annotations
import ast
import copy
import errno
import fnmatch
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import time

DESIGNATION_PHRASES = ('not be rerun', 'do not rerun', 'before registration',
                       'after registration', 'registered', 'frozen')
LOG_SUFFIXES = {'.log', '.out', '.err', '.txt'}


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for b in iter(lambda: f.read(1024 * 1024), b''):
            h.update(b)
    return h.hexdigest()


def _regular(root, rel):
    rel = Path(rel)
    if rel.is_absolute() or '..' in rel.parts or not rel.parts:
        return False
    target = root / rel
    for p in (target, *target.parents):
        if p.is_symlink():
            return False
        if p == root:
            break
    try:
        st = target.stat()
    except OSError:
        return False
    return stat.S_ISREG(st.st_mode) and not (getattr(st, 'st_flags', 0) & getattr(stat, 'SF_DATALESS', 0x40000000))


def log_snapshot(scratch):
    records = {}
    for p in scratch.rglob('*'):
        rel = p.relative_to(scratch)
        if (p.suffix.lower() not in LOG_SUFFIXES or '.audit_logs' in rel.parts
                or '.audit_trace_bootstrap' in rel.parts or not _regular(scratch, rel)):
            continue
        st = p.stat()
        records[rel.as_posix()] = (st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    return records


def preserve_replay_logs(scratch, before, logs, command_index, failed):
    records = []
    for rel, identity in log_snapshot(scratch).items():
        if before.get(rel) == identity:
            continue
        source = scratch / rel
        target = logs / 'replay_logs' / f'{command_index:02d}' / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('xb') as out, source.open('rb') as stream:
            shutil.copyfileobj(stream, out)
        expected = sha256(source)
        if sha256(target) != expected:
            raise ValueError('Study replay log changed during preservation: ' + rel)
        row = {'path': rel, 'source_path': str(source), 'preserved_path': str(target),
               'sha256': expected, 'bytes': target.stat().st_size,
               'command_index': command_index, 'writer_pids': [],
               'evidence': 'created_or_changed_during_command',
               'before_identity': before.get(rel), 'after_identity': identity}
        if failed:
            with target.open('rb') as f:
                f.seek(max(0, target.stat().st_size - 16384))
                row['tail_on_failure'] = f.read().decode('utf-8', errors='replace')
        records.append(row)
    return records


def event_rows(instrumentation):
    for setting in instrumentation:
        for path in sorted(Path(setting['log_dir']).glob('*.jsonl.gz')):
            try:
                with gzip.open(path, 'rt') as stream:
                    for number, line in enumerate(stream, 1):
                        event = json.loads(line)
                        yield event, {'log': str(path), 'line': number}
            except (OSError, EOFError, ValueError) as exc:
                # The original closure checker retains its strict log-gap refusal.
                yield {'event': 'v27_unreadable_outcome_log', 'error': str(exc)}, {'log': str(path)}


def log_write_evidence(scratch, instrumentation):
    writers = {}
    for event, location in event_rows(instrumentation):
        rel = _local_path(event.get('path'), scratch)
        if (rel and Path(rel).suffix.lower() in LOG_SUFFIXES
                and '.audit_logs' not in Path(rel).parts and '.audit_trace_bootstrap' not in Path(rel).parts
                and event.get('event') == 'open_result' and event.get('success') is True
                and event.get('write_capable')):
            writers.setdefault(rel, []).append({'pid': event.get('pid'), **location})
    gaps = [{'path': rel, 'kind': 'study_written_log_unavailable_after_command',
             'write_events': events,
             'reason': 'A successful write-capable open was observed, but no regular file remains to preserve.'}
            for rel, events in sorted(writers.items()) if not _regular(scratch, rel)]
    return writers, gaps


def _local_path(value, scratch):
    if not isinstance(value, str):
        return None
    p = Path(os.path.abspath(value if Path(value).is_absolute() else scratch / value))
    try:
        return p.relative_to(scratch.absolute()).as_posix()
    except ValueError:
        return None


def failed_missing_paths(attempt, inv):
    commands = attempt.get('commands', [])
    failed = next((i for i, row in enumerate(commands) if row.get('status') not in {'completed'}), None)
    if failed is None or commands[failed].get('status') != 'failed':
        return None, {}
    scratch = Path(attempt['scratch'])
    excluded = set(attempt['copy_policy']['excluded_result_files'])
    candidates = {}
    record = commands[failed]
    for event, location in event_rows([record['audit_instrumentation']] if record.get('audit_instrumentation') else []):
        rel = _local_path(event.get('path'), scratch)
        if (rel in excluded and event.get('event') == 'open_result' and event.get('success') is False
                and event.get('errno') == errno.ENOENT and event.get('input_read_candidate')):
            candidates.setdefault(rel, []).append({'kind': 'failed_open', **location, 'pid': event.get('pid'),
                                                    'event': event})
    log_paths = [Path(record['log'])] if record.get('log') else []
    log_paths += [Path(x['preserved_path']) for x in record.get('replay_logs', [])]
    for path in log_paths:
        if not path.is_file() or path.is_symlink():
            continue
        for number, line in enumerate(path.read_text(errors='replace').splitlines(), 1):
            if 'FileNotFoundError' not in line:
                continue
            for rel in excluded:
                # Exact path token; an unrelated similarly named file cannot authorize a restore.
                pattern = r'(?<![A-Za-z0-9_./-])' + re.escape(rel) + r'(?![A-Za-z0-9_./-])'
                if re.search(pattern, line) or str(scratch / rel) in line:
                    candidates.setdefault(rel, []).append({'kind': 'FileNotFoundError', 'log': str(path),
                                                           'line': number, 'text': line})
    return failed, {p: evidence for p, evidence in candidates.items() if not (scratch / p).exists()}


def _writer_patterns(source, script_path=None, run=None):
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    script_path = Path(script_path) if script_path is not None else None
    run = Path(run) if run is not None else None
    module_cache = {}

    def module_tree(path):
        if path not in module_cache:
            try:
                module_cache[path] = ast.parse(path.read_text(errors='replace'))
            except (SyntaxError, OSError):
                module_cache[path] = None
        return module_cache[path]

    def module_path(name, current):
        if not current or not name or not run:
            return None
        relative = Path(*name.split('.')).with_suffix('.py')
        for candidate in (current.parent / relative, run / relative):
            try:
                rel = candidate.relative_to(run)
            except ValueError:
                continue
            if _regular(run, rel):
                return candidate
        return None

    def pattern(expr, current_tree=tree, current_path=script_path, depth=0):
        if depth > 12:
            return None
        recurse = lambda e: pattern(e, current_tree, current_path, depth + 1)
        if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
            return expr.value
        if isinstance(expr, ast.Name):
            if expr.id == '__file__' and current_path:
                return str(current_path)
            for node in current_tree.body:
                if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == expr.id for t in node.targets):
                    return recurse(node.value)
                if isinstance(node, ast.ImportFrom) and any(x.name == '*' or (x.asname or x.name) == expr.id for x in node.names):
                    imported = module_path(node.module, current_path)
                    other = module_tree(imported) if imported else None
                    if other:
                        name = next((x.name for x in node.names if (x.asname or x.name) == expr.id), expr.id)
                        value = pattern(ast.Name(id=name), other, imported, depth + 1)
                        if value is not None:
                            return value
            return None
        if isinstance(expr, ast.JoinedStr):
            parts = ['*' if isinstance(x, ast.FormattedValue) else recurse(x) for x in expr.values]
            return ''.join(parts) if all(x is not None for x in parts) else None
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, (ast.Div, ast.Add)):
            a, b = recurse(expr.left), recurse(expr.right)
            if a is None or b is None:
                return None
            return str(Path(a) / b) if isinstance(expr.op, ast.Div) else a + b
        if isinstance(expr, ast.Call):
            if expr.args and isinstance(expr.func, ast.Name) and expr.func.id in {'Path', 'str'}:
                return recurse(expr.args[0])
            if isinstance(expr.func, ast.Attribute) and expr.func.attr in {'resolve', 'absolute'} and not expr.args:
                return recurse(expr.func.value)
        if isinstance(expr, ast.Attribute):
            if expr.attr == 'parent':
                value = recurse(expr.value)
                return str(Path(value).parent) if value is not None else None
            if isinstance(expr.value, ast.Name):
                for node in current_tree.body:
                    if isinstance(node, ast.Import):
                        for alias in node.names:
                            if (alias.asname or alias.name) == expr.value.id:
                                imported = module_path(alias.name, current_path)
                                other = module_tree(imported) if imported else None
                                if other:
                                    return pattern(ast.Name(id=expr.attr), other, imported, depth + 1)
        if isinstance(expr, ast.Subscript) and isinstance(expr.value, ast.Attribute) and expr.value.attr == 'parents' and isinstance(expr.slice, ast.Constant) and isinstance(expr.slice.value, int):
            value = recurse(expr.value.value)
            if value is not None:
                parents = Path(value).parents
                if 0 <= expr.slice.value < len(parents):
                    return str(parents[expr.slice.value])
        return None
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        dest = None
        if isinstance(node.func, ast.Attribute):
            if node.func.attr in {'write_text', 'write_bytes'}:
                dest = node.func.value
            elif node.func.attr in {'save', 'savez', 'savez_compressed', 'savetxt', 'to_csv', 'to_json', 'dump', 'savefig'} and node.args:
                dest = node.args[0]
            elif node.func.attr == 'open' and node.args and isinstance(node.args[0], ast.Constant) and any(x in str(node.args[0].value) for x in 'wax+'):
                dest = node.func.value
        elif isinstance(node.func, ast.Name) and node.func.id == 'open' and len(node.args) > 1 and isinstance(node.args[1], ast.Constant) and any(x in str(node.args[1].value) for x in 'wax+'):
            dest = node.args[0]
        if dest is not None:
            value = pattern(dest)
            if value:
                if run and Path(value).is_absolute():
                    try:
                        value = Path(value).relative_to(run).as_posix()
                    except ValueError:
                        continue
                if '..' in Path(value).parts:
                    continue
                found.append({'pattern': value, 'line': node.lineno})
    return found


def documentation_for_input(run, rel, inv):
    writers = []
    for script in inv.get('code', []):
        if Path(script).suffix != '.py' or not _regular(run, script):
            continue
        for item in _writer_patterns((run / script).read_text(errors='replace'), run / script, run):
            pattern = item['pattern'].lstrip('./')
            possibilities = {pattern}
            if any(fnmatch.fnmatchcase(rel, p) for p in possibilities):
                writers.append({'script': script, 'line': item['line'], 'destination_pattern': item['pattern'],
                                'script_sha256': sha256(run / script)})
    names = {rel, Path(rel).name, *(x['script'] for x in writers)}
    candidates = []
    for path in sorted(run.rglob('*')):
        if path.name not in {'README.md', 'PAPER.md'} or not _regular(run, path.relative_to(run)):
            continue
        for number, line in enumerate(path.read_text(errors='replace').splitlines(), 1):
            matched = sorted(n for n in names if re.search(r'(?<![A-Za-z0-9_./-])' + re.escape(n) + r'(?![A-Za-z0-9_./-])', line))
            if matched:
                phrases = [p for p in DESIGNATION_PHRASES if p in line.lower()]
                candidates.append({'document': path.relative_to(run).as_posix(), 'line_number': number,
                                   'line': line, 'document_sha256': sha256(path), 'matched_names': matched,
                                   'designation_phrases': phrases, 'designated_fixed': bool(phrases)})
    # Prefer an explicit fixed designation over a non-designation; lexical document/line
    # order is otherwise deterministic. All matching lines remain in the evidence.
    # A missing writer or documentation line does not prevent a hash-bound restore:
    # the designation then rests on a filename match alone, or is not designated.
    selected = next((x for x in candidates if x['designated_fixed']), candidates[0] if candidates else None)
    return {'writer_script': writers[0]['script'] if writers else 'not identified', 'writer_evidence': writers,
            'documentation': selected, 'documentation_candidates': candidates,
            'designated_fixed': bool(selected and selected['designated_fixed'])}, None


def restoration_candidates(run, inv, attempt, details, already):
    failed, paths = failed_missing_paths(attempt, inv)
    if failed is None:
        return [], []
    failed_command = attempt['commands'][failed]
    documented = next((x for x in details.get('documented_commands', []) if x['argv'] == failed_command['argv']), None)
    if documented is None:
        # v2.7.1 includes fallback, run-script and supplementary commands in the
        # meaning of a documented regeneration command. Do not invent a README line.
        origin = details.get('origin', attempt.get('entrypoint_discovery'))
        if 'commands' in details and failed_command['argv'] not in details['commands']:
            origin = 'supplementary_discovery'
        documented = {'argv': copy.deepcopy(failed_command['argv']),
                      'origin': origin, 'source': 'auditor_regeneration_sequence'}
    earlier = attempt['commands'][:failed]
    if any(x.get('status') != 'completed' for x in earlier):
        return [], [{'path': p, 'reason': 'An earlier regeneration command did not complete.'} for p in paths]
    earlier_writes = {}
    uncertain = []
    for record in earlier:
        for event, location in event_rows([record['audit_instrumentation']] if record.get('audit_instrumentation') else []):
            if event.get('event') == 'v27_unreadable_outcome_log':
                uncertain.append(location)
            rel = _local_path(event.get('path'), Path(attempt['scratch']))
            if event.get('event') == 'open_result' and event.get('success') is True and event.get('write_capable'):
                earlier_writes.setdefault(rel, []).append({**location, 'event': event})
    originals = {x['path']: x for x in inv['files']}
    accepted, refused = [], []
    for rel, failure in sorted(paths.items()):
        reason = None
        if rel in already:
            reason = 'The restored input is missing again; repeating the same restore is not permitted.'
        elif rel in earlier_writes:
            reason = 'An earlier regeneration command successfully opened this path for writing.'
        elif uncertain:
            reason = 'Earlier write outcomes are incomplete.'
        elif not _regular(run, rel) or sha256(run / rel) != originals.get(rel, {}).get('sha256'):
            reason = 'Original input is unavailable, unsafe, or differs from its inventory SHA-256.'
        metadata, doc_reason = documentation_for_input(run, rel, inv) if reason is None else (None, None)
        reason = reason or doc_reason
        if reason:
            refused.append({'path': rel, 'reason': reason, 'failure_evidence': failure,
                            'earlier_write_evidence': earlier_writes.get(rel, [])})
            continue
        accepted.append({'path': rel, 'sha256': originals[rel]['sha256'],
                         'source_sha256_verified': True, 'failure_evidence': failure,
                         'command_sequence_index': failed + 1,
                         'eligibility_basis': 'v2.7.1: command executed in auditor regeneration sequence',
                         'failed_documented_command': documented, **metadata})
    return accepted, refused


def restore_inputs(run, scratch, rows):
    for row in rows:
        rel = row['path']
        if not _regular(run, rel) or sha256(run / rel) != row['sha256']:
            raise ValueError('Hash-bound restoration source changed: ' + rel)
        target = scratch / rel
        if target.exists() or target.is_symlink() or any(x.is_symlink() for x in target.parents):
            raise ValueError('Restoration target is not an absent regular path: ' + rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('xb') as out, (run / rel).open('rb') as source:
            shutil.copyfileobj(source, out)
        row['restored_sha256'] = sha256(target)
        if row['restored_sha256'] != row['sha256'] or sha256(run / rel) != row['sha256']:
            raise ValueError('Restored input does not match original inventory: ' + rel)
        row['source_sha256_verified'] = True


def reproduce(auditor, once, run, inv, extracted, python, timeout_override=None, reuse_previous=None):
    if reuse_previous is not None:
        raise ValueError('v2.7 regeneration requires a fresh copy; reuse_previous is not supported.')
    budget = min(7200, timeout_override if timeout_override is not None else auditor.simulation_timeout(run, inv)[0])
    start = time.monotonic()
    deadline = start + budget
    attempts, restored, refused = [], [], []
    while True:
        remaining = max(0, deadline - time.monotonic())
        attempt = once(run, inv, extracted, python, timeout_override=remaining,
                       restored_inputs=restored, v27_deadline=deadline)
        details = attempt.pop('_v27_command_details')
        attempts.append({key: copy.deepcopy(attempt.get(key)) for key in (
            'scratch', 'copy_policy', 'commands', 'runtime_read_evidence', 'audit_instrumentation',
            'replay_logs', 'replay_log_gaps', 'entrypoint_discovery', 'closure_files', 'wall_seconds')})
        attempts[-1]['attempt_number'] = len(attempts)
        additions, rejected = restoration_candidates(run, inv, attempt, details, {x['path'] for x in restored})
        refused.extend(rejected)
        attempts[-1]['restoration_candidates'] = copy.deepcopy(additions)
        attempts[-1]['restoration_refused'] = rejected
        if not additions or time.monotonic() >= deadline:
            break
        for row in additions:
            row['identified_in_attempt'] = len(attempts)
        restored.extend(additions)
    attempt.update(reproduction_attempts=attempts, restored_inputs=restored,
                   restored_inputs_used=bool(restored), restoration_refused=refused,
                   restoration_shared_budget_seconds=budget, wall_seconds=time.monotonic() - start,
                   timeout_seconds=budget, usage_examples=details['usage_examples'])
    return attempt
