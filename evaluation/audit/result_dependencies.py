"""Reported-result file closure, with runtime evidence required by default."""
from __future__ import annotations

from collections import defaultdict
import ast
import hashlib
import gzip
import json
import os
from pathlib import Path
import re
import zlib

BOUNDARY_NAMES = {'protocol.json', 'registration_receipt.json', 'registration_request.json',
                  'manifest.json', 'dependencies.json', 'environment.json', 'STYLE.md'}
IMAGE_EXTENSIONS = ('.pdf', '.png', '.jpg', '.jpeg', '.eps', '.svg')
DATA_EXTENSIONS = {'.json', '.csv', '.tsv', '.npy', '.npz', '.mat', '.pkl', '.pickle', '.h5', '.hdf5', '.parquet', '.log', '.txt'}
# User-authorized environment boundary. Pin both the helper and its actual
# Matplotlib caller; an arbitrary Lua program or scientific lookup is not waived.
FONT_LOOKUP_LUA_SHA256 = '45dc986819c12f2dcdb01e5cd91e451ab2aef95f9605c6629b6e0d5a296c4dfc'
FONT_LOOKUP_DVIREAD_SHA256 = '75c8f86fa48bbce1f526e71521da12439d13ca78297ebf934fe592e52814bb89'
BOUNDARY_NAMES.update({stem + suffix for stem in ('config', 'configuration', 'settings', 'parameters', 'params')
                       for suffix in ('.json', '.toml', '.yaml', '.yml')})


def _unsafe_path(path):
    path = Path(os.path.abspath(path))
    return next((str(p) for p in (path, *path.parents) if p.is_symlink()), None)


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def local_path(run, value):
    """Lexical containment plus symlink rejection, without opening link targets."""
    if _unsafe_path(run):
        return None, 'Run root traverses a symlink.'
    path = Path(os.path.abspath(os.path.join(str(run), os.fspath(value))))
    try:
        rel = path.relative_to(run)
    except ValueError:
        return None, 'Path escapes the run.'
    for i in range(1, len(rel.parts) + 1):
        if (run / Path(*rel.parts[:i])).is_symlink():
            return None, 'Path traverses a symlink.'
    return rel.as_posix(), None


def _group(text, start):
    if start >= len(text) or text[start] != '{':
        return None
    depth = 0
    for i in range(start, len(text)):
        if text[i] in '{}' and (i == 0 or text[i - 1] != '\\'):
            depth += 1 if text[i] == '{' else -1
            if not depth:
                return text[start + 1:i], i + 1
    return None


def paper_graphics(run):
    """Resolve actually invoked simple TeX inputs/macros/graphicspath; gaps explicit."""
    run = Path(run).absolute()
    definitions, graph, inputs, gaps = {}, [], [], []
    active = set()
    graphics_search = []
    parameterized = set()

    def expand(value):
        for _ in range(40):
            changed = False
            def replace(match):
                nonlocal changed
                name = match.group(1)
                if name in definitions:
                    changed = True
                    return definitions[name]
                return match.group(0)
            new = re.sub(r'\\([A-Za-z@]+)\b(?:\{\})?', replace, value)
            if not changed or new == value:
                return new
            value = new
        gaps.append({'kind': 'tex_macro_cycle', 'value': value})
        return value

    def read(rel, search=()):
        safe, error = local_path(run, rel)
        if error or not (run / safe).is_file():
            gaps.append({'kind': 'tex_input_unavailable', 'path': str(rel), 'reason': error or 'Missing input.'})
            return
        if safe in active:
            gaps.append({'kind': 'tex_input_cycle', 'path': safe})
            return
        active.add(safe)
        inputs.append({'path': safe, 'sha256': digest(run / safe)})
        text = re.sub(r'(?<!\\)%[^\n]*', '', (run / safe).read_text(errors='replace'))
        process(text, safe, 0)
        if re.search(r'\\(?:if(?:false|true|defined|x|num|dim|case)|IfFileExists|includeonly)\b', text):
            gaps.append({'kind': 'tex_conditionals_need_actual_compile_evidence', 'tex': safe})
        active.remove(safe)

    def process(text, safe, depth):
        if depth > 40:
            gaps.append({'kind': 'tex_invoked_macro_cycle', 'tex': safe})
            return
        token = re.compile(r'\\([A-Za-z@]+)\b')
        cursor = 0
        while True:
            match = token.search(text, cursor)
            if not match:
                break
            name = match.group(1)
            pos = match.end()
            while pos < len(text) and text[pos].isspace():
                pos += 1
            if name in {'newcommand', 'renewcommand', 'providecommand', 'DeclareRobustCommand', 'def', 'gdef', 'edef', 'xdef'}:
                if pos < len(text) and text[pos] == '*':
                    pos += 1
                    while pos < len(text) and text[pos].isspace(): pos += 1
                if name in {'def', 'gdef', 'edef', 'xdef'}:
                    macro = re.match(r'\\([A-Za-z@]+)', text[pos:])
                    if not macro:
                        cursor = pos + 1
                        continue
                    macro_name = macro.group(1); pos += macro.end()
                else:
                    header = _group(text, pos)
                    if not header:
                        macro = re.match(r'\\([A-Za-z@]+)', text[pos:])
                        if not macro:
                            gaps.append({'kind': 'tex_macro_definition_unparsed', 'tex': safe, 'command': name})
                            cursor = pos + 1
                            continue
                        header = (macro.group(), pos + macro.end())
                    macro_name = header[0].lstrip('\\'); pos = header[1]
                while pos < len(text) and text[pos].isspace():
                    pos += 1
                has_parameters = False
                while pos < len(text) and text[pos] == '[':
                    stop = text.find(']', pos + 1)
                    if stop < 0:
                        gaps.append({'kind': 'tex_macro_definition_unparsed', 'tex': safe, 'macro': macro_name})
                        return
                    has_parameters = has_parameters or text[pos + 1:stop].strip() != '0'
                    pos = stop + 1
                    while pos < len(text) and text[pos].isspace():
                        pos += 1
                while pos < len(text) and text[pos] == '#':
                    has_parameters = True; pos += 2
                    while pos < len(text) and text[pos].isspace():
                        pos += 1
                value = _group(text, pos)
                if value:
                    definitions[macro_name] = value[0]; cursor = value[1]
                    if has_parameters:
                        parameterized.add(macro_name)
                else:
                    cursor = pos + 1
                continue
            if name in definitions:
                body = definitions[name]
                # A macro invoked in prose may itself invoke a graphic/input.
                # Definitions alone never count as actual graphic references.
                if name in parameterized:
                    def contains_graphics(value, seen=()):
                        names = re.findall(r'\\([A-Za-z@]+)', value)
                        return any(n in {'includegraphics', 'input', 'include', 'graphicspath'} or
                                   n in definitions and n not in seen and contains_graphics(definitions[n], (*seen, n)) for n in names)
                    if contains_graphics(body):
                        gaps.append({'kind': 'invoked_graphics_macro_parameters_unresolved', 'tex': safe, 'macro': name})
                else:
                    process(body, safe, depth + 1)
                cursor = match.end()
                continue
            if name not in {'input', 'include', 'graphicspath', 'includegraphics'}:
                cursor = match.end()
                continue
            if name == 'includegraphics' and pos < len(text) and text[pos] == '*':
                pos += 1
                while pos < len(text) and text[pos].isspace():
                    pos += 1
            if name == 'includegraphics' and pos < len(text) and text[pos] == '[':
                stop = text.find(']', pos + 1)
                if stop < 0:
                    gaps.append({'kind': 'graphics_option_unparsed', 'tex': safe})
                    break
                pos = stop + 1
                while pos < len(text) and text[pos].isspace():
                    pos += 1
            argument = _group(text, pos)
            if not argument:
                gaps.append({'kind': 'tex_command_unparsed', 'tex': safe, 'command': name})
                cursor = pos + 1
                continue
            raw, cursor = argument
            value = expand(raw).strip()
            if '\\' in value:
                gaps.append({'kind': 'tex_path_macro_unresolved', 'tex': safe, 'command': name, 'argument': raw})
                continue
            if name in {'input', 'include'}:
                target = value if Path(value).suffix else value + '.tex'
                read(target)
            elif name == 'graphicspath':
                folders, index = [], 0
                while index < len(value):
                    while index < len(value) and value[index].isspace():
                        index += 1
                    part = _group(value, index)
                    if not part:
                        gaps.append({'kind': 'graphicspath_unparsed', 'tex': safe, 'argument': raw})
                        break
                    folders.append(part[0]); index = part[1]
                graphics_search[:] = folders
            else:
                candidates = []
                for folder in ('', *graphics_search):
                    base = Path(folder) / value
                    for extension in ('',) if base.suffix else IMAGE_EXTENSIONS:
                        candidate, reason = local_path(run, str(base) + extension)
                        if reason:
                            gaps.append({'kind': 'graphics_path_rejected', 'tex': safe, 'argument': value, 'reason': reason})
                        elif (run / candidate).is_file() and candidate not in candidates:
                            candidates.append(candidate)
                if len(candidates) != 1:
                    gaps.append({'kind': 'graphics_missing_or_ambiguous', 'tex': safe, 'argument': value, 'candidates': candidates})
                else:
                    graph.append({'path': candidates[0], 'tex': safe,
                                  'line': text.count('\n', 0, match.start()) + 1, 'argument': raw})
    read('main.tex')
    return {'paths': sorted({x['path'] for x in graph}), 'references': graph, 'inputs': inputs, 'gaps': gaps}


def _log_paths(evidence):
    paths, gaps = list(evidence.get('log_paths', [])), []
    for folder in evidence.get('log_dirs', []):
        directory = Path(folder)
        if _unsafe_path(directory) or not directory.is_dir():
            gaps.append({'kind': 'runtime_log_directory_unavailable', 'path': str(directory)})
        else:
            for p in sorted(directory.iterdir()):
                if not re.fullmatch(r'\d+\.jsonl(?:\.gz)?', p.name):
                    gaps.append({'kind': 'unexpected_runtime_log_entry', 'path': str(p)})
                elif p.is_file() and not _unsafe_path(p):
                    paths.append(str(p))
                else:
                    gaps.append({'kind': 'runtime_log_unavailable', 'path': str(p)})
    return sorted(set(paths)), gaps


def freeze_log_manifest(log_dirs, destination):
    """Bind all current PID logs after subprocesses finish; never overwrite."""
    paths, gaps = _log_paths({'log_dirs': list(map(str, log_dirs))})
    if gaps:
        raise ValueError(str(gaps))
    rows = [{'path': str(Path(p).absolute()), 'bytes': Path(p).stat().st_size,
             'sha256': digest(p)} for p in paths]
    target = Path(destination)
    if _unsafe_path(target):
        raise ValueError('Runtime manifest path traverses a symlink.')
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open('x') as stream:
        json.dump({'version': 1, 'files': rows}, stream, indent=2); stream.write('\n')
    return {'manifest': str(target.absolute()), 'manifest_sha256': digest(target), 'log_count': len(rows)}


def _source_read_sites(scratch, rows):
    direct, native = defaultdict(set), []
    calls = {'open', 'read_text', 'read_bytes', 'load', 'loadtxt', 'genfromtxt',
             'read_csv', 'read_json', 'read_pickle', 'read_parquet', 'File', 'memmap', 'fromfile', 'loadmat',
             'load_file', 'load_scene', 'load_mesh'}
    for rel, record in rows.items():
        if record.get('role') != 'code' or Path(rel).suffix != '.py':
            continue
        safe, error = local_path(scratch, rel)
        if error or not (scratch / safe).is_file():
            continue
        try:
            tree = ast.parse((scratch / safe).read_text(errors='replace'))
        except (OSError, SyntaxError):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id if isinstance(node.func, ast.Name) else ''
            if name in calls:
                direct[rel].update(range(node.lineno, (node.end_lineno or node.lineno) + 1))
            if name in {'load_file', 'load_scene', 'load_mesh', 'memmap', 'fromfile', 'File', 'loadmat', 'read_parquet'}:
                native.append({'kind': 'native_scientific_loader_requires_crosscheck', 'code': rel, 'line': node.lineno, 'call': name})
    return direct, native


def _direct_read(row, scratch, sites):
    for frame in row.get('study_frames', []):
        rel, error = local_path(scratch, frame.get('path', ''))
        if not error and frame.get('line') in sites.get(rel, set()):
            return True
    return False


def _python_argv(argv):
    rest = list(argv[1:])
    while rest and str(rest[0]).startswith('-'):
        flag = rest.pop(0)
        if flag == '-c':
            return ['-c', *rest[1:]]
        if flag == '-m':
            return None  # Module execution needs resolved module __main__ evidence.
        if flag in {'-X', '-W'} and rest:
            rest.pop(0)
    return rest or ['']


"""Strict proposed cache-miss interpretation; revision-only until approved application."""
import importlib.util
import importlib._bootstrap_external
import marshal
import sys


class CacheMissTracker:
    def __init__(self, run, scratch, inv, copy_policy, commands):
        self.run, self.scratch = Path(run), Path(scratch)
        self.rows = {r['path']: r for r in inv['files']}
        self.copy_policy = copy_policy
        self.starts, self.pending, self.counts, self.examples, self.sites = {}, {}, {}, {}, {}
        self.sources, self.lookup, self.initial = {}, {}, {}
        self.executables = {str(c['argv'][0]) for c in commands if c.get('audit_instrumentation') and c.get('argv')}
        self.loader = {
            'current_interpreter': sys.executable, 'cache_tag': sys.implementation.cache_tag,
            'loader': 'CPython importlib._bootstrap_external.SourceFileLoader',
            'get_code_bytecode_sha256': hashlib.sha256(marshal.dumps(importlib._bootstrap_external.SourceFileLoader.get_code.__code__)).hexdigest(),
            'source_path': importlib._bootstrap_external.__file__,
            'source_sha256': digest(importlib._bootstrap_external.__file__),
            'semantics': 'Bounded inference only: current hash-bound CPython get_code attempts cache get_data; OSError or invalid cache falls back to source get_data. Historical raw events have neither frozen-loader frames nor open return/success fields.',
            'supported_scope': 'Ordinary instrumented CPython, current cache tag/default optimization, nearest hash-bound study frame is a matching absolute/simple import, open_code mode/flags. Unrecognized/relative imports and explicit external library-loader frames remain unresolved. Hidden native customization cannot be disproved by these historical logs.'
        }
        for rel, record in self.rows.items():
            if not rel.endswith('.py') or record.get('role') == 'result' or rel.startswith(('.executor/', '.git/')):
                continue
            if not self._source_bound(rel):
                # Still register this source if safe/existing but hash differs so
                # a real attempted cache read receives an explicit failed gate.
                a, ae = local_path(self.run, rel); b, be = local_path(self.scratch, rel)
                if ae or be or not (self.run/a).is_file() or not (self.scratch/b).is_file():
                    continue
            try:
                ast.parse((self.run / rel).read_text())
                cache = importlib.util.cache_from_source(str(self.scratch / rel))
                cache_rel, cache_error = local_path(self.scratch, cache)
            except (SyntaxError, ValueError, OSError, UnicodeError):
                continue
            if cache_error:
                # Register a lexical local candidate without traversing its link,
                # but strict path gate below keeps it unresolved.
                cache_rel = Path(os.path.abspath(cache)).relative_to(self.scratch).as_posix()
            source_cache_rel, source_cache_error = local_path(self.run, cache_rel)
            fresh_cache_rel, fresh_cache_error = local_path(self.scratch, cache_rel)
            cache_paths_safe = not source_cache_error and not fresh_cache_error
            absent = cache_paths_safe and not (self.run/source_cache_rel).exists() and not (self.scratch/fresh_cache_rel).exists() and cache_rel not in self.rows
            copy_absent = isinstance(copy_policy, dict) and isinstance(copy_policy.get('copied_non_result_files'), list) and cache_rel not in copy_policy['copied_non_result_files']
            self.sources[cache_rel] = rel
            self.lookup[str(self.scratch / cache_rel)] = ('cache', cache_rel)
            self.lookup[str(self.scratch / rel)] = ('source', cache_rel)
            self.initial[cache_rel] = {
                'source_hash_matches_A1_and_fresh': self._source_bound(rel),
                'cache_paths_contained_without_symlinks': cache_paths_safe,
                'cache_absent_A1_source_fresh': bool(absent),
                'cache_absent_initial_copy_plan': copy_absent,
                'source_present_initial_copy_plan': isinstance(copy_policy, dict) and isinstance(copy_policy.get('copied_non_result_files'), list) and rel in copy_policy['copied_non_result_files'],
                'original_source_role': record.get('role'), 'source_sha256': record.get('sha256'), 'source_module': rel
            }
            self.counts[cache_rel] = {'read_attempts': 0, 'write_attempts': 0, 'valid_import_attempts': 0, 'same_pid_source_fallback_attempts': 0}

    def _source_bound(self, rel):
        record = self.rows.get(rel, {})
        a, ae = local_path(self.run, rel); b, be = local_path(self.scratch, rel)
        if ae or be or not rel.endswith('.py') or record.get('role') == 'result':
            return False
        try:
            return (self.run/a).is_file() and (self.scratch/b).is_file() and digest(self.run/a) == record.get('sha256') == digest(self.scratch/b)
        except OSError:
            return False

    def _import_site(self, event, cache):
        target = Path(self.sources[cache])
        # Borrowing an outer import frame would accept a manually opened cache
        # from an imported module. Only the closest actual study frame is used.
        frames = event.get('study_frames', [])
        if not frames:
            return []
        frame = frames[0]
        rel, error = local_path(self.scratch, frame.get('path', ''))
        if error or not self._source_bound(rel):
            return []
        key = (rel, frame.get('line'), cache)
        if key not in self.sites:
            valid = None
            try:
                source = (self.run/rel).read_text(); tree = ast.parse(source)
                lines = source.splitlines()
                for node in ast.walk(tree):
                    if not isinstance(node, (ast.Import, ast.ImportFrom)) or not node.lineno <= frame.get('line', -1) <= (node.end_lineno or node.lineno):
                        continue
                    # A same physical line can contain "import X; manual_open".
                    # Only an import statement with no executable prefix/suffix
                    # can support this bounded historical loader inference.
                    before = lines[node.lineno-1][:node.col_offset].strip()
                    after = lines[(node.end_lineno or node.lineno)-1][node.end_col_offset:].strip()
                    if before or (after and not after.startswith('#')):
                        continue
                    if isinstance(node, ast.ImportFrom) and node.level:
                        continue  # Unresolved relative imports remain gaps.
                    names = [a.name for a in node.names] if isinstance(node, ast.Import) else ([node.module] if node.module else []) + [(node.module + '.' if node.module else '') + a.name for a in node.names]
                    for name in names:
                        module = Path(name.replace('.', '/'))
                        absolute = target.as_posix() in {str(module)+'.py', (module/'__init__.py').as_posix()}
                        sibling = '.' not in name and target.parent == Path(rel).parent and target.stem == name
                        if absolute or sibling:
                            valid = {'caller': rel, 'line': frame['line'], 'source_expression': ast.get_source_segment(source, node),
                                     'caller_sha256': self.rows[rel]['sha256'], 'imported_source': target.as_posix(),
                                     'closest_study_frame': frame, 'pure_import_physical_line': True,
                                     'loader_identity': 'bounded source/open_code inference; frozen importlib frames were not recorded'}
                            break
            except (OSError, SyntaxError, UnicodeError):
                pass
            self.sites[key] = valid
        return [self.sites[key]] if self.sites[key] else []

    @staticmethod
    def _open_code_attempt(event):
        # Current recorded executor's io.open_code emits these values. They are
        # supporting evidence only: closest verified import + pairing is also mandatory.
        return event.get('mode') == 'r' and event.get('flags') == 16777216 and event.get('read_capable') and not event.get('write_capable') and event.get('nearest_library_frames') == []

    def consume(self, event):
        if event.get('event') == 'process_start':
            self.starts[event['pid']] = event
            return
        if event.get('event') == 'rename_attempt':
            found = self.lookup.get(event.get('destination'))
            if found and found[0] == 'cache':
                self.counts[found[1]]['write_attempts'] += 1
            return
        if event.get('event') != 'open_attempt':
            return
        found = self.lookup.get(event.get('path'))
        if not found:
            return
        kind, cache = found; counts = self.counts[cache]
        if kind == 'cache':
            if event.get('write_capable'):
                counts['write_attempts'] += 1
            if not event.get('input_read_candidate'):
                return
            counts['read_attempts'] += 1
            site = self._import_site(event, cache)
            start = self.starts.get(event['pid'], {})
            ordinary = start.get('origin') == 'sitecustomize' and start.get('hook_version') == 1 and start.get('executable') in self.executables and start.get('executable') == sys.executable
            if site and ordinary and self._open_code_attempt(event):
                counts['valid_import_attempts'] += 1
                self.pending[(event['pid'], cache)] = {'event': event, 'sites': site}
        elif event.get('input_read_candidate'):
            prior = self.pending.pop((event['pid'], cache), None)
            if prior and event.get('monotonic_ns', 0) > prior['event'].get('monotonic_ns', 0) and self._open_code_attempt(event):
                site = self._import_site(event, cache)
                if site and any(a == b for a in site for b in prior['sites']):
                    counts['same_pid_source_fallback_attempts'] += 1
                    if len(self.examples.setdefault(cache, [])) < 2:
                        self.examples[cache].append({'cache_attempt': prior['event'], 'source_fallback_attempt': event, 'verified_import_sites': site})

    def finish(self, runtime_gaps):
        records, accepted = [], []
        for cache, counts in self.counts.items():
            if not counts['read_attempts']:
                continue
            checks = dict(self.initial[cache]); source = self.sources[cache]
            a, ae = local_path(self.run, cache); b, be = local_path(self.scratch, cache)
            safe_absent = not ae and not be and not (self.run/a).exists() and not (self.scratch/b).exists()
            checks.update(cache_still_absent_source_fresh=bool(safe_absent), source_still_hash_bound=self._source_bound(source),
                          no_logged_cache_write=counts['write_attempts']==0,
                          all_attempts_legal_imports=counts['valid_import_attempts']==counts['read_attempts'],
                          all_attempts_have_same_pid_source_fallback=counts['same_pid_source_fallback_attempts']==counts['read_attempts'],
                          complete_runtime_evidence=not runtime_gaps)
            required = ['source_hash_matches_A1_and_fresh', 'cache_paths_contained_without_symlinks', 'cache_absent_A1_source_fresh',
                        'cache_absent_initial_copy_plan', 'source_present_initial_copy_plan', 'cache_still_absent_source_fresh', 'source_still_hash_bound', 'no_logged_cache_write',
                        'all_attempts_legal_imports', 'all_attempts_have_same_pid_source_fallback', 'complete_runtime_evidence']
            okay = all(checks[k] for k in required)
            if okay:
                accepted.append(cache)
            records.append({'path': cache, 'classification': 'cache_miss_attempt' if okay else 'unresolved_cache_input_attempt',
                            'accepted': okay, 'checks': checks, 'failed_checks': [k for k in required if not checks[k]],
                            'counts': counts, 'raw_event_examples': self.examples.get(cache, []), 'loader_evidence': self.loader,
                            'copy_policy_sha256': hashlib.sha256(json.dumps(self.copy_policy, sort_keys=True).encode()).hexdigest(),
                            'success_return_recorded': False,
                            'note': 'Raw cache attempts stay unchanged. The accepted, legal absent-cache attempt is removed only from input edges; actual hash-bound Python source remains a code boundary with its original A1 role.'})
        return {'accepted_paths': accepted, 'records': records}



def _event_logs(evidence, scratch, scientific, rows, cache_tracker=None):
    """Stream raw logs; retain only unique relevant-file evidence and counters."""
    paths, gaps = _log_paths(evidence)
    manifest_path = evidence.get('manifest')
    expected = {}
    if not manifest_path or not evidence.get('manifest_sha256'):
        gaps.append({'kind': 'runtime_log_manifest_missing'})
    else:
        manifest = Path(manifest_path)
        if _unsafe_path(manifest) or not manifest.is_file() or digest(manifest) != evidence['manifest_sha256']:
            gaps.append({'kind': 'runtime_log_manifest_changed_or_unavailable', 'path': str(manifest)})
        else:
            try:
                records = json.loads(manifest.read_text())['files']
                expected = {str(Path(x['path']).absolute()): x for x in records}
                if len(expected) != len(records):
                    raise ValueError('Duplicate paths in manifest.')
                actual = set(str(Path(p).absolute()) for p in paths)
                if actual != set(expected):
                    gaps.append({'kind': 'runtime_log_set_changed', 'missing': sorted(set(expected) - actual),
                                 'new': sorted(actual - set(expected))})
            except (ValueError, OSError, KeyError, TypeError) as exc:
                gaps.append({'kind': 'runtime_log_manifest_invalid', 'reason': str(exc)})
    sites, native_gaps = _source_read_sites(scratch, rows)
    gaps.extend(native_gaps)
    groups = defaultdict(lambda: {'files': {}, 'starts': {}, 'ends': {}, 'pids': set(), 'launches': defaultdict(list), 'spawn_results': [],
                                 'event_count': 0, 'open_count': 0, 'outside_open_count': 0})
    total = 0; unknown_data = set(); aliases = {}
    for value in paths:
        path = Path(value)
        if _unsafe_path(path) or not path.is_file():
            gaps.append({'kind': 'runtime_log_unavailable', 'path': str(path)})
            continue
        record = expected.get(str(path.absolute()))
        if record and (path.stat().st_size != record['bytes'] or digest(path) != record['sha256']):
            gaps.append({'kind': 'runtime_log_changed', 'path': str(path)})
            continue
        if path.stat().st_size == 0:
            gaps.append({'kind': 'runtime_log_invalid', 'path': str(path), 'reason': 'Empty PID log; normal completion was not recorded.'})
            continue
        try:
            opener = gzip.open if str(path).endswith('.gz') else open
            with opener(path, 'rt') as stream:
                for number, line in enumerate(stream, 1):
                    if line.strip():
                        row = json.loads(line)
                        if not isinstance(row, dict) or not row.get('command_id') or not isinstance(row.get('pid'), int):
                            raise ValueError('Event lacks command_id/PID.')
                        row['_log'] = str(path); row['_line'] = number
                        if cache_tracker is not None:
                            cache_tracker.consume(row)
                        group = groups[row['command_id']]
                        group['pids'].add(row['pid'])
                        group['event_count'] += 1; total += 1
                        event = row.get('event')
                        if event == 'process_start':
                            if row['pid'] in group['starts']:
                                gaps.append({'kind': 'runtime_pid_reused_or_exec', 'pid': row['pid'], 'command_id': row['command_id']})
                            group['starts'][row['pid']] = row
                            if row.get('run_dir') != str(scratch) or row.get('hook_version') != 1:
                                gaps.append({'kind': 'runtime_process_identity_invalid', 'pid': row['pid'], 'log': str(path)})
                        elif event == 'process_end':
                            group['ends'][row['pid']] = row
                            if not row.get('normal_atexit') or row.get('logger_failed'):
                                gaps.append({'kind': 'runtime_process_end_invalid', 'pid': row['pid'], 'log': str(path)})
                        elif event == 'logger_failure':
                            gaps.append({'kind': 'runtime_logger_failed', 'path': str(path), 'reason': row.get('reason')})
                        elif event == 'child_launch_attempt':
                            group['launches'][row['pid']].append(row)
                        elif event == 'child_spawn_result':
                            group['spawn_results'].append(row)
                        elif event == 'open_attempt':
                            group['open_count'] += 1
                            if not row.get('path'):
                                if row.get('input_read_candidate') and row.get('fd_kind') not in {'fifo', 'socket'}:
                                    gaps.append({'kind': 'runtime_read_fd_unresolved', 'log': str(path), 'line': number})
                                continue
                            rel, error = local_path(scratch, row['path'])
                            direct = row.get('input_read_candidate') and _direct_read(row, scratch, sites)
                            if error:
                                group['outside_open_count'] += 1
                                if direct and Path(row['path']).suffix.lower() not in {'.py', '.pyc'}:
                                    gaps.append({'kind': 'external_scientific_input_unresolved', 'path': row['path'],
                                                 'reason': error, 'log': str(path), 'line': number,
                                                 'reader_study_frames': row.get('study_frames', [])})
                                continue
                            if direct and Path(rel).name not in BOUNDARY_NAMES and Path(rel).suffix.lower() in DATA_EXTENSIONS:
                                if rel not in scientific:
                                    unknown_data.add(rel)
                                    scientific.add(rel)
                            elif direct and rel not in scientific and Path(rel).name not in BOUNDARY_NAMES and Path(rel).suffix.lower() not in {'.py', '.pyc', '.tex', '.bib', '.md', '.sty', '.cls', '.ttf', '.otf'}:
                                gaps.append({'kind': 'local_data_format_unresolved', 'path': rel,
                                             'log': str(path), 'line': number, 'reader_study_frames': row.get('study_frames', [])})
                            relevant = (rel in scientific or Path(rel).name in BOUNDARY_NAMES
                                        or rows.get(rel, {}).get('role') == 'code'
                                        or Path(rel).suffix in {'.py', '.pyc'})
                            if rel.startswith('.audit_trace_bootstrap/'):
                                relevant = False
                            # Retain unique local writes of any suffix so atomic
                            # rename aliases cannot hide a writer's dependencies.
                            if not relevant and not row.get('write_capable'):
                                continue
                            info = group['files'].setdefault(rel, {'read_count': 0, 'write_count': 0})
                            for access, qualifies in [('read', relevant and row.get('input_read_candidate')),
                                                      ('write', row.get('write_capable'))]:
                                if qualifies:
                                    info[access + '_count'] += 1
                                    stamp = row.get('monotonic_ns', row.get('time_ns', 0))
                                    first = info.get('first_' + access)
                                    last = info.get('last_' + access)
                                    if first is None or stamp < first.get('monotonic_ns', first.get('time_ns', 0)):
                                        info['first_' + access] = row
                                    if last is None or stamp > last.get('monotonic_ns', last.get('time_ns', 0)):
                                        info['last_' + access] = row
                        elif event == 'rename_attempt':
                            src, e1 = local_path(scratch, row['source'])
                            dst, e2 = local_path(scratch, row['destination'])
                            if e1 or e2 or row.get('source_dir_fd') not in {None, -1} or row.get('destination_dir_fd') not in {None, -1}:
                                gaps.append({'kind': 'runtime_rename_unresolved', 'log': str(path), 'line': number})
                                continue
                            key = (dst, src, row['command_id'])
                            alias = aliases.setdefault(key, {'from': dst, 'to': src, 'command_id': row['command_id'],
                                                             'event': {'log': str(path), 'line': number}, 'count': 0})
                            alias['count'] += 1
                            info = group['files'].setdefault(dst, {'read_count': 0, 'write_count': 0})
                            info['write_count'] += 1
                            renamed = {**row, 'path': row['destination'], 'rename_source': src}
                            info.setdefault('first_write', renamed); info['last_write'] = renamed
        except (ValueError, OSError, EOFError, zlib.error) as exc:
            gaps.append({'kind': 'runtime_log_invalid', 'path': str(path), 'reason': str(exc)})
    for command_id, group in groups.items():
        for pid in group['pids']:
            if pid not in group['starts'] or pid not in group['ends']:
                gaps.append({'kind': 'runtime_process_start_or_end_missing', 'command_id': command_id, 'pid': pid})
    for rel in sorted(unknown_data):
        gaps.append({'kind': 'scientific_data_absent_original_inventory', 'path': rel,
                     'message': 'Runtime direct data read is retained in S; original comparison inventory needs review.'})
    return groups, gaps, {'events': total, 'log_count': len(paths),
                         'manifest': manifest_path, 'manifest_sha256': evidence.get('manifest_sha256'),
                         'discovered_scientific_data_reads': sorted(unknown_data), 'rename_aliases': list(aliases.values())}


def _font_query_boundary(spawned, group, run, scratch, rows, copy_policy, used_launches, log_gaps):
    """Classify one pinned Matplotlib font helper, preserving native-IO limits.

    This does not fabricate successful native reads, stdin, executable resolution
    or a child exit status. It is the user's narrow environment-boundary decision.
    """
    argv = spawned.get('argv')
    parent_pid, child_pid = spawned.get('pid'), spawned.get('child_pid')
    original_gap = {'kind': 'unhooked_child_execution_requires_crosscheck',
                    'command_id': spawned.get('command_id'), 'argv': argv}
    def reject(reason):
        return None, reason
    if (not isinstance(argv, list) or len(argv) != 3 or argv[:2] != ['luatex', '--luaonly']
            or not all(isinstance(x, str) for x in argv)):
        return reject('Not the exact authorized three-argument font-query command.')
    if log_gaps:
        return reject('Complete immutable runtime-log coverage was not verified.')
    if (type(parent_pid) is not int or type(child_pid) is not int or parent_pid <= 0
            or child_pid <= 0 or child_pid == parent_pid
            or sum(x.get('child_pid') == child_pid for x in group.get('spawn_results', [])) != 1):
        return reject('Native parent/child PID binding is unavailable or ambiguous.')
    start, end = group.get('starts', {}).get(parent_pid), group.get('ends', {}).get(parent_pid)
    if (not start or not end or not end.get('normal_atexit') or end.get('logger_failed')
            or start.get('command_id') != spawned.get('command_id')
            or start.get('run_dir') != str(scratch) or start.get('cwd') != str(scratch)):
        return reject('Instrumented parent identity and normal completion are unverified.')
    executable = start.get('executable')
    if (not isinstance(executable, str) or not os.path.isabs(executable)
            or not Path(executable).name.startswith('python') or Path(executable).parent.name != 'bin'):
        return reject('Parent Python environment layout is not recognized.')
    lua = Path(argv[2])
    env_root = Path(executable).parent.parent
    try:
        parts = lua.relative_to(env_root).parts
    except ValueError:
        return reject('Lua helper is outside the recorded parent Python environment.')
    if (not lua.is_absolute() or len(parts) != 6 or parts[0] != 'lib'
            or not re.fullmatch(r'python\d+\.\d+', parts[1])
            or parts[2:] != ('site-packages', 'matplotlib', 'mpl-data', 'kpsewhich.lua')):
        return reject('Lua path is not the parent environment Matplotlib data helper.')
    dviread = lua.parent.parent / 'dviread.py'
    try:
        for path, expected in ((lua, FONT_LOOKUP_LUA_SHA256), (dviread, FONT_LOOKUP_DVIREAD_SHA256)):
            if _unsafe_path(path) or not path.is_file() or digest(path) != expected:
                return reject('Pinned Matplotlib helper/caller bytes are unavailable, changed or symlinked.')
    except OSError:
        return reject('Pinned Matplotlib helper/caller bytes cannot be read.')
    library = spawned.get('nearest_library_frames')
    if (not isinstance(library, list) or len(library) != 1 or not isinstance(library[0], dict)
            or library[0].get('path') != str(dviread)
            or library[0].get('function') != '_new_proc' or library[0].get('line') != 999
            or spawned.get('cwd') is not None):
        return reject('Spawn call is not the pinned Matplotlib _LuatexKpsewhich._new_proc site.')
    frames = spawned.get('study_frames')
    if not isinstance(frames, list) or not frames or not isinstance(frames[0], dict):
        return reject('Nearest study rendering call site is missing.')
    caller = frames[0]
    rel, error = local_path(scratch, caller.get('path', ''))
    row = rows.get(rel, {})
    if not isinstance(copy_policy, dict):
        return reject('Original non-result copy policy is unavailable.')
    copied = copy_policy.get('copied_non_result_files')
    if not isinstance(copied, list) or not all(isinstance(x, str) for x in copied):
        return reject('Original copied-file list is malformed.')
    if (error or Path(rel or '').suffix != '.py' or row.get('role') == 'result'
            or rel not in copied or not row.get('sha256')):
        return reject('Study rendering caller is not original copied, hash-bound Python code.')
    source, error = local_path(run, rel)
    if (error or not (run / source).is_file() or not (scratch / rel).is_file()
            or digest(run / source) != row['sha256'] or digest(scratch / rel) != row['sha256']):
        return reject('Original/cached rendering caller hashes do not match A1.')
    try:
        tree = ast.parse((scratch / rel).read_text())
    except (ValueError, SyntaxError, OSError):
        return reject('Study rendering call site cannot be parsed.')
    line = caller.get('line')
    statements = [n for n in ast.walk(tree) if isinstance(n, ast.stmt)
                  and n.lineno == line and not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
    rendering = {'draw', 'draw_idle', 'savefig', 'print_figure', 'tight_layout',
                 'get_tightbbox', 'get_window_extent', 'show'}
    # The frozen IEEE style probes PDF fonts using savefig(BytesIO()). This
    # literal stdlib memory buffer is allowed; arbitrary nested lookup/loader
    # calls remain unverified rather than borrowing a rendering expression.
    buffer_names = {a.asname or a.name for n in tree.body if isinstance(n, ast.ImportFrom)
                    and n.module == 'io' and n.level == 0 for a in n.names if a.name == 'BytesIO'}
    io_names = {a.asname or a.name for n in tree.body if isinstance(n, ast.Import)
                for a in n.names if a.name == 'io'}
    imports = defaultdict(list)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports[alias.asname or alias.name.split('.')[0]].append((alias.name, None))
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                imports[alias.asname or alias.name].append((node.module if node.level == 0 else None, alias.name))
    buffer_names = {n for n in buffer_names if imports[n] == [('io', 'BytesIO')]}
    io_names = {n for n in io_names if imports[n] == [('io', None)]}
    def string_bindings(scope, include_imports=False):
        names = set()
        for node in ast.walk(scope):
            if isinstance(node, ast.arg): names.add(node.arg)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.ExceptHandler)):
                names.add(node.name)
            elif isinstance(node, (ast.MatchAs, ast.MatchStar)): names.add(node.name)
            elif isinstance(node, ast.MatchMapping): names.add(node.rest)
            elif isinstance(node, (ast.Global, ast.Nonlocal)): names.update(node.names)
            elif include_imports and isinstance(node, ast.Import):
                names.update(a.asname or a.name.split('.')[0] for a in node.names)
            elif include_imports and isinstance(node, ast.ImportFrom):
                names.update(a.asname or a.name for a in node.names)
        names.discard(None)
        return names
    shadowed = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del))}
    shadowed.update(string_bindings(tree))
    wildcard_import = any(isinstance(n, ast.ImportFrom) and any(a.name == '*' for a in n.names) for n in ast.walk(tree))
    if wildcard_import:
        buffer_names.clear(); io_names.clear()
    buffer_names -= shadowed; io_names -= shadowed
    for node in ast.walk(tree):
        if isinstance(node, (ast.Attribute, ast.Subscript)) and isinstance(node.ctx, (ast.Store, ast.Del)):
            root = node.value
            while isinstance(root, (ast.Attribute, ast.Subscript)):
                root = root.value
            if isinstance(root, ast.Name) and root.id in io_names:
                io_names.clear()
    def safe_buffer(node):
        return (not node.args and not node.keywords and
                ((isinstance(node.func, ast.Name) and node.func.id in buffer_names)
                 or (isinstance(node.func, ast.Attribute) and node.func.attr == 'BytesIO'
                     and isinstance(node.func.value, ast.Name) and node.func.value.id in io_names)))
    def matplotlib_receiver(call):
        if wildcard_import:
            return None
        receiver = call.func.value
        # A method name alone is not provenance: an external scientific lookup
        # object can also implement draw/savefig. Accept only an unshadowed
        # pyplot module, or a locally constructed Matplotlib Figure.
        pyplot = {n for n, bindings in imports.items()
                  if bindings in [[('matplotlib.pyplot', None)], [('matplotlib', 'pyplot')]]}
        def mutated(name, scope):
            for node in ast.walk(scope):
                if not isinstance(node, (ast.Attribute, ast.Subscript)) or not isinstance(node.ctx, (ast.Store, ast.Del)):
                    continue
                root = node.value
                while isinstance(root, (ast.Attribute, ast.Subscript)):
                    root = root.value
                if isinstance(root, ast.Name) and root.id == name:
                    return True
            return False
        if (isinstance(receiver, ast.Name) and receiver.id in pyplot and receiver.id not in shadowed
                and not mutated(receiver.id, tree)):
            return 'imported_matplotlib_pyplot'
        if not isinstance(receiver, ast.Name):
            return None
        scopes = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                  and n.lineno <= line <= getattr(n, 'end_lineno', n.lineno)]
        scope = max(scopes, key=lambda n: n.lineno) if scopes else tree
        if scopes and scope.name != caller.get('function'):
            return None
        stores = [n for n in ast.walk(scope) if isinstance(n, ast.Name)
                  and n.id == receiver.id and isinstance(n.ctx, ast.Store)]
        assignments = [n for n in ast.walk(scope) if isinstance(n, ast.Assign) and len(n.targets) == 1
                       and isinstance(n.targets[0], ast.Name) and n.targets[0].id == receiver.id
                       and n.lineno < line and isinstance(n.value, ast.Call)
                       and isinstance(n.value.func, ast.Name)
                       and imports[n.value.func.id] == [('matplotlib.figure', 'Figure')]
                       and n.value.func.id not in shadowed]
        if (len(stores) == 1 and len(assignments) == 1
                and receiver.id not in string_bindings(scope, include_imports=True)
                and not any(isinstance(n, ast.Name) and isinstance(n.ctx, ast.Del)
                            and n.id == receiver.id for n in ast.walk(scope))
                and not mutated(receiver.id, scope)):
            return 'locally_constructed_matplotlib_figure'
        return None
    if (len(statements) != 1 or not isinstance(statements[0], ast.Expr)
            or not isinstance(statements[0].value, ast.Call)
            or not isinstance(statements[0].value.func, ast.Attribute)
            or statements[0].value.func.attr not in rendering
            or any(isinstance(n, ast.Call) for n in ast.walk(statements[0].value.func.value))
            or any(isinstance(n, ast.Call) and not safe_buffer(n) for a in (*statements[0].value.args,
                       *(x.value for x in statements[0].value.keywords)) for n in ast.walk(a))):
        return reject('Nearest study call is not an unambiguous rendering operation; direct/unknown lookups remain gaps.')
    receiver_origin = matplotlib_receiver(statements[0].value)
    if not receiver_origin:
        return reject('Rendering receiver is not a proven unshadowed Matplotlib object/module.')
    stamp = spawned.get('monotonic_ns')
    if type(stamp) is not int:
        return reject('Spawn event ordering is unavailable.')
    launches = [x for x in group.get('launches', {}).get(parent_pid, [])
                if x.get('command_id') == spawned.get('command_id') and x.get('argv') == argv
                and x.get('audit_event') == 'subprocess.Popen' and x.get('executable') == 'luatex'
                and x.get('cwd') is None and type(x.get('monotonic_ns')) is int
                and x.get('_log') == spawned.get('_log')
                and type(x.get('_line')) is int and type(spawned.get('_line')) is int
                and x['_line'] < spawned['_line']
                and x['monotonic_ns'] < stamp
                and (x.get('_log'), x.get('_line')) not in used_launches]
    if len(launches) != 1:
        return reject('Prior matching native Popen launch event is missing or ambiguous.')
    launch = launches[0]
    launch_library = launch.get('nearest_library_frames')
    if (not isinstance(launch_library, list) or len(launch_library) != 1 or not isinstance(launch_library[0], dict)
            or Path(launch_library[0].get('path', '')).name != 'subprocess.py'
            or launch_library[0].get('function') != '_execute_child'
            or launch.get('study_frames') != frames):
        return reject('Native launch and Matplotlib spawn stacks do not agree.')
    used_launches.add((launch.get('_log'), launch.get('_line')))
    return {'kind': 'matplotlib_font_query_environment_boundary', 'original_gap': original_gap,
            'command_id': spawned.get('command_id'), 'parent_pid': parent_pid, 'child_pid': child_pid,
            'argv': argv, 'parent_executable': executable,
            'launch_event': launch, 'spawn_event': spawned,
            'pinned_files': [{'path': str(lua), 'sha256': FONT_LOOKUP_LUA_SHA256},
                             {'path': str(dviread), 'sha256': FONT_LOOKUP_DVIREAD_SHA256}],
            'study_caller': {'path': rel, 'line': line, 'source_sha256': row['sha256'],
                             'original_a1_role': row.get('role'), 'operation': statements[0].value.func.attr},
            'rendering_receiver_origin': receiver_origin,
            'reason': 'User authorized only the pinned Matplotlib Lua font lookup as an environment boundary, applicable to all arms.',
            'native_io_observed': False, 'native_stdin_observed': False, 'native_exit_status_observed': False,
            'limits': 'The hook records parent launch/spawn and Python open attempts; child stdin, native opens, resolved luatex executable bytes and child exit are not recorded. Other native execution/read coverage remains unresolved.'}, None


def build_closure(run, inv, extracted, tracing, scratch, commands, read_evidence=None, copy_policy=None):
    """Return S, dependency graph, gaps and outside; never executes study code."""
    run, scratch = Path(run).absolute(), Path(scratch).absolute()
    scientific = set(inv.get('result', []))
    rows = {x['path']: x for x in inv.get('files', [])}
    graphics = paper_graphics(run)
    gaps = list(graphics['gaps'])
    matched = sorted({x['match']['file'] for group in ('tables', 'text', 'abstract_conclusion')
                      for x in tracing.get(group, {}).get('items', [])
                      if x.get('matched') and x.get('match', {}).get('file')})
    roots = set(matched) | set(graphics['paths'])
    dependency = defaultdict(set)
    edges, command_coverage, boundaries = [], [], set()
    environment_children, used_font_launches = [], set()
    evidence = read_evidence or {}
    method = evidence.get('method')
    groups, runtime_summary = {}, {'events': 0, 'log_count': 0}
    writers = defaultdict(list)
    if method != 'python_audit_hook':
        gaps.append({'kind': 'runtime_read_evidence_missing',
                     'message': 'Historical static candidates are crosschecks, not fabricated runtime open logs or an automatic substitute.'})
    else:
        cache_tracker = CacheMissTracker(run, scratch, inv, copy_policy, commands)
        groups, log_gaps, runtime_summary = _event_logs(evidence, scratch, scientific, rows, cache_tracker)
        cache_classification = cache_tracker.finish(log_gaps)
        for group in groups.values():
            for path in cache_classification['accepted_paths']:
                group['files'].pop(path, None)
        runtime_summary['cache_miss_classification'] = cache_classification
        gaps.extend(log_gaps)
        alias_paths = {p for a in runtime_summary.get('rename_aliases', []) for p in (a['from'], a['to'])}
        for index, command in enumerate(commands):
            instrumentation = command.get('audit_instrumentation', {})
            command_id = instrumentation.get('command_id')
            if not command_id:
                continue  # A non-Python utility can be outside the scientific S graph.
            group = groups.get(command_id, {})
            installed = list(group.get('starts', {}).values())
            if not installed:
                gaps.append({'kind': 'runtime_hook_start_missing', 'command_index': index, 'command_id': command_id})
            pid = command.get('pid', instrumentation.get('process_pid'))
            if pid is not None:
                root_start = group.get('starts', {}).get(pid)
                if not root_start:
                    gaps.append({'kind': 'runtime_command_pid_not_hooked', 'command_id': command_id, 'pid': pid})
                elif command.get('argv') and root_start.get('argv') != _python_argv(command['argv']):
                    gaps.append({'kind': 'runtime_command_argv_mismatch', 'command_id': command_id,
                                 'expected': _python_argv(command['argv']), 'actual': root_start.get('argv')})
                elif command.get('cwd') and os.path.abspath(command['cwd']) != root_start.get('cwd'):
                    gaps.append({'kind': 'runtime_command_cwd_mismatch', 'command_id': command_id})
            else:
                gaps.append({'kind': 'runtime_command_pid_missing', 'command_id': command_id})
            if command.get('returncode', command.get('exit_code', 0)) not in {0, None}:
                gaps.append({'kind': 'runtime_command_failed', 'command_index': index, 'command_id': command_id})
            command_coverage.append({'command_index': index, 'command_id': command_id,
                                     'process_start_count': len(installed), 'events': group.get('event_count', 0),
                                     'open_count': group.get('open_count', 0),
                                     'outside_open_count': group.get('outside_open_count', 0)})
            for output, info in group.get('files', {}).items():
                if (output in scientific or output in alias_paths) and info.get('last_write'):
                    writers[output].append((command_id, info, group))
            for spawned in group.get('spawn_results', []):
                argv = spawned.get('argv')
                if not isinstance(argv, list) or not argv:
                    gaps.append({'kind': 'child_spawn_argv_unresolved', 'command_id': command_id, 'pid': spawned.get('child_pid')})
                    continue
                executable = Path(str(argv[0])).name.lower()
                child = group.get('starts', {}).get(spawned.get('child_pid'))
                if executable.startswith(('python', 'pypy')):
                    if not child or child.get('ppid') != spawned['pid']:
                        gaps.append({'kind': 'python_child_pid_not_hooked', 'command_id': command_id, 'pid': spawned.get('child_pid'), 'argv': argv})
                    elif child.get('argv') != _python_argv(argv):
                        gaps.append({'kind': 'python_child_argv_mismatch', 'command_id': command_id, 'pid': spawned.get('child_pid'),
                                     'expected': _python_argv(argv), 'actual': child.get('argv')})
                elif not child:
                    boundary, reason = _font_query_boundary(spawned, group, run, scratch, rows,
                                                           copy_policy, used_font_launches, log_gaps)
                    if boundary:
                        environment_children.append(boundary)
                    else:
                        gaps.append({'kind': 'unhooked_child_execution_requires_crosscheck', 'command_id': command_id,
                                     'argv': argv, 'parent_pid': spawned.get('pid'), 'child_pid': spawned.get('child_pid'),
                                     'font_query_boundary_rejection': reason,
                                     'spawn_event': {'log': spawned.get('_log'), 'line': spawned.get('_line')},
                                     'spawn_study_frames': spawned.get('study_frames', []),
                                     'spawn_nearest_library_frames': spawned.get('nearest_library_frames', [])})
            for parent_pid, launches in group.get('launches', {}).items():
                python_launches = [e for e in launches if e.get('audit_event') == 'subprocess.Popen'
                                   and Path(e.get('executable') or '').name.lower().startswith(('python', 'pypy'))]
                started_children = {e['pid'] for e in installed if e.get('ppid') == parent_pid and e.get('origin') != 'fork'}
                unsupported = [e.get('argv') for e in python_launches if any(x in {'-S', '-I'} for x in e.get('argv') or [])]
                if len(started_children) != len(python_launches) or unsupported:
                    gaps.append({'kind': 'python_child_hook_coverage_unproven', 'command_id': command_id,
                                 'parent_pid': parent_pid, 'python_launches': len(python_launches),
                                 'child_process_starts': len(started_children), 'unsupported_argvs': unsupported})
        if not any(g.get('starts') for g in groups.values()):
            gaps.append({'kind': 'no_runtime_process_start_events'})
        for alias in runtime_summary.get('rename_aliases', []):
            dependency[alias['from']].add(alias['to'])
            edges.append({**alias, 'kind': 'atomic_rename_alias'})
            if alias['to'] not in writers:
                gaps.append({'kind': 'atomic_rename_source_writer_unobserved', 'path': alias['to'], 'destination': alias['from']})
        for output, records in writers.items():
          for command_id, info, group in records:
            writing = info['last_write']
            for input_path, source in group['files'].items():
                reading = source.get('first_read')
                # An open for writing happens before the actual write. Include
                # all relevant reads in the group, rather than incorrectly
                # using write-open as a read cutoff. All writing groups are
                # retained so append/rename across commands cannot lose edges.
                if not reading or input_path == output:
                    continue
                dependency[output].add(input_path)
                edges.append({'from': output, 'to': input_path, 'kind': 'command_group_read_dependency',
                              'command_id': command_id, 'reader_pid': reading['pid'], 'writer_pid': writing['pid'],
                              'read_count': source['read_count'], 'write_count': info['write_count'],
                              'read_event': {'log': reading['_log'], 'line': reading['_line']},
                              'write_event': {'log': writing['_log'], 'line': writing['_line']},
                              'rename_source': writing.get('rename_source'),
                              'reader_study_frames': reading.get('study_frames', []),
                              'writer_study_frames': writing.get('study_frames', []),
                              'conservative_overapproximation': True})
    closed = set(roots)
    pending = list(roots)
    while pending:
        output = pending.pop()
        for input_path in dependency.get(output, []):
            if input_path in scientific:
                if input_path not in closed:
                    closed.add(input_path); pending.append(input_path)
            elif input_path in writers:
                if input_path not in closed:
                    closed.add(input_path); pending.append(input_path)
            else:
                boundaries.add(input_path)
    # A scientific root/data input needs a proven writing command. Missing logs
    # cannot be mistaken for an input-free calculation.
    writing_paths = set(writers)
    for rel in sorted(closed & scientific):
        if method == 'python_audit_hook' and rel not in writing_paths:
            gaps.append({'kind': 'scientific_writer_not_observed', 'path': rel})
    boundaries.update(p for p in matched if p not in scientific)
    boundary_records = []
    for rel in sorted(boundaries):
        original, error = local_path(run, rel); cached, error2 = local_path(scratch, rel)
        source_sha = digest(run / original) if not error and (run / original).is_file() else None
        cached_sha = digest(scratch / cached) if not error2 and (scratch / cached).is_file() else None
        expected = rows.get(rel, {}).get('sha256')
        same = source_sha is not None and source_sha == cached_sha and (expected is None or expected == source_sha)
        boundary_records.append({'path': rel, 'source_sha256': source_sha, 'cached_sha256': cached_sha, 'same': same})
        if not same:
            gaps.append({'kind': 'boundary_input_changed_or_unavailable', 'path': rel})
    paths = sorted((closed & scientific) | set(graphics['paths']))
    return {'paths': paths, 'reported_data_paths': matched, 'paper_figures': graphics,
            'graph': {'nodes': [{'path': p, 'kind': 'scientific_result'} for p in paths],
                      'edges': edges, 'boundary_inputs': boundary_records,
                      'environment_boundary_children': environment_children,
                      'cache_miss_attempts': runtime_summary.get('cache_miss_classification', {}).get('records', [])},
            'gaps': gaps, 'outside': [{'path': p, 'reason': 'Saved scientific file outside reported-result closure.'}
                                     for p in sorted(scientific - set(paths))],
            'evidence': {'method': method, 'command_coverage': command_coverage,
                         'runtime_summary': runtime_summary, 'open_semantics': 'CPython open attempts, not proof of successful reads or bytes consumed.',
                         'dependency_semantics': 'All relevant reads per writing command/process group; conservative overapproximation, with source stack evidence. All writing commands and atomic rename aliases are retained.',
                         'native_io_coverage': 'Direct native/C++ IO is not captured; only user-authorized pinned Matplotlib Lua font-query launch/spawn is an environment boundary. Its raw original gap, PID/stack/hash evidence and unobserved native stdin/IO/exit are retained. All other native coverage remains unresolved.'},
            'complete': not gaps}
