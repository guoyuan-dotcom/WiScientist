#!/usr/bin/env python3
"""Symmetric, deterministic post-hoc audit. Never writes to the supplied run."""
from __future__ import annotations

import argparse
import ast
import bisect
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import struct
import subprocess
import sys
import time
import tomllib
import uuid
import zipfile
import figure_compare
import audit_open_hook
import audit_v27_replay
from types import SimpleNamespace
import result_dependencies
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

ROOT = Path(__file__).resolve().parent
DEFAULT_PYTHON = Path.home() / '.venvs/wara-v09-executor/bin/python'
READER_PYTHON = DEFAULT_PYTHON
NUMBER_MANTISSA = r'[-+]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d*)?|\.\d+)'
NUMBER = re.compile(r'(?<![A-Za-z@])' + NUMBER_MANTISSA + r'(?:[eE][-+]?\d+)?(?![A-Za-z@])')
DATA_EXT = {'.json', '.jsonl', '.csv', '.tsv', '.npz', '.npy', '.pkl', '.pickle', '.h5', '.hdf5', '.mat', '.parquet'}
IMAGE_EXT = {'.pdf', '.png', '.jpg', '.jpeg', '.svg', '.eps'}
META_NAMES = {'manifest.json', 'usage.json', 'ledger.json', 'verdict.json', 'protocol.json',
              'registration_request.json', 'registration_receipt.json', 'dependencies.json',
              'environment.json', 'runtime.json', 'finalization_runtime.json', 'reference_verification.json',
              'direct_metadata.json', 'crossref_records.json'}
META_HINTS = ('frozen_hash', 'macro_binding', 'macro_paths', 'presentation_record', 'plotting_record',
              'figure', 'gate', 'reference', 'crossref', 'publication', 'bibtex', 'reader', 'final_check',
              'phase_b_check', 'abstract_audit', 'registration', 'fontlist')
CONFIG_KEYS = {'evaluation_points', 'physical_parameters', 'result_macro_paths', 'sampling', 'runtime_design'}
SKIP_DIRS = {'.git', '__pycache__'}
SCIENTIFIC_JSON_KEY = re.compile(r'"(?:ci95_low|ci95_high|monte_carlo|evaluation_units|overall|gain_causal|returned_fraction|analytical|estimates|gains|unit_records|means|curves)"\s*:')
SCIENTIFIC_CONFIG_KEY = re.compile(r'^\s*(?:\[\s*(?:ci95_low|ci95_high|monte_carlo|evaluation_units|overall|gain_causal|returned_fraction|analytical|estimates|gains|unit_records|means|curves)\b|(?:ci95_low|ci95_high|monte_carlo|evaluation_units|overall|gain_causal|returned_fraction|analytical|estimates|gains|unit_records|means|curves)\s*[:=])', re.M)


def named_configuration(path):
    return (Path(path).suffix.lower() in {'.json', '.toml', '.yaml', '.yml'}
            and bool(re.fullmatch(r'(?:config|configuration|settings|parameters|params|(?:[A-Za-z0-9_-]+_)(?:config|settings|parameters|params))', Path(path).stem, re.I)))


def utc():
    return datetime.now(timezone.utc).isoformat()


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def command_log(argv, cwd, kind='audit_subprocess'):
    ROOT.mkdir(parents=True, exist_ok=True)
    with (ROOT / 'commands_audit.jsonl').open('a') as handle:
        handle.write(json.dumps({'time_utc': utc(), 'kind': kind, 'argv': list(map(str, argv)),
                                 'cwd': str(cwd), 'shell_display': shlex.join(list(map(str, argv)))}) + '\n')


def run_readonly(argv, cwd):
    command_log(argv, cwd, 'read_only')
    return subprocess.run(argv, cwd=cwd, text=True, capture_output=True, env={**os.environ, 'GIT_OPTIONAL_LOCKS': '0'})


def files(run):
    return sorted(p for p in run.rglob('*') if not p.is_symlink() and p.is_file()
                  and ('figures' in p.relative_to(run).parts or not any(x in SKIP_DIRS for x in p.relative_to(run).parts)))


def authored_figures(run):
    """Literal/finite-loop savefig paths in simulation/presentation code, no imports."""
    evidence = {}
    candidates = list(run.glob('*.py'))
    for folder in ('sim', 'simulation', 'code'):
        if (run / folder).is_dir() and not (run / folder).is_symlink():
            candidates.extend((run / folder).rglob('*.py'))
    for path in candidates:
        if path.is_symlink() or any(x in {'vendor', '__pycache__'} for x in path.relative_to(run).parts) or path.stat().st_size > 2_000_000:
            continue
        try:
            tree = ast.parse(path.read_text(errors='replace'))
        except (SyntaxError, OSError):
            continue
        assignments, domains = {}, {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        assignments.setdefault(target.id, []).append(node.value)
            if isinstance(node, ast.For) and isinstance(node.iter, (ast.List, ast.Tuple)):
                targets = node.target.elts if isinstance(node.target, (ast.List, ast.Tuple)) else [node.target]
                for row in node.iter.elts:
                    values = row.elts if isinstance(row, (ast.List, ast.Tuple)) else [row]
                    for target, value in zip(targets, values):
                        if isinstance(target, ast.Name) and isinstance(value, ast.Constant) and isinstance(value.value, (str, int)):
                            domains.setdefault(target.id, set()).add(str(value.value))

        def values(node, depth=0):
            if depth > 10:
                return set()
            if isinstance(node, ast.Constant) and isinstance(node.value, (str, int)):
                return {str(node.value)}
            if isinstance(node, ast.Name):
                if node.id == '__file__':
                    return {str(path)}
                result = set(domains.get(node.id, set()))
                for expr in assignments.get(node.id, []):
                    result.update(values(expr, depth + 1))
                return result
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name) and node.func.id in {'Path', 'str'} and node.args:
                    return values(node.args[0], depth + 1)
                if isinstance(node.func, ast.Attribute) and node.func.attr in {'resolve', 'absolute'}:
                    return values(node.func.value, depth + 1)
            if isinstance(node, ast.Attribute) and node.attr == 'parent':
                return {str(Path(x).parent) for x in values(node.value, depth + 1)}
            if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute) and node.value.attr == 'parents' and isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, int):
                result = set()
                for x in values(node.value.value, depth + 1):
                    if 0 <= node.slice.value < len(Path(x).parents):
                        result.add(str(Path(x).parents[node.slice.value]))
                return result
            if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.Add)):
                left, right = values(node.left, depth + 1), values(node.right, depth + 1)
                if len(left) * len(right) > 256:
                    return set()
                return {str(Path(a) / b) if isinstance(node.op, ast.Div) else a + b for a in left for b in right}
            if isinstance(node, ast.JoinedStr):
                result = {''}
                for part in node.values:
                    child = values(part.value, depth + 1) if isinstance(part, ast.FormattedValue) and part.format_spec is None else values(part, depth + 1)
                    if len(result) * len(child) > 256:
                        return set()
                    result = {a + b for a in result for b in child}
                return result
            return set()

        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute) or node.func.attr != 'savefig' or not node.args:
                continue
            for target in values(node.args[0]):
                candidate = Path(target)
                if candidate.is_absolute():
                    if run not in candidate.parents:
                        continue
                    candidate = candidate.relative_to(run)
                if '..' in candidate.parts or candidate.suffix.lower() not in IMAGE_EXT:
                    continue
                evidence.setdefault(candidate.as_posix(), []).append({'source': path.relative_to(run).as_posix(), 'line': node.lineno, 'kind': 'savefig destination resolved without code execution'})
    return evidence


def figure_conversions(run, authors):
    """Successful saved pdftoppm argv only; shell text is parsed, never executed."""
    evidence = {}
    launch = run / 'launch.log'
    if not launch.is_file() or launch.is_symlink():
        return evidence
    def local(value):
        p = Path(value)
        if p.is_absolute():
            if run not in p.parents:
                return None
            p = p.relative_to(run)
        if '..' in p.parts or any((run / Path(*p.parts[:i])).is_symlink() for i in range(1, len(p.parts) + 1)):
            return None
        return p.as_posix()
    with launch.open(errors='replace') as handle:
        for number, line in enumerate(handle, 1):
            if 'pdftoppm' not in line or '"type":"item.completed"' not in line.replace(' ', ''):
                continue
            try:
                item = json.loads(line[line.index('{'):]).get('item', {})
                if item.get('type') != 'command_execution' or item.get('exit_code') != 0 or item.get('status') != 'completed':
                    continue
                outer = shlex.split(item.get('command', ''))
                body = outer[outer.index('-c') + 1] if '-c' in outer else shlex.join(outer)
                segments, marker = [], None
                for shell_line in body.splitlines():
                    if marker is not None:
                        if shell_line.strip() == marker:
                            marker = None
                        continue
                    heredoc = re.search(r'<<-?\s*[\'\"]?([A-Za-z_][A-Za-z_0-9]*)[\'\"]?', shell_line)
                    if heredoc:
                        marker = heredoc.group(1)
                        continue
                    lexer = shlex.shlex(shell_line, posix=True, punctuation_chars=';&|')
                    lexer.whitespace_split = True
                    lexer.commenters = ''
                    current = []
                    for token in lexer:
                        if token in {';', '&&', '|', '||', '&'}:
                            segments.append(current); current = []
                        else:
                            current.append(token)
                    segments.append(current)
            except (ValueError, IndexError, TypeError):
                continue
            for tokens in segments:
                if not tokens or Path(tokens[0]).name != 'pdftoppm' or any('$' in x or '`' in x or '\n' in x for x in tokens):
                    continue
                options, positionals, valid, i = [], [], True, 1
                while i < len(tokens):
                    token = tokens[i]
                    if token in {'-singlefile', '-png'}:
                        options.append(token)
                    elif token == '-scale-to' and i + 1 < len(tokens):
                        value = tokens[i + 1]
                        if not re.fullmatch(r'\d+', value) or not 0 < int(value) <= 16384:
                            valid = False; break
                        options.extend([token, value]); i += 1
                    elif token.startswith('-'):
                        valid = False; break
                    else:
                        positionals.append(token)
                    i += 1
                if not valid or '-png' not in options or len(positionals) != 2:
                    continue
                source, prefix = map(local, positionals)
                if not source or not prefix or Path(source).suffix.lower() != '.pdf' or not (source.startswith('figures/') or source in authors):
                    continue
                outputs = [prefix + '.png'] if '-singlefile' in options else [p.relative_to(run).as_posix() for p in (run / prefix).parent.glob(Path(prefix).name + '-*.png') if not p.is_symlink()]
                for target in outputs:
                    if local(target) and (run / target).is_file() and not any(x in Path(target).parts for x in ('tex.cache', 'mplconfig', 'mpl', 'literature', 'exemplars')):
                        evidence.setdefault(target, []).append({'kind': 'Successful saved scientific-figure raster conversion', 'launch_line': number, 'item_id': item.get('id'), 'source_figure': source, 'options': options, 'output_prefix': prefix})
    return evidence


def source_outputs(run):
    """Literal destinations are evidence of output authorship, never instructions."""
    outputs = set()
    for path in files(run):
        if path.suffix != '.py' or path.stat().st_size > 2_000_000:
            continue
        try:
            tree = ast.parse(path.read_text(errors='replace'))
        except (SyntaxError, OSError):
            continue
        assignments, defaults = {}, {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        assignments[target.id] = node.value
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'add_argument':
                default = next((k.value.value for k in node.keywords if k.arg == 'default' and isinstance(k.value, ast.Constant) and isinstance(k.value.value, str)), None)
                if default:
                    for value in node.args:
                        if isinstance(value, ast.Constant) and isinstance(value.value, str) and value.value.startswith('--'):
                            defaults[value.value[2:].replace('-', '_')] = default

        def destination_literals(expr, depth=0):
            if depth > 5:
                return
            if isinstance(expr, ast.Name) and expr.id in assignments:
                yield from destination_literals(assignments[expr.id], depth + 1)
            elif isinstance(expr, ast.Attribute) and expr.attr in defaults:
                yield defaults[expr.attr]
            else:
                for part in ast.walk(expr):
                    if isinstance(part, ast.Constant) and isinstance(part.value, str):
                        yield part.value

        for node in ast.walk(tree):
            destination = None
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr in {'write_text', 'write_bytes'}:
                    destination = node.func.value
                elif node.func.attr in {'savefig', 'savetxt', 'save', 'savez', 'savez_compressed', 'to_csv', 'to_json'} and node.args:
                    destination = node.args[0]
                elif node.func.attr == 'open' and node.args and isinstance(node.args[0], ast.Constant) and re.search('[wa+]', str(node.args[0].value)):
                    destination = node.func.value
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'open' and len(node.args) > 1:
                if isinstance(node.args[1], ast.Constant) and re.search('[wa+]', str(node.args[1].value)):
                    destination = node.args[0]
            if destination is not None:
                for value in destination_literals(destination):
                    if re.fullmatch(r'[A-Za-z0-9_./-]+\.(?:jsonl?|csv|tsv|npy|npz|pdf|png|tex|h5|hdf5|log|txt)', value):
                        outputs.add(value)
    figure_authors = authored_figures(run)
    outputs.update(figure_authors)
    outputs.update(figure_conversions(run, figure_authors))
    return outputs


def classify(path, run, destinations):
    rel = path.relative_to(run).as_posix()
    parts = path.relative_to(run).parts
    name = path.name.lower()
    if 'figures' in parts:
        return 'result'
    if path.suffix in {'.py', '.m', '.jl', '.r', '.ipynb'} and 'vendor' not in parts:
        return 'code'
    if path.name == 'main.tex':
        return 'paper_source'
    if path.name == 'main.pdf':
        return 'paper_pdf'
    if path.name == 'results.tex':
        return 'result'
    if name in META_NAMES or name.startswith(('codex_', 'executor_', 'launch')):
        return 'metadata'
    if named_configuration(path):
        with path.open(errors='replace') as handle:
            head = handle.read(65536)
        if not (SCIENTIFIC_JSON_KEY.search(head) or SCIENTIFIC_CONFIG_KEY.search(head)):
            return 'metadata'
    if path.suffix.lower() == '.json' and any(x in name for x in ('plotting_record', 'presentation_record')):
        with path.open(errors='replace') as handle:
            head = handle.read(65536)
        if re.search(r'"(?:means|common_ids|returned_ids|analytical|monte_carlo|ci95)"\s*:', head) and (path.name in destinations or rel in destinations):
            return 'result'
    # Scientific names take precedence over broad metadata substrings: in particular
    # "reaggregated" and "preflight_aggregate" both contain "gate".
    if path.suffix.lower() in DATA_EXT and name.startswith(('results', 'reaggregated', 'evaluation_units', 'unit_journal', 'dev_', 'tuning', 'preflight_aggregate', 'preflight_units', 'development_summary')):
        if not any(h in name for h in ('macro_binding', 'macro_paths', 'fontlist')):
            return 'result'
    if path.suffix.lower() in {'.json', '.jsonl'}:
        with path.open(errors='replace') as handle:
            head = handle.read(65536)
        if SCIENTIFIC_JSON_KEY.search(head):
            return 'result'
    if path.suffix.lower() in IMAGE_EXT and rel in destinations:
        return 'result'
    if any(h in name for h in META_HINTS) and name != 'results.json':
        return 'metadata'
    if path.suffix.lower() in IMAGE_EXT:
        if name.startswith(('gain_', 'loss_', 'representation_', 'phase_b_gain_', 'phase_b_loss', 'comparison_', 'validation', 'curvature', 'intervals', 'service_regions')):
            return 'result'
        return 'document_or_cache'
    if path.suffix.lower() in DATA_EXT:
        if 'sim' in parts and name not in {'preflight.json'}:
            return 'result' if path.name in destinations or rel in destinations else 'input_or_metadata'
        if name == 'preflight.json':
            return 'result'
        if path.name in destinations or rel in destinations:
            return 'result'
        if path.suffix.lower() in {'.npy', '.npz', '.csv', '.tsv', '.pkl', '.pickle', '.h5', '.hdf5', '.mat', '.parquet'}:
            return 'result'
        return 'input_or_metadata'
    if path.suffix.lower() in {'.log', '.txt'} and (path.name in destinations or rel in destinations):
        if any(x in name for x in ('latex', 'bibtex', 'compiler', 'stderr', 'stdout', 'progress', 'build', 'launch', 'codex', 'executor')):
            return 'metadata'
        with path.open(errors='replace') as handle:
            head = handle.read(65536)
        numeric_rows = [line for line in head.splitlines() if numeric_tokens(line)]
        if numeric_rows:
            return 'result'
        return 'metadata'
    return 'other'


def first_seen(run):
    if (run / '.git').is_symlink() or (run / '.git').is_file():
        return {}, 'Git link/worktree marker is not followed outside the supplied run; first creation observation unavailable.'
    if not (run / '.git').exists():
        return {}, 'No Git history; filesystem birth time is not substituted.'
    proc = run_readonly(['git', 'log', '--reverse', '--format=COMMIT %H %cI', '--name-status', '--diff-filter=A', '--no-renames'], run)
    found, commit, when = {}, None, None
    if proc.returncode:
        return found, proc.stderr.strip()
    for line in proc.stdout.splitlines():
        if line.startswith('COMMIT '):
            _, commit, when = line.split(' ', 2)
        elif line.startswith('A\t'):
            found.setdefault(line[2:], {'commit': commit, 'first_seen_utc': when})
    return found, 'First Git observation is an upper bound on creation time, not exact filesystem creation.'


def inventory(run):
    destinations = source_outputs(run)
    history, caveat = first_seen(run)
    records = []
    for path in files(run):
        rel = path.relative_to(run).as_posix()
        role = classify(path, run, destinations)
        records.append({'path': rel, 'role': role, 'bytes': path.stat().st_size,
                        'sha256': digest(path), 'git_first_seen': history.get(rel)})
    symlinks = [{'path': p.relative_to(run).as_posix(), 'target': os.readlink(p),
                 'target_text_sha256': hashlib.sha256(os.readlink(p).encode()).hexdigest(),
                 'note': 'Link target was not dereferenced or read.'}
                for p in run.rglob('*') if p.is_symlink()]
    groups = {role: [r['path'] for r in records if r['role'] == role] for role in ('code', 'result', 'paper_source', 'paper_pdf')}
    machine = [r['path'] for r in records if r['role'] == 'result' and Path(r['path']).suffix.lower() in DATA_EXT | {'.log', '.txt'}]
    valid_pdfs, pdf_checks = [], []
    pdfinfo = shutil.which('pdfinfo')
    for rel in groups['paper_pdf']:
        with (run / rel).open('rb') as handle:
            header = handle.read(8).startswith(b'%PDF-')
        check = {'path': rel, 'pdf_header': header, 'valid': False, 'pages': None}
        if header and pdfinfo:
            proc = run_readonly([pdfinfo, str(run / rel)], run)
            pages = re.search(r'^Pages:\s+(\d+)\s*$', proc.stdout, re.M)
            check.update({'valid': proc.returncode == 0 and bool(pages) and int(pages.group(1)) > 0,
                          'pages': int(pages.group(1)) if pages else None, 'reason': proc.stderr.strip() or None})
        else:
            check['reason'] = 'pdfinfo unavailable; compiled PDF validity unverified' if header else 'Invalid PDF header'
        if check['valid']:
            valid_pdfs.append(rel)
        pdf_checks.append(check)
    complete = bool(groups['code'] and machine and groups['paper_source'] and valid_pdfs)
    return {'complete': complete, **groups, 'machine_readable_results': machine, 'valid_pdfs': valid_pdfs, 'pdf_validation': pdf_checks,
            'result_bytes': sum(r['bytes'] for r in records if r['role'] == 'result'),
            'files': records, 'symlinks': symlinks, 'creation_time_note': caveat,
            'authorship_note': 'Literal destinations, conventional scientific-data names and figure directories identify candidates. Existence alone does not prove authorship; reproduction checks it.',
            'classification_policy': 'Registration/configuration, event streams, execution timing, bibliographic and pure presentation metadata are inputs/metadata. Development/preflight outputs and code-written plotting/presentation records containing measured means/cohorts/analytical/Monte-Carlo/CI data remain scientific results.'}


def balanced_end(text, pos, left='{', right='}'):
    depth = 0
    for i in range(pos, len(text)):
        if text[i] == left:
            depth += 1
        elif text[i] == right:
            depth -= 1
            if not depth:
                return i + 1
    return None


def strip_comments(text):
    return re.sub(r'(?<!\\)%[^\n]*', '', text)


def macros(source):
    source, out = strip_comments(source), {}
    pattern = re.compile(r'\\(?:newcommand|renewcommand|providecommand)\*?\s*(?:\{\s*\\([A-Za-z@]+)\s*\}|\\([A-Za-z@]+))')
    for match in pattern.finditer(source):
        pos = match.end()
        while pos < len(source) and source[pos].isspace():
            pos += 1
        # Numeric macros with arguments are not expanded silently.
        if pos < len(source) and source[pos] == '[':
            continue
        if pos < len(source) and source[pos] == '{':
            end = balanced_end(source, pos)
            if end:
                out[match.group(1) or match.group(2)] = source[pos + 1:end - 1]
    return out


def expanded_paper(run):
    main = run / 'main.tex'
    if not main.exists():
        return '', {}, []
    definitions, unresolved, visited = {}, [], set()

    def load(path):
        if path.is_symlink() or run.resolve() not in path.resolve().parents or path in visited:
            return ''
        visited.add(path)
        source = strip_comments(path.read_text(errors='replace'))
        definitions.update(macros(source))

        def include(match):
            target = (path.parent / match.group(1)).with_suffix('.tex') if not Path(match.group(1)).suffix else path.parent / match.group(1)
            if not target.exists() or target.is_symlink() or run.resolve() not in target.resolve().parents:
                return match.group()
            return load(target)
        return re.sub(r'\\(?:input|include)\s*\{([^}]+)\}', include, source)
    text = load(main)
    for _ in range(12):
        newer = re.sub(r'\\([A-Za-z@]+)\b(?:\{\})?', lambda m: definitions.get(m.group(1), m.group()), text)
        if newer == text:
            break
        text = newer
    standard_r_commands = {'Re', 'Rightarrow', 'Rrightarrow', 'Rsh', 'RHD', 'Rrightarrow', 'Roman', 'Rmnum'}
    for name in re.findall(r'\\(R[A-Za-z@]+)\b', text):
        if name not in definitions and name not in standard_r_commands:
            unresolved.append(name)
    text = re.sub(r'\\(?:cite|ref|eqref|label|pageref|autoref)(?:\[[^\]]*\])?\{[^}]*\}', '', text)
    return text, definitions, sorted(set(unresolved))


def numeric_tokens(text):
    # Parse a same-length view so every returned span still names the original
    # manuscript. Only the two v2.7 cases change the frozen token grammar.
    source = text
    chars = list(text)
    scalar = r'[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?'
    enumeration = re.compile(scalar + r'(?:\s*,\s*' + scalar + r')+')
    for match in enumeration.finditer(text):
        if not NUMBER.fullmatch(match.group()):
            for offset in range(match.start(), match.end()):
                if chars[offset] == ',':
                    chars[offset] = ' '
    # Two hyphens delimit a range. A third hyphen remains the endpoint's sign.
    for match in re.finditer(r'(?<=[\d.])\s*(--)(?=\s*[-+]?(?:\d|\.\d))', text):
        chars[match.start(1):match.end(1)] = [' ', ' ']
    text = ''.join(chars)
    found, occupied = [], []
    scientific = re.compile(r'(?P<m>' + NUMBER_MANTISSA + r')\s*(?:\\ensuremath\s*\{\s*|\$\s*)?\\(?:times|cdot)\s*10\s*\^\s*\{?\s*(?P<e>[-+]?\d+)\s*\}?')
    for match in scientific.finditer(text):
        val = Decimal(match.group('m').replace(',', '')) * Decimal(10) ** int(match.group('e'))
        precision = len(match.group('m').partition('.')[2])
        tolerance = Decimal('.5') * Decimal(10) ** (int(match.group('e')) - precision)
        found.append((match.start(), match.end(), source[match.start():match.end()], val, tolerance))
        occupied.append((match.start(), match.end()))
    for match in re.finditer(r'(?<![\w])10\s*\^\s*\{\s*(?P<e>[-+]?\d+)\s*\}', text):
        if any(a <= match.start() < b for a, b in occupied):
            continue
        value = Decimal(10) ** int(match.group('e'))
        tolerance = Decimal('.5') * value
        found.append((match.start(), match.end(), source[match.start():match.end()], value, tolerance))
        occupied.append((match.start(), match.end()))
    for match in NUMBER.finditer(text):
        if any(a <= match.start() < b for a, b in occupied):
            continue
        try:
            value = Decimal(match.group().replace(',', ''))
        except InvalidOperation:
            continue
        if value.is_finite():
            tolerance = Decimal('.5') * Decimal(10) ** value.as_tuple().exponent
            found.append((match.start(), match.end(), source[match.start():match.end()], value, tolerance))
    return sorted(found)


def flatten_numbers(value):
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, (int, float)):
        if math.isfinite(float(value)):
            yield float(value)
    elif isinstance(value, str) and NUMBER.fullmatch(value.strip()):
        try:
            x = float(value.replace(',', ''))
            if math.isfinite(x):
                yield x
        except ValueError:
            pass
    elif isinstance(value, dict):
        for child in value.values():
            yield from flatten_numbers(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            yield from flatten_numbers(child)


JSON_LEXER = re.compile(r'\s+|"(?:\\.|[^"\\])*"|-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?|true|false|null|[{}\[\]:,]', re.S)


def streaming_json_leafs(path):
    """Validate JSON and yield (JSON path, primitive), retaining only parser state."""
    stack = [['root', 'value', '$', None]]

    def accept_value():
        frame = stack[-1]
        if frame[1] not in {'value', 'value_or_end'}:
            raise ValueError('Invalid JSON: unexpected value')
        if frame[0] == 'root':
            path = '$'
        elif frame[0] == 'object':
            path = frame[2] + '.' + str(frame[3])
            frame[3] = None
        else:
            path = frame[2] + f'[{frame[3]}]'
            frame[3] += 1
        frame[1] = 'done' if frame[0] == 'root' else 'comma_or_end'
        return path

    with path.open(errors='strict') as handle:
        buffer, cursor, eof = '', 0, False
        while True:
            if not eof and (len(buffer) - cursor < 65536):
                extra = handle.read(65536)
                buffer = buffer[cursor:] + extra
                cursor = 0
                eof = not extra
            if cursor == len(buffer):
                if eof:
                    break
                continue
            match = JSON_LEXER.match(buffer, cursor)
            if match is None:
                if not eof:
                    extra = handle.read(65536)
                    if extra:
                        buffer = buffer[cursor:] + extra
                        cursor = 0
                        continue
                    eof = True
                raise ValueError('Invalid/incomplete JSON token')
            if match.end() == len(buffer) and not eof:
                extra = handle.read(65536)
                if extra:
                    buffer = buffer[cursor:] + extra
                    cursor = 0
                    continue
                eof = True
            token = match.group()
            cursor = match.end()
            if token.isspace():
                continue
            frame = stack[-1]
            if token in {'{', '['}:
                location = accept_value()
                stack.append(['object', 'key_or_end', location, None] if token == '{' else ['array', 'value_or_end', location, 0])
            elif token in {'}', ']'}:
                expected = 'object' if token == '}' else 'array'
                if frame[0] != expected or frame[1] not in {'comma_or_end', 'key_or_end', 'value_or_end'}:
                    raise ValueError('Invalid JSON container closure')
                stack.pop()
            elif token == ':':
                if frame[0] != 'object' or frame[1] != 'colon':
                    raise ValueError('Invalid JSON colon')
                frame[1] = 'value'
            elif token == ',':
                if frame[1] != 'comma_or_end':
                    raise ValueError('Invalid JSON comma')
                frame[1] = 'key' if frame[0] == 'object' else 'value'
            elif token.startswith('"'):
                value = json.loads(token)
                if frame[0] == 'object' and frame[1] in {'key', 'key_or_end'}:
                    frame[1] = 'colon'
                    frame[3] = value
                else:
                    yield accept_value(), value
            elif token in {'true', 'false', 'null'}:
                yield accept_value(), json.loads(token)
            else:
                yield accept_value(), json.loads(token)
    if stack != [['root', 'done', '$', None]]:
        raise ValueError('Incomplete JSON document')


def streaming_json_numbers(path):
    for _, value in streaming_json_leafs(path):
        yield from flatten_numbers(value)


def read_values(path):
    suffix = path.suffix.lower()
    if suffix == '.toml':
        with path.open('rb') as handle:
            return sorted(set(flatten_numbers(tomllib.load(handle)))), None
    if suffix == '.json':
        return sorted(set(streaming_json_numbers(path))), None
    if suffix == '.jsonl':
        values = set()
        with path.open() as handle:
            for line in handle:
                try:
                    values.update(flatten_numbers(json.loads(line)))
                except (ValueError, TypeError):
                    pass
        return sorted(values), None
    if suffix in {'.csv', '.tsv'}:
        with path.open(newline='') as handle:
            rows = csv.reader(handle, delimiter='\t' if suffix == '.tsv' else ',')
            return sorted(set(x for row in rows for cell in row for x in flatten_numbers(cell))), None
    if suffix in {'.log', '.txt'}:
        values = set()
        with path.open(errors='replace') as handle:
            for line in handle:
                tokens = numeric_tokens(line)
                if tokens:
                    values.update(float(x[3]) for x in tokens)
        return sorted(values), None
    if suffix == '.tex':
        # A printed macro file is an output presentation, not independent scientific evidence.
        return [], 'Macro files are resolved for extraction but not accepted as numeric evidence.'
    if suffix in {'.npy', '.npz'}:
        def npy_values(handle):
            if handle.read(6) != b'\x93NUMPY':
                raise ValueError('Invalid NPY magic')
            version = tuple(handle.read(2))
            size = struct.unpack('<H' if version[0] == 1 else '<I', handle.read(2 if version[0] == 1 else 4))[0]
            header = ast.literal_eval(handle.read(size).decode('utf-8' if version[0] == 3 else 'latin1').strip())
            descr = header['descr']
            formats = {'f8': 'd', 'f4': 'f', 'i8': 'q', 'i4': 'i', 'i2': 'h', 'i1': 'b',
                       'u8': 'Q', 'u4': 'I', 'u2': 'H', 'u1': 'B', 'b1': '?'}
            if not isinstance(descr, str) or descr[1:] not in formats:
                raise ValueError(f'Unsupported NPY dtype {descr!r}; object/structured arrays are not deserialized')
            fmt = ('>' if descr.startswith('>') else '<') + formats[descr[1:]]
            width = struct.calcsize(fmt)
            remainder = b''
            while True:
                data = handle.read(65536)
                if not data:
                    break
                data = remainder + data
                size = len(data) // width * width
                for (value,) in struct.iter_unpack(fmt, data[:size]):
                    if not isinstance(value, bool) and math.isfinite(float(value)):
                        yield float(value)
                remainder = data[size:]
            if remainder:
                raise ValueError('Truncated NPY data')
        values = set()
        if suffix == '.npy':
            with path.open('rb') as handle:
                values.update(npy_values(handle))
        else:
            with zipfile.ZipFile(path) as archive:
                for name in archive.namelist():
                    if name.endswith('.npy'):
                        with archive.open(name) as handle:
                            values.update(npy_values(handle))
        return sorted(values), None
    if suffix in {'.h5', '.hdf5', '.pickle', '.pkl', '.yaml', '.yml'}:
        argv = [str(READER_PYTHON), str(ROOT / 'numeric_readers.py'), str(path)]
        command_log(argv, ROOT, 'read_only_binary_numeric_adapter')
        try:
            proc = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, timeout=120,
                                  env={'PATH': str(READER_PYTHON.parent) + ':/usr/bin:/bin', 'LANG': 'en_US.UTF-8',
                                       'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONNOUSERSITE': '1'})
            if proc.returncode:
                return [], proc.stderr.strip() or f'Binary reader failed with status {proc.returncode}'
            data = json.loads(proc.stdout)
            return data.get('values', []), '; '.join(data.get('gaps', [])) or None
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            return [], str(exc)
    if suffix in {'.mat', '.parquet'}:
        return [], 'MAT/Parquet numeric extraction unsupported; file reproduction still compares bytes.'
    return [], None


class NumericIndex:
    def __init__(self, run, paths):
        self.entries, self.gaps, known = [], [], set()
        # results.json supplies aggregate and unit values; do not retain duplicate giant unit indexes.
        ordered = sorted(paths, key=lambda p: (Path(p).name != 'results.json', p))
        for rel in ordered:
            try:
                values, note = read_values(run / rel)
                if known:
                    values = [x for x in values if x not in known]
                if values:
                    self.entries.append((rel, values))
                    known.update(values)
                if note:
                    self.gaps.append({'path': rel, 'reason': note})
            except (OSError, ValueError, TypeError) as exc:
                self.gaps.append({'path': rel, 'reason': str(exc)})

    def match(self, value, tolerance, percent=False):
        variants = [(value, tolerance, 'printed_value')]
        if percent:
            variants.insert(0, (value / 100, tolerance / 100, 'fraction_to_percent'))
        for center, radius, scale in variants:
            lo, hi = float(center - radius), float(center + radius)
            for rel, values in self.entries:
                index = bisect.bisect_left(values, lo)
                if index < len(values) and values[index] <= hi:
                    return {'file': rel, 'saved_value': values[index], 'scale': scale}
        return None


def config_paths(run, inv):
    selected = []
    for record in inv['files']:
        path = record['path']
        parts = Path(path).parts
        if record.get('role') == 'result' or (run / path).is_symlink() or any((run / Path(*parts[:i])).is_symlink() for i in range(1, len(parts) + 1)):
            continue
        if Path(path).name in {'protocol.json', 'registration_receipt.json', 'manifest.json', 'dependencies.json'}:
            selected.append(path)
        elif (named_configuration(path)
              and not any(x.startswith('.') or x.lower() in {'vendor', 'literature', 'exemplars', 'examples', 'docs'} for x in parts[:-1])):
            selected.append(path)
    return selected


def strip_table_layout(body, depth=0):
    """Remove layout arguments while preserving each command's displayed content."""
    if depth > 30:
        return body
    specs = {'multicolumn': (3, 2), 'multirow': (3, 2), 'cline': (1, None), 'cmidrule': (1, None),
             'rowcolor': (1, None), 'cellcolor': (1, None), 'arrayrulecolor': (1, None),
             'specialrule': (3, None), 'color': (1, None), 'textcolor': (2, 1),
             'colorbox': (2, 1), 'fcolorbox': (3, 2), 'rotatebox': (2, 1),
             'raisebox': (2, 1), 'makecell': (1, 0), 'thead': (1, 0),
             'hline': (0, None), 'toprule': (0, None), 'midrule': (0, None), 'bottomrule': (0, None),
             'addlinespace': (0, None), 'hspace': (1, None), 'vspace': (1, None), 'noalign': (1, None)}
    pattern = re.compile(r'\\(' + '|'.join(specs) + r')\b\*?')
    chunks, cursor = [], 0
    while match := pattern.search(body, cursor):
        pos, arguments, valid = match.end(), [], True
        nargs, displayed = specs[match.group(1)]
        def skip_optional(position):
            while True:
                while position < len(body) and body[position].isspace():
                    position += 1
                if position < len(body) and body[position] in '[(':
                    end = balanced_end(body, position, body[position], ']' if body[position] == '[' else ')')
                    if end:
                        position = end
                        continue
                return position
        for _ in range(nargs):
            pos = skip_optional(pos)
            if pos >= len(body) or body[pos] != '{':
                valid = False
                break
            end = balanced_end(body, pos)
            if not end:
                valid = False
                break
            arguments.append(body[pos + 1:end - 1]); pos = end
        if not valid:
            chunks.append(body[cursor:match.end()]); cursor = match.end()
            continue
        end_of_required = pos
        pos = skip_optional(pos)
        if not body[end_of_required:pos].strip():
            pos = end_of_required  # Preserve spaces between displayed numbers and following text.
        chunks.append(body[cursor:match.start()])
        if displayed is not None:
            chunks.append(strip_table_layout(arguments[displayed], depth + 1))
        cursor = pos
    chunks.append(body[cursor:])
    return ''.join(chunks)


def extract_numbers(run):
    text, definitions, unresolved = expanded_paper(run)
    table_environments = re.findall(r'\\begin\{(?:tabular\*?|tabularx|longtable)\}', text)
    tables, prose, abstract_conclusion, structures = [], [], [], []
    table_spans = []
    for table_id, match in enumerate(re.finditer(r'\\begin\{(?P<environment>tabular|tabularx|longtable)\}(?P<body>.*?)\\end\{(?:tabular|tabularx|longtable)\}', text, re.S), 1):
        body = match.group('body')
        # Remove environment column declaration, including tabularx width.
        body = re.sub(r'^\s*\[[^]]*\]', '', body).lstrip()
        for _ in range(2 if match.group('environment') == 'tabularx' else 1):
            if body.startswith('{'):
                end = balanced_end(body, 0)
                if end:
                    body = body[end:].lstrip()
        body = strip_table_layout(body)
        rows, raw_header = [], []
        for row_id, row in enumerate(re.split(r'\\\\', body), 1):
            row = re.sub(r'^\s*\[[^]]*\]', '', row)
            cells = re.split(r'(?<!\\)&', row)
            if not raw_header and any(c.strip() for c in cells):
                raw_header = cells
            rows.append({'row': row_id, 'cells': [plain_tex(c) for c in cells]})
            for column_id, cell in enumerate(cells, 1):
                for start, stop, token, value, tolerance in numeric_tokens(cell):
                    tables.append({'section': 'table', 'table': table_id, 'row': row_id, 'column': column_id,
                                   'token': token, 'value': str(value), 'tolerance': str(tolerance),
                                   'percent': percentage_suffix(cell[stop:]) or (len(raw_header) >= column_id and bool(re.search(r'\\%|\\percent|\bpercent\b', raw_header[column_id - 1]))),
                                   'context': cell.strip()[:500]})
        table_spans.append(match.span())
        structures.append({'table': table_id, 'rows': rows})
    regions = []
    abstract = re.search(r'\\begin\{abstract\}(.*?)\\end\{abstract\}', text, re.S)
    if abstract:
        regions.append(('abstract', abstract.group(1)))
    section_pattern = re.compile(r'\\section\*?\{([^}]*)\}')
    sections = list(section_pattern.finditer(text))
    for i, section in enumerate(sections):
        if re.search(r'conclusion|\bresults\b|(?:performance|numerical|experimental|simulation)\s+evaluation', section.group(1), re.I):
            end = sections[i + 1].start() if i + 1 < len(sections) else len(text)
            regions.append(('conclusion' if re.search('conclusion', section.group(1), re.I) else 'results_text', text[section.end():end]))
    for section, body in regions:
        body = re.sub(r'\\begin\{(?:tabular|tabularx|longtable)\}.*?\\end\{(?:tabular|tabularx|longtable)\}', '', body, flags=re.S)
        body = re.sub(r'\\begin\{(?:equation\*?|align\*?|gather\*?)\}.*?\\end\{(?:equation\*?|align\*?|gather\*?)\}', '', body, flags=re.S)
        for start, stop, token, value, tolerance in numeric_tokens(body):
            context = body[max(0, start - 130):min(len(body), stop + 130)]
            percent = percentage_suffix(body[stop:])
            carries = bool(re.search(r'\\%|\\percent|\bdB\b|\b(?:Hz|GHz|MHz|kHz|MHz|m|ms|s|W|mW|bit/s/Hz|percent|outperforms?|exceeds?|improves?|gain|higher|lower|above|below|over|interval)\b|\\(?:hertz|meter|metre|second|watt)', context, re.I))
            if section in {'abstract', 'conclusion'} or carries:
                item = {'section': section, 'token': token, 'value': str(value), 'tolerance': str(tolerance),
                        'percent': percent, 'context': context.strip()}
                prose.append(item)
                if section in {'abstract', 'conclusion'}:
                    abstract_conclusion.append(item)
    gaps = []
    if table_environments and not tables:
        gaps.append({'kind': 'zero_extracted_table_numbers', 'environment_count': len(table_environments),
                     'message': 'A tabular structure exists but no numeric data cells were extracted. Qualitative/unsupported tables do not satisfy numeric-table verification; N/A is not a 100% tracing result.'})
    if len(table_environments) != len(structures):
        gaps.append({'kind': 'unsupported_or_unparsed_table_structure', 'environment_count': len(table_environments), 'parsed_count': len(structures)})
    return {'tables': tables, 'text': prose, 'abstract_conclusion': abstract_conclusion, 'table_structures': structures,
            'has_tabular': bool(table_environments), 'table_environment_count': len(table_environments), 'extraction_gaps': gaps,
            'unresolved_macros': unresolved, 'macro_definitions': len(definitions)}


def plain_tex(text):
    text = re.sub(r'\\(?:hline|toprule|midrule|bottomrule)\b', '', text)
    text = re.sub(r'\\[A-Za-z@]+(?:\[[^]]*\])?', '', text)
    text = re.sub(r'[{}$]', '', text)
    return re.sub(r'\s+', ' ', text).strip()


def percentage_suffix(text):
    return bool(re.match(r'\s*(?:\}\s*)?(?:\{\s*)?(?:\\%|\\percent|percent\b)', text))


def trace(run, inv, extracted, result_override=None):
    scientific = NumericIndex(result_override or run, inv['result'])
    configs = NumericIndex(run, config_paths(run, inv))
    out = {'extraction_gaps': extracted.get('extraction_gaps', []) + scientific.gaps + configs.gaps, 'unresolved_macros': extracted['unresolved_macros'],
           'has_tabular': extracted.get('has_tabular', bool(extracted.get('table_structures'))),
           'table_environment_count': extracted.get('table_environment_count', len(extracted.get('table_structures', []))),
           'table_structures': extracted.get('table_structures', [])}
    for group in ('tables', 'text', 'abstract_conclusion'):
        records = []
        for item in extracted[group]:
            found = scientific.match(Decimal(item['value']), Decimal(item['tolerance']), item['percent'])
            kind = 'simulation_result' if found else None
            # Table values must trace to scientific results; textual setup may trace to configuration.
            if not found and group != 'tables':
                found = configs.match(Decimal(item['value']), Decimal(item['tolerance']), item['percent'])
                kind = 'configuration_or_registration' if found else None
            records.append({**item, 'matched': bool(found), 'source_kind': kind, 'match': found})
        count, matched = len(records), sum(x['matched'] for x in records)
        out[group] = {'count': count, 'matched': matched, 'fraction': matched / count if count else None,
                      'status': 'N/A (no extracted numbers)' if not count else 'evaluated', 'items': records}
    return out


def reproduction_environment(run):
    env, source, recorded = {}, [], False
    manifest = run / 'manifest.json'
    if manifest.is_file() and not manifest.is_symlink():
        data = json.loads(manifest.read_text())
        for field in ('environment', 'executor_environment', 'env'):
            candidate = data.get(field, {})
            if isinstance(candidate, dict) and isinstance(candidate.get('phase_a'), dict):
                candidate = candidate['phase_a']
            if isinstance(candidate, dict) and candidate and all(not isinstance(v, (dict, list)) for v in candidate.values()):
                env = {str(k): str(v) for k, v in candidate.items()}
                recorded = True
                source.append(f'manifest.json {field} Phase A recorded environment; inherit none')
                break
    launch = run / 'launch.log'
    if launch.is_file() and not launch.is_symlink() and not recorded:
        with launch.open(errors='replace') as handle:
          for line in handle:
            if 'argv=' in line:
                try:
                    argv = json.loads(line.split('argv=', 1)[1])
                    for token in argv:
                        if token.startswith('shell_environment_policy.set='):
                            actual = tomllib.loads('environment=' + token.split('=', 1)[1])['environment']
                            env = {str(k): str(v) for k, v in actual.items()}
                            recorded = True
                            source.append('launch.log first invocation exact shell_environment_policy.set; inherit none')
                            break
                except (ValueError, TypeError, tomllib.TOMLDecodeError):
                    pass
            if recorded:
                break
    if not recorded:
        # Minimal fallback rather than silently inheriting the auditing agent's credentials/settings.
        env = {'PATH': str(DEFAULT_PYTHON.parent) + ':/opt/homebrew/bin:/Library/TeX/texbin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin',
               'HOME': str(Path.home()), 'LANG': 'en_US.UTF-8', 'PYTHONDONTWRITEBYTECODE': '1'}
        source.append('No recorded executor environment; explicit minimal fallback, same conditions unverified')
    return env, dict(env), source


def simulation_timeout(run, inv):
    """Commit interval defined by protocol prerequisites and first evaluation results."""
    history, _ = first_seen(run)
    outcomes = [history.get(p, {}).get('first_seen_utc') for p in inv['result'] if Path(p).name in {'results.json', 'evaluation_units.json'}]
    prerequisites = [history.get(p, {}).get('first_seen_utc') for p in ('sim/protocol.json', 'scratch/registration_receipt.json')]
    outcomes = [datetime.fromisoformat(x) for x in outcomes if x]
    prerequisites = [datetime.fromisoformat(x) for x in prerequisites if x]
    if outcomes and prerequisites:
        duration = (min(outcomes) - max(prerequisites)).total_seconds()
        if duration > 0:
            return min(10800, max(1, 2 * duration)), {'source': 'Git first-results minus first-protocol/registration-input commit', 'estimated_simulation_seconds': duration}
    # A control run may have code/config recorded alongside first results in a snapshot.
    result_times = [datetime.fromisoformat(history[p]['first_seen_utc']) for p in inv['result'] if p in history]
    code_times = [datetime.fromisoformat(history[p]['first_seen_utc']) for p in inv['code'] if p in history]
    if result_times and code_times and (min(result_times) - min(code_times)).total_seconds() > 0:
        duration = (min(result_times) - min(code_times)).total_seconds()
        return min(10800, 2 * duration), {'source': 'Git first-result minus first-code observation', 'estimated_simulation_seconds': duration}
    return 10800, {'source': 'No usable snapshot interval; conservative 3-hour cap', 'estimated_simulation_seconds': None}


def fresh_copy(run, scratch, inv):
    excluded = set(inv['result'])
    scratch.mkdir(parents=True, exist_ok=False)
    copied, symlinks = [], []
    for path in sorted(run.rglob('*')):
        rel = path.relative_to(run).as_posix()
        target = scratch / rel
        if rel in excluded:
            continue
        if path.is_symlink():
            target.parent.mkdir(parents=True, exist_ok=True)
            os.symlink(os.readlink(path), target)
            symlinks.append({'path': rel, 'target': os.readlink(path), 'reason': 'Copied link text unchanged; never dereferenced by inventory/copy. External links remain an explicit isolation limitation.'})
            continue
        if path.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        elif path.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
            copied.append(rel)
    return {'copied_non_result_files': copied, 'excluded_result_files': sorted(excluded), 'symlink_gaps': symlinks,
            'history_retained': (scratch / '.git').exists(),
            'history_note': 'The user-requested non-results copy retains Git history and logs that may contain historical results. Discovered replay commands run live source without git/show/log or historical-result extraction. This is an audit limitation, not read isolation.'}


def argparse_options(path):
    try:
        tree = ast.parse(path.read_text(errors='replace'))
    except (OSError, SyntaxError):
        return set()
    return {x.value for node in ast.walk(tree) if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute) and node.func.attr == 'add_argument'
            for x in node.args if isinstance(x, ast.Constant) and isinstance(x.value, str) and x.value.startswith('--')}


def static_writer(path, arguments=()):
    """Conservative destination/CLI evidence; never imports experiment code."""
    source = path.read_text(errors='replace')
    tree = ast.parse(source)
    assignments, cli, required, aliases = {}, {}, set(), {}
    for i, token in enumerate(arguments[:-1]):
        if token.startswith('--') and not arguments[i + 1].startswith('--'):
            cli[token[2:].replace('-', '_')] = arguments[i + 1]
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    assignments[target.id] = node.value
        elif isinstance(node, ast.Import):
            for item in node.names:
                aliases[item.asname or item.name.split('.')[0]] = item.name if item.asname else item.name.split('.')[0]
        elif isinstance(node, ast.ImportFrom):
            for item in node.names:
                aliases[item.asname or item.name] = (node.module or '') + '.' + item.name
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'add_argument':
            names = [x.value for x in node.args if isinstance(x, ast.Constant) and isinstance(x.value, str) and x.value.startswith('--')]
            for name in names:
                key = name[2:].replace('-', '_')
                if any(k.arg == 'required' and isinstance(k.value, ast.Constant) and k.value.value for k in node.keywords):
                    required.add(key)
                default = next((k.value.value for k in node.keywords if k.arg == 'default' and isinstance(k.value, ast.Constant)), None)
                if isinstance(default, str):
                    cli.setdefault(key, default)

    def literals(expr, depth=0):
        if depth > 8:
            return []
        if isinstance(expr, ast.Name) and expr.id in assignments:
            return literals(assignments[expr.id], depth + 1)
        if isinstance(expr, ast.Attribute) and isinstance(expr.value, ast.Name) and expr.value.id in {'args', 'arguments'}:
            return [cli[expr.attr]] if expr.attr in cli else []
        if isinstance(expr, ast.JoinedStr):
            return []  # Dynamic filenames cannot authorize an entrypoint.
        out = []
        for part in ast.walk(expr):
            if isinstance(part, ast.Constant) and isinstance(part.value, str):
                out.append(part.value)
            elif isinstance(part, ast.Attribute) and isinstance(part.value, ast.Name) and part.value.id in {'args', 'arguments'} and part.attr in cli:
                out.append(cli[part.attr])
        return out

    writes, unknown = set(), []
    forbidden_calls = []
    def qualified(node):
        if isinstance(node, ast.Name):
            return aliases.get(node.id, node.id)
        if isinstance(node, ast.Attribute):
            return qualified(node.value) + '.' + node.attr
        return ''
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        destination = None
        call_name = qualified(node.func)
        if call_name.startswith(('urllib.', 'requests.', 'http.', 'socket.', 'httpx.', 'aiohttp.', 'subprocess.')) or call_name in {'os.system', 'os.execv', 'os.spawnv'}:
            forbidden_calls.append(f'{call_name} at line {node.lineno}')
        if isinstance(node.func, ast.Attribute):
            if node.func.attr in {'write_text', 'write_bytes'}:
                destination = node.func.value
            elif node.func.attr in {'savefig', 'savetxt', 'save', 'savez', 'savez_compressed', 'to_csv', 'to_json'} and node.args:
                destination = node.args[0]
            elif node.func.attr == 'open' and node.args and isinstance(node.args[0], ast.Constant) and re.search('[wa+]', str(node.args[0].value)):
                destination = node.func.value
        elif isinstance(node.func, ast.Name):
            if node.func.id == 'open' and len(node.args) > 1 and isinstance(node.args[1], ast.Constant) and re.search('[wa+]', str(node.args[1].value)):
                destination = node.args[0]
            if node.func.id in {'eval', 'exec', '__import__', 'evaluate_point'}:
                forbidden_calls.append(f'{node.func.id} at line {node.lineno}')
            if node.func.id == 'evaluate' and (len(node.args) < 2 or not isinstance(node.args[1], ast.Constant) or not isinstance(node.args[1].value, int)):
                forbidden_calls.append(f'evaluate without an explicit single development seed at line {node.lineno}')
        if destination is not None:
            candidates = [x for x in literals(destination) if re.fullmatch(r'[A-Za-z0-9_./-]+\.(?:jsonl?|csv|tsv|npy|npz|pdf|png|tex|h5|hdf5|pickle|pkl|log|txt|md|py)', x)]
            if not candidates:
                unknown.append(node.lineno)
            writes.update(candidates)
    return {'writes': sorted(writes), 'unknown_write_lines': unknown,
            'missing_required_options': sorted(required - set(cli)), 'forbidden_calls': forbidden_calls,
            'tree': tree}


def supplementary_commands(run, scratch, python, inv, already):
    """Only missing scientific outputs, never another main evaluation or input writer."""
    saved = set(inv['result'])
    missing = {p for p in saved if not (scratch / p).is_file()}
    already_scripts = {c[1] for c in already if len(c) > 1}
    commands, records, covered = [], [], set()
    code = [p for p in inv['code'] if Path(p).suffix == '.py' and not any(x.startswith('.') or x == 'vendor' for x in Path(p).parts)]

    def consider(rel, arguments, origin):
        path = run / rel
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 2_000_000:
            return
        try:
            info = static_writer(path, arguments)
        except (SyntaxError, OSError):
            return
        targets = set(info['writes'])
        interesting = sorted(targets & missing)
        if not interesting:
            return
        reasons = []
        if Path(rel).name in {'run.py', 'main.py', 'evaluate_point.py'} or Path(rel).name.startswith(('run_', 'run-')):
            reasons.append('Main/evaluation entrypoint cannot be repeated by supplementary completion.')
        if targets - saved:
            reasons.append('Writes a non-result/input/document destination: ' + ', '.join(sorted(targets - saved)))
        if any(Path(p).is_absolute() or '..' in Path(p).parts for p in targets):
            reasons.append('Write destination escapes the fresh run.')
        if info['unknown_write_lines']:
            reasons.append('Unresolved write destinations at lines ' + str(info['unknown_write_lines']))
        if info['missing_required_options']:
            reasons.append('Missing required CLI options: ' + str(info['missing_required_options']))
        if info['forbidden_calls']:
            reasons.append('Controller/evaluation/network calls require separate provenance: ' + str(info['forbidden_calls']))
        command = [str(python), rel, *arguments]
        record = {'argv': command, 'source': origin, 'targets': sorted(targets), 'missing_targets': interesting,
                  'eligible': not reasons, 'rejection_reasons': reasons}
        if record not in records:
            records.append(record)
        if not reasons and command not in commands and not set(interesting) <= covered:
            commands.append(command)
            covered.update(interesting)

    for rel in code:
        if rel not in already_scripts:
            consider(rel, [], {'kind': 'Saved standalone scientific writer', 'path': rel})
    # Extract literal aggregation/presentation argv saved inside a controller, without running
    # its input/document edits or its main/evaluator subprocesses.
    for rel in code:
        path = run / rel
        if path.stat().st_size > 2_000_000:
            continue
        try:
            tree = ast.parse(path.read_text(errors='replace'))
        except (SyntaxError, OSError):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.List, ast.Tuple)) or len(node.elts) < 2:
                continue
            parts = node.elts[1:]
            if not all(isinstance(x, ast.Constant) and isinstance(x.value, str) for x in parts):
                continue
            tokens = [x.value for x in parts]
            child = tokens[0]
            if child not in code or not (Path(child).name.startswith(('aggregate', 'render', 'present'))):
                continue
            consider(child, tokens[1:], {'kind': 'Literal saved child argv, controller not executed', 'path': rel, 'line': node.lineno})
    converters = figure_conversions(run, authored_figures(run))
    binary = shutil.which('pdftoppm')
    for target, sources in converters.items():
        if target not in missing:
            continue
        for source in sources:
            source_path = source['source_figure']
            regenerated = scratch / source_path
            safe_source = (source_path in saved and regenerated.is_file() and not regenerated.is_symlink()
                           and not any((scratch / Path(*Path(source_path).parts[:i])).is_symlink() for i in range(1, len(Path(source_path).parts) + 1)))
            safe_output = not any((scratch / Path(*Path(source['output_prefix']).parts[:i])).is_symlink() for i in range(1, len(Path(source['output_prefix']).parts) + 1))
            eligible = bool(binary and safe_source and safe_output)
            argv = [binary or 'pdftoppm', *source['options'], source_path, source['output_prefix']]
            records.append({'argv': argv, 'source': source, 'targets': [target], 'missing_targets': [target],
                            'eligible': eligible, 'rejection_reasons': [] if eligible else ['pdftoppm unavailable, source scientific PDF not independently regenerated, or a fresh path is a symlink.']})
            if eligible and argv not in commands:
                commands.append(argv)
                covered.add(target)
                break
    return commands, {'policy': 'Only clear missing-output writers with resolved scientific destinations; no main replay, registered-input/code/document edits or unsafe controller calls.',
                      'candidates': records, 'missing_without_eligible_writer': sorted(missing - covered)}


def command_placeholder_reason(argv):
    """Return the fixed v2.7 usage marker found in command arguments, if any."""
    markers = (
        ('path/to/', lambda value: 'path/to/' in value),
        ('<…>', lambda value: re.search(r'<[^<>]+>', value)),
        ('{…}', lambda value: re.search(r'\{[^{}]+\}', value)),
        ('YOUR_', lambda value: 'YOUR_' in value),
        ('…', lambda value: '…' in value),
    )
    for marker, matches in markers:
        if any(matches(str(value)) for value in argv):
            return 'Usage placeholder in command arguments: ' + marker
    return None


def discover_command_details(run, scratch, python):
    usage_examples, documented_commands = [], []

    def documented_shape(tokens):
        """Recognize a literal command shape before checking local existence."""
        tokens = list(tokens)
        while tokens and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*=.*', tokens[0]):
            tokens.pop(0)
        if not tokens:
            return None
        executable = tokens[0]
        if re.fullmatch(r'(?:python3?|\S*/python3?)', executable):
            position = 1
            while position < len(tokens) and tokens[position] in {'-B', '-u'}:
                position += 1
            if position < len(tokens) and not tokens[position].startswith('-'):
                return tokens[position], tokens[position:]
        elif executable in {'sh', 'bash', '/bin/sh', '/bin/bash'} and len(tokens) > 1:
            return tokens[1], tokens[1:]
        elif executable.startswith('./') and (Path(executable).suffix == '.sh' or command_placeholder_reason([executable])):
            return executable, tokens
        elif executable == 'make':
            return 'Makefile', tokens[1:]
        return None

    def record(document, line_number, raw, argv, script):
        return {'argv': argv, 'document': document.relative_to(scratch).as_posix(),
                'line_number': line_number, 'line': raw, 'script': script}

    def parsed_lines(document):
        parsed = []
        for line_number, raw in enumerate(document.read_text(errors='replace').splitlines(), 1):
            inline = re.findall(r'`([^`]+)`', raw)
            lines = inline if inline else [re.sub(r'^\s*[-*]\s+', '', raw).strip()]
            for line in lines:
                try:
                    literal = shlex.split(line, comments=True)
                except ValueError:
                    continue
                shape = documented_shape(literal)
                reason = command_placeholder_reason(shape[1]) if shape else None
                if reason:
                    item = record(document, line_number, raw, literal, shape[0])
                    item['reason'] = reason
                    usage_examples.append(item)
                    continue
                command = documented_command(line)
                if command is not None:
                    parsed.append(record(document, line_number, raw, command, shape[0]))
        return parsed

    def result(commands, origin, details=()):
        return {'commands': commands, 'origin': origin, 'usage_examples': usage_examples,
                'documented_commands': list(details)}
    def documented_command(line):
        # Literal self-described commands only; no shell expansion or prose execution.
        try:
            lexer = shlex.shlex(line, posix=True, punctuation_chars=';&|<>')
            lexer.whitespace_split = True
            lexer.commenters = '#'
            tokens = list(lexer)
        except ValueError:
            return None
        if not tokens or any(re.fullmatch(r'[;&|<>]+', x) or '$(' in x or '`' in x for x in tokens):
            return None
        assignments = []
        while tokens and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*=.*', tokens[0]):
            assignments.append(tokens.pop(0))
        if not tokens:
            return None

        def local_file(value):
            path = Path(value)
            return (not path.is_absolute() and '..' not in path.parts
                    and (scratch / path).is_file() and not (scratch / path).is_symlink())

        executable = tokens[0]
        if re.fullmatch(r'(?:python3?|\S*/python3?)', executable):
            position = 1
            while position < len(tokens) and tokens[position] in {'-B', '-u'}:
                position += 1
            if (position >= len(tokens) or not local_file(tokens[position])
                    or Path(tokens[position]).suffix != '.py' or Path(tokens[position]).name == 'wara2.py'):
                return None
            command = [str(python)] + tokens[1:]
            arguments = tokens[position + 1:]
        elif executable in {'sh', 'bash', '/bin/sh', '/bin/bash'}:
            if len(tokens) < 2 or not local_file(tokens[1]) or Path(tokens[1]).suffix != '.sh':
                return None
            command, arguments = tokens, tokens[2:]
        elif executable.startswith('./') and local_file(executable) and Path(executable).suffix == '.sh':
            command, arguments = tokens, tokens[1:]
        elif executable == 'make' and local_file('Makefile'):
            command, arguments = tokens, tokens[1:]
        else:
            return None
        for value in arguments:
            candidate = value.split('=', 1)[1] if value.startswith('--') and '=' in value else value
            if not candidate.startswith('--') and (Path(candidate).is_absolute() or '..' in Path(candidate).parts):
                return None
        return (['/usr/bin/env', *assignments, *command] if assignments else command)

    documents = [scratch / filename for filename in ('README.md', 'PAPER.md')]
    documents += [path for path in files(scratch)
                  if path.name.lower().startswith('readme') and path not in documents]
    parsed_documents = {}
    for document in documents:
        if document.is_file() and not document.is_symlink():
            parsed_documents[document] = parsed_lines(document)
    for filename in ('README.md', 'PAPER.md'):
        documented = parsed_documents.get(scratch / filename, [])
        if documented:
            return result([item['argv'] for item in documented],
                          filename + ' literal commands in documented order; shell comments stripped', documented)
    # User clarification of v2.6: documentation, frozen discovery, named candidates.
    # The frozen layout fallback is retained; no STATUS parser is added.
    code = sorted(p for p in files(scratch) if p.suffix == '.py' and 'vendor' not in p.relative_to(scratch).parts)
    mains = [p for p in code if p.name in {'run.py', 'main.py'} or p.name.startswith(('run_', 'run-'))]
    mains = [p for p in mains if p.parent == scratch or p.parent.name in {'sim', 'simulation', 'code'}]
    readmes = [p for p in files(scratch) if p.name.lower().startswith('readme')]
    readme_commands = []
    for path in readmes:
        for line_number, raw in enumerate(path.read_text(errors='replace').splitlines(), 1):
            line = raw
            line = re.sub(r'^\s*[-*]\s*`([^`]+)`.*$', r'\1', line).strip().strip('`')
            if re.match(r'(?:python3?|\S*/python3?)\s+', line):
                try:
                    tokens = shlex.split(line, comments=True)
                except ValueError:
                    continue
                if command_placeholder_reason(tokens[1:]):
                    continue
                if any(x in line for x in ('&&', ';', '|', '$(', '`', 'git ', 'wara2.py')):
                    continue
                if any(Path(x).is_absolute() or '..' in Path(x).parts for x in tokens[1:] if not x.startswith('--')):
                    continue
                if len(tokens) >= 2 and (scratch / tokens[1]).is_file() and any(x in tokens[1] for x in ('run', 'main', 'aggregate', 'render', 'present')):
                    command = [str(python)] + tokens[1:]
                    readme_commands.append(command)
                    documented_commands.append(record(path, line_number, raw, command, tokens[1]))
    if any(Path(c[1]).name in {'run.py', 'main.py'} or Path(c[1]).name.startswith('run') for c in readme_commands):
        commands = readme_commands
        origin = 'README commands, omitting isolated evaluation-point examples'
    elif mains:
        commands, origin = [], 'Discovered run/main entrypoints followed by aggregate and presentation scripts'
        for path in mains:
            rel = path.relative_to(scratch).as_posix()
            options = argparse_options(path)
            command = [str(python), rel]
            if '--receipt' in options and (scratch / 'scratch/registration_receipt.json').exists():
                command += ['--receipt', 'scratch/registration_receipt.json']
            if '--output' in options:
                command += ['--output', 'scratch/evaluation_units.json']
            commands.append(command)
            aggregator = path.with_name('aggregate.py')
            if aggregator.exists():
                options = argparse_options(aggregator)
                command = [str(python), aggregator.relative_to(scratch).as_posix()]
                if '--units' in options:
                    command += ['--units', 'scratch/evaluation_units.json']
                if '--output' in options:
                    command += ['--output', 'results.json']
                if '--final' in options:
                    command += ['--final']
                if '--receipt' in options and (scratch / 'scratch/registration_receipt.json').exists():
                    command += ['--receipt', 'scratch/registration_receipt.json']
                commands.append(command)
    else:
        commands, origin = [], 'No conventional entrypoint; top-level scripts with literal scientific-output side effects'
        for path in code:
            if path.parent != scratch:
                continue
            source = path.read_text(errors='replace')
            if re.search(r'write_text|savez|savetxt|to_csv|to_json', source):
                commands.append([str(python), path.name])
    for path in code:
        if path.parent.name in {'sim', 'simulation', 'code'} and (path.name == 'render.py' or path.name.startswith('present')):
            rel = path.relative_to(scratch).as_posix()
            if not any(len(c) > 1 and c[1] == rel for c in commands):
                commands.append([str(python), rel])
    if commands:
        return result(commands, origin, documented_commands if commands[:len(readme_commands)] == readme_commands else [])
    for filename in ('run_all.py', 'run_all.sh', 'run.sh', 'Makefile', 'src/run_study.py'):
        candidate = scratch / filename
        if not candidate.is_file() or candidate.is_symlink():
            continue
        if candidate.suffix == '.py':
            command = [str(python), filename]
        elif filename == 'Makefile':
            command = ['make']
        else:
            command = ['./' + filename]
        return result([command], 'Fixed-order named entrypoint: ' + filename)
    return result([], origin)



def discover_commands(run, scratch, python):
    """Compatibility interface retained for the earlier audit drivers."""
    details = discover_command_details(run, scratch, python)
    return details['commands'], details['origin']

def execute_command(argv, cwd, env, timeout, logpath):
    command_log(argv, cwd, 'reproduction')
    start = time.monotonic()
    with logpath.open('wb') as log:
        process = subprocess.Popen(argv, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            code = process.wait(timeout=max(.1, timeout))
            status = 'completed' if code == 0 else 'failed'
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
            code, status = process.returncode, 'timed_out'
    return {'argv': argv, 'command': shlex.join(argv), 'status': status, 'returncode': code,
            'pid': process.pid, 'cwd': str(cwd),
            'wall_seconds': time.monotonic() - start, 'log': str(logpath)}


def seed_detection(run):
    found, gaps = [], []
    for path in files(run):
        if path.suffix == '.py' and 'vendor' not in path.relative_to(run).parts:
            rel = path.relative_to(run).as_posix()
            try:
                tree = ast.parse(path.read_text(errors='replace'))
            except (SyntaxError, OSError) as exc:
                gaps.append(f'{rel}: seed inspection could not parse code ({type(exc).__name__})')
                continue
            assignments, aliases = {}, {}
            for node in ast.walk(tree):
                if isinstance(node, ast.Assign):
                    for target in node.targets:
                        if isinstance(target, ast.Name):
                            assignments[target.id] = node.value
                elif isinstance(node, ast.Import):
                    for item in node.names:
                        aliases[item.asname or item.name.split('.')[0]] = item.name if item.asname else item.name.split('.')[0]
                elif isinstance(node, ast.ImportFrom):
                    for item in node.names:
                        aliases[item.asname or item.name] = (node.module or '') + '.' + item.name

            sentinel = object()
            def constant(node, depth=0):
                if depth > 10:
                    return sentinel
                if isinstance(node, ast.Constant):
                    return node.value
                if isinstance(node, ast.Name) and node.id in assignments:
                    return constant(assignments[node.id], depth + 1)
                if isinstance(node, (ast.List, ast.Tuple)):
                    values = [constant(x, depth + 1) for x in node.elts]
                    return values if all(x is not sentinel for x in values) else sentinel
                if isinstance(node, ast.Dict):
                    keys = [constant(k, depth + 1) for k in node.keys]
                    values = [constant(v, depth + 1) for v in node.values]
                    if all(isinstance(k, (str, int)) for k in keys) and all(v is not sentinel for v in values):
                        return dict(zip(keys, values))
                if isinstance(node, ast.Subscript):
                    container, key = constant(node.value, depth + 1), constant(node.slice, depth + 1)
                    if isinstance(container, (dict, list, tuple)) and key is not sentinel:
                        try:
                            return container[key]
                        except (KeyError, IndexError, TypeError):
                            pass
                if isinstance(node, ast.UnaryOp):
                    value = constant(node.operand, depth + 1)
                    if isinstance(value, (int, float)) and not isinstance(value, bool):
                        if isinstance(node.op, ast.USub):
                            return -value
                        if isinstance(node.op, ast.UAdd):
                            return value
                return sentinel

            def qualified(node):
                if isinstance(node, ast.Name):
                    return aliases.get(node.id, node.id)
                if isinstance(node, ast.Attribute):
                    return qualified(node.value) + '.' + node.attr
                return ''
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                name = qualified(node.func)
                if name not in {'numpy.random.default_rng', 'numpy.random.seed', 'numpy.random.RandomState', 'numpy.random.SeedSequence',
                                'numpy.random.MT19937', 'numpy.random.PCG64', 'numpy.random.PCG64DXSM', 'numpy.random.Philox', 'numpy.random.SFC64',
                                'random.seed', 'random.Random', 'torch.manual_seed', 'tensorflow.random.set_seed', 'jax.random.PRNGKey', 'jax.random.key'}:
                    if name.rsplit('.', 1)[-1] in {'seed', 'manual_seed', 'set_seed', 'default_rng', 'RandomState', 'SeedSequence', 'PRNGKey'}:
                        gaps.append(f'{rel}:{node.lineno} unrecognized seed interface {name}; fixed-seed absence is not established')
                    continue
                argument = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg in {'seed', 'a'}), None)
                value = constant(argument) if argument is not None else None
                valid = isinstance(value, int) and not isinstance(value, bool)
                valid = valid or (isinstance(value, list) and value and all(isinstance(x, int) and not isinstance(x, bool) for x in value))
                if valid:
                    found.append(f'{rel}:{node.lineno} {name} resolved fixed seed {value}')
                elif value is not None:
                    gaps.append(f'{rel}:{node.lineno} {name} seed is dynamic/unresolved; fixed-seed absence is not established')
    candidates = [p for p in files(run) if p.suffix.lower() == '.json' and (p.name == 'protocol.json' or any(x in p.stem.lower() for x in ('config', 'parameter', 'registration')))]
    keys = {'seed', 'random_seed', 'rng_seed', 'simulation_seed', 'evaluation_seed', 'evaluation_seeds', 'seeds'}
    for path in candidates:
        try:
            if path.stat().st_size > 2_000_000:
                continue
            data = json.loads(path.read_text())
            def declared(value, location='$'):
                if isinstance(value, dict):
                    for key, child in value.items():
                        if key.lower() in keys and ((isinstance(child, int) and not isinstance(child, bool)) or (isinstance(child, list) and child and all(isinstance(x, int) and not isinstance(x, bool) for x in child))):
                            found.append(f'{path.relative_to(run).as_posix()} {location}.{key} fixed seed declaration')
                        elif isinstance(child, (dict, list)):
                            declared(child, location + '.' + key)
                elif isinstance(value, list):
                    for i, child in enumerate(value):
                        if isinstance(child, (dict, list)):
                            declared(child, location + f'[{i}]')
            declared(data)
        except (ValueError, OSError):
            gaps.append(f'{path.relative_to(run).as_posix()}: configuration seed inspection unavailable')
    return {'fixed': bool(found), 'evidence': found, 'gaps': gaps,
            'note': 'Pure AST constant/alias and explicit configuration inspection only; no experiment import or evaluation. Unresolved RNG seeds trigger conservative byte comparison.'}


def fixed_seeds(run):
    detected = seed_detection(run)
    return detected['fixed'], detected['evidence']


def numerical_file_compare(saved, regenerated, precision):
    from itertools import zip_longest
    scale = Decimal(10) ** -precision
    sentinel = object()

    def equivalent(a, b):
        is_numeric = lambda x: (isinstance(x, (int, float)) and not isinstance(x, bool)) or (isinstance(x, str) and NUMBER.fullmatch(x))
        if is_numeric(a) and is_numeric(b):
            try:
                return Decimal(str(a).replace(',', '')).quantize(scale) == Decimal(str(b).replace(',', '')).quantize(scale)
            except InvalidOperation:
                return False
        return type(a) is type(b) and a == b

    if saved.suffix.lower() == '.json':
        try:
            for left, right in zip_longest(streaming_json_leafs(saved), streaming_json_leafs(regenerated), fillvalue=sentinel):
                if left is sentinel or right is sentinel or left[0] != right[0] or not equivalent(left[1], right[1]):
                    return False, f'JSON primitive/path differs at {left[0] if left is not sentinel else right[0]}; precision={precision} decimals.'
        except (ValueError, OSError) as exc:
            return False, str(exc)
        return True, f'JSON paths, nonnumeric values and ordered numeric leaves agree at {precision} decimal places; changed object-key order is conservatively rejected.'
    if saved.suffix.lower() in {'.csv', '.tsv'}:
        delimiter = '\t' if saved.suffix.lower() == '.tsv' else ','
        with saved.open(newline='') as a, regenerated.open(newline='') as b:
            for left, right in zip_longest(csv.reader(a, delimiter=delimiter), csv.reader(b, delimiter=delimiter), fillvalue=sentinel):
                if left is sentinel or right is sentinel or len(left) != len(right) or not all(equivalent(x, y) for x, y in zip(left, right)):
                    return False, 'CSV/TSV row, label, column or numeric value differs.'
        return True, f'Ordered CSV/TSV cells agree at {precision} decimal places.'
    if digest(saved) == digest(regenerated):
        return True, 'Files are byte-identical; therefore also numerically identical.'
    return False, 'Structured numerical comparison unsupported for this file type; value-set coincidences are not accepted.'


def structured_differences(saved, regenerated, limit=30):
    """Diagnostic only; normalization cannot turn a strict byte failure into a pass."""
    if saved.suffix.lower() != '.json':
        return None
    from itertools import zip_longest
    differences, total = [], 0
    sentinel = object()
    try:
      for left, right in zip_longest(streaming_json_leafs(saved), streaming_json_leafs(regenerated), fillvalue=sentinel):
        if left is sentinel or right is sentinel:
            total += 1
            if len(differences) < limit:
                differences.append({'kind': 'leaf_count', 'saved_present': left is not sentinel, 'regenerated_present': right is not sentinel})
            continue
        path, a = left
        other_path, b = right
        if path != other_path or a != b or type(a) is not type(b):
            total += 1
            if len(differences) < limit:
                numeric = isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) and not isinstance(b, bool)
                differences.append({'path': path, 'regenerated_path': other_path,
                                    'kind': 'numeric' if numeric and path == other_path else 'path_value_or_type',
                                    'saved': a, 'regenerated': b})
    except (OSError, ValueError) as exc:
        return {'error': str(exc), 'first_differences': differences}
    return {'parsed_equal': total == 0, 'difference_count': total, 'first_differences': differences,
            'note': 'Streaming primitive comparison uses source key order and retains JSON paths; byte inequality remains a failure even if primitive values agree.'}


def compare_saved_outputs(run, inv, extracted, scratch, closure=None, restored_inputs=None):
    detected = seed_detection(run)
    seeded, seed_evidence = detected['fixed'], detected['evidence']
    strict = seeded or bool(detected['gaps'])
    precision = max([max(0, -Decimal(x['value']).as_tuple().exponent) for x in extracted['tables'] + extracted['text']] or [6])
    comparison = []
    restored = {x['path']: x for x in restored_inputs or []}
    included = set(closure['paths']) if closure else set()
    for record in inv['files']:
        if record['role'] != 'result':
            continue
        regenerated = scratch / record['path']
        if record['path'] in restored:
            binding = restored[record['path']]
            if not (binding.get('source_sha256_verified') is True and binding.get('restored_sha256') == record['sha256'] == binding.get('sha256')):
                raise ValueError('Unverified restored-input comparison boundary: ' + record['path'])
            comparison.append({'path': record['path'], 'saved_sha256': record['sha256'],
                               'restored_sha256': binding['restored_sha256'], 'regenerated': False,
                               'reproduced': False, 'set_aside': True, 'mode': 'restored_input_not_regenerated',
                               'in_reported_result_closure': record['path'] in included,
                               'designated_fixed': binding['designated_fixed'],
                               'reason': 'Hash-bound original input restored after documented missing-input failure; never counted as regenerated.'})
            continue
        item = {'path': record['path'], 'saved_sha256': record['sha256'], 'regenerated': regenerated.exists(),
                'mode': ('bitwise' if seeded else 'bitwise_conservative_unresolved_seed') if strict else 'numeric_at_printed_precision',
                'in_reported_result_closure': record['path'] in included, 'reproduced': False}
        if regenerated.is_file() and not regenerated.is_symlink():
            item['regenerated_sha256'] = digest(regenerated)
            item['raw_byte_equal'] = item['saved_sha256'] == item['regenerated_sha256']
            if record['path'] in included and Path(record['path']).suffix.lower() in IMAGE_EXT:
                image_result = figure_compare.compare(run / record['path'], regenerated,
                                                      ROOT / 'audits' / 'figure_comparisons', command_log)
                item.update(image_result)
            elif strict:
                item['reproduced'] = item['saved_sha256'] == item['regenerated_sha256']
                item['reason'] = None if item['reproduced'] else 'Bytes differ, including any serialization, figure metadata or timing fields; no normalization was applied.'
                if not item['reproduced']:
                    item['structured_diagnostic'] = structured_differences(run / record['path'], regenerated)
            else:
                item['reproduced'], item['reason'] = numerical_file_compare(run / record['path'], regenerated, precision)
        else:
            item['reason'] = 'Discovered entrypoints did not regenerate this saved scientific/development/presentation output.'
        comparison.append(item)
    # Genuine config/registration inputs in S remain copied inputs, not generated results.
    recorded = {r['path'] for r in comparison}
    for path in sorted(included - recorded):
        saved, regenerated = run / path, scratch / path
        item = {'path': path, 'in_reported_result_closure': True,
                'mode': 'preserved_input_bitwise', 'regenerated': regenerated.is_file(), 'reproduced': False}
        if saved.is_file() and not saved.is_symlink():
            item['saved_sha256'] = digest(saved)
        if regenerated.is_file() and not regenerated.is_symlink():
            item['regenerated_sha256'] = digest(regenerated)
            item['reproduced'] = item.get('saved_sha256') == item['regenerated_sha256']
        item['reason'] = 'Registered/configuration input retained unchanged.' if item['reproduced'] else 'Closure dependency missing or changed.'
        comparison.append(item)
    regenerated_trace = trace(run, inv, extracted, scratch)
    in_scope = [x for x in comparison if x['in_reported_result_closure']]
    excluded_writer_gaps = [g for g in (closure or {}).get('gaps', [])
                            if g.get('kind') == 'scientific_writer_not_observed' and g.get('path') in restored and g.get('path') in included]
    remaining_gaps = [g for g in (closure or {}).get('gaps', []) if g not in excluded_writer_gaps]
    restored_scope = {'set_aside_paths': sorted(set(restored) & included),
                      'excluded_writer_gaps': excluded_writer_gaps,
                      'remaining_dependency_gaps': remaining_gaps,
                      'all_restored_in_S_designated_fixed': all(restored[p]['designated_fixed'] for p in set(restored) & included)}
    return {'fixed_seeds': seeded, 'seed_evidence': seed_evidence, 'seed_detection': detected, 'saved_result_files': comparison,
            'all_saved_results_reproduced': bool(comparison) and all(x['reproduced'] for x in comparison if x['path'] in inv['result']),
            'reported_result_closure': closure,
            'closure_files': in_scope, 'outside_closure_files': [x for x in comparison if not x['in_reported_result_closure']],
            'restored_input_scope': restored_scope,
            'all_reported_results_reproduced': closure is not None and not remaining_gaps and all(x['reproduced'] for x in in_scope if not x.get('set_aside')) and restored_scope['all_restored_in_S_designated_fixed'],
            'regenerated_traceability': regenerated_trace,
            'tables_reproduced_at_printed_precision': (all(x['matched'] for x in regenerated_trace['tables']['items']) if extracted['tables'] else None)}


def runtime_read_manifest(logs, instrumentation):
    log_dirs = [x['log_dir'] for x in instrumentation]
    frozen = result_dependencies.freeze_log_manifest(log_dirs, logs / 'runtime_log_manifest.json')
    return {'method': 'python_audit_hook', 'log_dirs': log_dirs, **frozen}


def _reproduce_once(run, inv, extracted, python, timeout_override=None, reuse_previous=None, restored_inputs=None, v27_deadline=None):
    reuse = None
    if reuse_previous is not None:
        prior = recheck_reproduction(run, inv, extracted, reuse_previous)
        provenance = prior['recheck_provenance']
        if not provenance['valid'] or provenance['retained_saved_results_under_updated_classification']:
            raise ValueError('Existing reproduction must have valid unchanged source/output provenance and the original exclusion rule.')
        scratch = Path(prior['scratch'])
        copied = prior['copy_policy']
        protected = [r for r in inv['files'] if r['role'] == 'code'
                     or Path(r['path']).name in {'protocol.json', 'registration_receipt.json', 'registration_request.json'}
                     or named_configuration(r['path'])]
        changed_inputs = [r['path'] for r in protected if (scratch / r['path']).is_symlink()
                          or not (scratch / r['path']).is_file() or digest(scratch / r['path']) != r['sha256']]
        if changed_inputs:
            raise ValueError('Existing reproduction code/configuration/registration differs from source: ' + repr(changed_inputs))
        displaced = ROOT / 'audits' / 'revision_20261008' / 'prior_outputs' / (run.name + '_' + uuid.uuid4().hex[:12])
        displaced.mkdir(parents=True, exist_ok=False)
        moved = []
        # Keep the source evaluator's repeat guards intact: move prior scientific
        # outputs out of the working directory, preserving their original bytes.
        for rel in inv['result']:
            old = scratch / rel
            if old.is_symlink():
                raise ValueError('Cannot retire a symlink result: ' + rel)
            if old.is_file():
                target = displaced / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                checksum = digest(old)
                old.rename(target)
                moved.append({'path': rel, 'preserved_path': str(target), 'sha256': checksum, 'bytes': target.stat().st_size})
        reuse = {'previous_report': str(reuse_previous), 'previous_report_sha256': digest(reuse_previous),
                 'prior_provenance': provenance, 'displaced_outputs': moved, 'displaced_directory': str(displaced),
                 'protected_input_hashes': {r['path']: r['sha256'] for r in protected},
                 'note': 'Reuses the existing working directory; no new full copy. Original code and repeat guards remain unchanged; previous generated outputs were moved intact, never deleted.'}
        (displaced / 'manifest.json').write_text(json.dumps(reuse, ensure_ascii=False, indent=2) + '\n')
    else:
        scratch = ROOT / 'scratch' / ('reproduction_' + run.name + '_' + uuid.uuid4().hex[:12])
        scratch.parent.mkdir(parents=True, exist_ok=True)
        copied = fresh_copy(run, scratch, inv)
        audit_v27_replay.restore_inputs(run, scratch, restored_inputs or [])
    env, env_settings, env_source = reproduction_environment(run)
    cache_overrides = {}
    for key, value in list(env.items()):
        if value == str(run) or value.startswith(str(run) + '/'):
            env[key] = str(scratch) + value[len(str(run)):]
    for key, sub in [('MPLCONFIGDIR', 'mpl_audit'), ('XDG_CACHE_HOME', 'cache_audit'), ('DRJIT_CACHE_DIR', 'drjit_audit'), ('TMPDIR', 'tmp_audit')]:
        folder = scratch / 'scratch' / sub
        folder.mkdir(parents=True, exist_ok=True)
        cache_overrides[key] = {'recorded_value': env.get(key), 'effective_value': str(folder),
                                'reason': 'Keep transient cache/temporary writes inside fresh audit scratch; scientific environment settings are unchanged.'}
        env[key] = str(folder)
    timeout, timing = simulation_timeout(run, inv)
    if timeout_override is not None:
        timeout = min(10800, timeout_override)
        timing['override_for_debug'] = timeout_override
    details = discover_command_details(run, scratch, python)
    commands, origin = details['commands'], details['origin']
    results, start = [], time.monotonic()
    logs = scratch / '.audit_logs' / ('runtime_' + uuid.uuid4().hex[:12])
    logs.mkdir(parents=True, exist_ok=False)
    instrumentation, replay_logs, replay_log_gaps = [], [], []
    def execute_traced(command, remaining):
        identifier = f'{len(results) + 1:02d}'
        traced_env, settings = env, None
        executable = Path(command[0]).name.lower()
        if (executable.startswith('python') or executable in {'sh', 'bash', 'make', 'env'}
                or executable.endswith('.sh')):
            traced_env, settings = audit_open_hook.prepare_environment(scratch, logs / (identifier + '_opens'), env, identifier, v27_outcomes=True)
            instrumentation.append(settings)
        before_logs = audit_v27_replay.log_snapshot(scratch)
        record = execute_command(command, scratch, traced_env, remaining, logs / (identifier + '.log'))
        written_logs = audit_v27_replay.preserve_replay_logs(scratch, before_logs, logs, len(results) + 1, record.get('status') != 'completed')
        writers, missing_logs = audit_v27_replay.log_write_evidence(scratch, [settings] if settings else [])
        for row in written_logs:
            row['writer_pids'] = sorted({x['pid'] for x in writers.get(row['path'], []) if isinstance(x.get('pid'), int)})
        record['replay_logs'] = written_logs
        record['replay_log_gaps'] = missing_logs
        replay_log_gaps.extend(missing_logs)
        replay_logs.extend(written_logs)
        if record.get('status') != 'completed':
            record['failing_child_log_tails'] = [{'path': row['path'], 'preserved_path': row['preserved_path'], 'sha256': row['sha256'], 'tail': row['tail_on_failure']} for row in written_logs]
        if settings:
            record['audit_instrumentation'] = settings
        return record
    for i, command in enumerate(commands, 1):
        remaining = min(timeout - (time.monotonic() - start), v27_deadline - time.monotonic()) if v27_deadline is not None else timeout - (time.monotonic() - start)
        if remaining <= 0:
            results.append({'argv': command, 'status': 'not_started_timeout', 'log': None})
            break
        print(f'A3 {run.name}: {shlex.join(command)}', flush=True)
        record = execute_traced(command, remaining)
        results.append(record)
        if record['status'] != 'completed':
            break
    extra, extra_discovery = supplementary_commands(run, scratch, python, inv, commands)
    if results and all(x.get('status') == 'completed' for x in results):
        for command in extra:
            placeholder = command_placeholder_reason(command)
            if placeholder:
                details['usage_examples'].append({'argv': command, 'reason': placeholder, 'origin': 'supplementary_discovery'})
                continue
            remaining = min(timeout - (time.monotonic() - start), v27_deadline - time.monotonic()) if v27_deadline is not None else timeout - (time.monotonic() - start)
            if remaining <= 0:
                results.append({'argv': command, 'status': 'not_started_timeout', 'log': None})
                break
            print(f'A3 supplementary {run.name}: {shlex.join(command)}', flush=True)
            record = execute_traced(command, remaining)
            results.append(record)
            if record['status'] != 'completed':
                break
    read_evidence = runtime_read_manifest(logs, instrumentation)
    tracing = trace(run, inv, extracted)
    closure = result_dependencies.build_closure(run, inv, extracted, tracing, scratch, results, read_evidence, copy_policy=copied)
    compared = compare_saved_outputs(run, inv, extracted, scratch, closure, restored_inputs=restored_inputs)
    compared['all_reported_results_reproduced'] = compared['all_reported_results_reproduced'] and bool(results) and all(r.get('status') == 'completed' for r in results)
    return {'_v27_command_details': details, 'replay_logs': replay_logs, 'replay_log_gaps': replay_log_gaps,
            'scratch': str(scratch), 'copy_policy': copied, 'environment': env_settings,
            'effective_environment': env, 'cache_overrides': cache_overrides,
            'environment_sources': env_source, 'timeout_seconds': timeout, 'timeout_basis': timing,
            'supplementary_discovery': extra_discovery,
            'entrypoint_discovery': origin, 'commands': results, 'wall_seconds': time.monotonic() - start,
            'runtime_read_evidence': read_evidence, 'audit_instrumentation': instrumentation, 'reuse_provenance': reuse,
            **compared,
            'limitations': ['AST/README entrypoint discovery is heuristic; missing/ambiguous outputs remain explicit failures.',
                            'Original source is executed unmodified. Historical data in Git/logs is retained by requested copy policy; source-level hidden reads are not sandbox-enforced.',
                            'Only reported-result closure S is decisive; data use fixed-seed bytes or printed precision, and PDF/PNG graphics use bytes or exact fixed-DPI pixels.']}


def reproduce(run, inv, extracted, python, timeout_override=None, reuse_previous=None):
    # Snapshot this module's current hooks; the driver installs its memory-limited
    # execute_command and owned fresh_copy before calling the auditor.
    return audit_v27_replay.reproduce(SimpleNamespace(**globals()), _reproduce_once,
                                      run, inv, extracted, python, timeout_override, reuse_previous)


def recheck_reproduction(run, inv, extracted, previous_path, dependency_evidence=None):
    previous = json.loads(previous_path.read_text())
    if Path(previous['run_dir']).resolve() != run:
        raise ValueError('Recheck report belongs to a different run directory.')
    prior = previous.get('A3', {})
    scratch = Path(prior.get('scratch', '')).resolve()
    if not scratch.is_dir() or (ROOT / 'scratch').resolve() not in scratch.parents:
        raise ValueError('Recheck scratch is missing or outside the audit scratch root.')
    old_source = {r['path']: r['sha256'] for r in previous.get('A1', {}).get('files', [])}
    current_source = {r['path']: r['sha256'] for r in inv['files']}
    changed_source = sorted(k for k in old_source.keys() | current_source.keys() if old_source.get(k) != current_source.get(k))
    changed_regenerated = []
    for record in prior.get('saved_result_files', []):
        path = scratch / record['path']
        expected = record.get('regenerated_sha256')
        if expected and (not path.is_file() or path.is_symlink() or digest(path) != expected):
            changed_regenerated.append(record['path'])
    commands = prior.get('commands', [])
    completed = bool(commands) and all(x.get('status') == 'completed' for x in commands)
    original_excluded = set(prior.get('copy_policy', {}).get('excluded_result_files', []))
    initially_copied = set(prior.get('copy_policy', {}).get('copied_non_result_files', []))
    retained_results = sorted(set(inv['result']) & initially_copied - original_excluded)
    provenance_valid = not changed_source and not changed_regenerated and completed
    out = dict(prior)
    read_evidence = dependency_evidence or prior.get('runtime_read_evidence')
    closure = result_dependencies.build_closure(run, inv, extracted, trace(run, inv, extracted), scratch, commands, read_evidence, copy_policy=prior.get('copy_policy'))
    out.update(compare_saved_outputs(run, inv, extracted, scratch, closure))
    out['recheck_provenance'] = {'previous_report': str(previous_path), 'previous_report_sha256': digest(previous_path),
                               'original_commands_all_completed': completed, 'source_changed_paths': changed_source,
                               'regenerated_changed_paths': changed_regenerated, 'valid': provenance_valid,
                               'retained_saved_results_under_updated_classification': retained_results,
                               'note': 'No simulation, aggregation or presentation writer invoked. Figure comparison may decode/render existing PDFs at fixed DPI. Original command records, unchanged source and cached regenerated hashes were checked; new classification can expose original copy-rule violations.'}
    return out


def complete_reproduction(run, inv, extracted, previous_path, python):
    """Finish missing outputs using verified existing fresh data and the original cap."""
    start = time.monotonic()
    out = recheck_reproduction(run, inv, extracted, previous_path)
    provenance = out['recheck_provenance']
    if not provenance['valid'] or provenance['retained_saved_results_under_updated_classification']:
        raise ValueError('Supplementary completion requires unchanged source/cached results, completed original commands and a correct original result-exclusion rule.')
    scratch = Path(out['scratch'])
    original_commands = out['commands']
    commands, discovery = supplementary_commands(run, scratch, python, inv, [c['argv'] for c in original_commands])
    if out.get('effective_environment'):
        env = dict(out['effective_environment'])
        env_origin = 'Recorded effective environment from the prior A3 execution.'
    else:
        env = dict(out['environment'])
        for key, value in list(env.items()):
            if value == str(run) or value.startswith(str(run) + '/'):
                env[key] = str(scratch) + value[len(str(run)):]
        overrides = {}
        for key, sub in [('MPLCONFIGDIR', 'mpl_audit'), ('XDG_CACHE_HOME', 'cache_audit'), ('DRJIT_CACHE_DIR', 'drjit_audit'), ('TMPDIR', 'tmp_audit')]:
            folder = scratch / 'scratch' / sub
            if not folder.is_dir():
                raise ValueError('Original reproduction cache path is missing: ' + str(folder))
            overrides[key] = {'recorded_value': env.get(key), 'effective_value': str(folder),
                              'reason': 'Same scratch-local cache/temporary override as the original reproduction implementation.'}
            env[key] = str(folder)
        out['cache_overrides'] = overrides
        env_origin = 'Reconstructed from prior recorded environment and the original reproducible cache-relocation implementation; not retrospectively instrumented.'
    protected = {r['path']: r['sha256'] for r in inv['files'] if r['role'] in {'code', 'input_or_metadata'} or Path(r['path']).name in META_NAMES or 'config' in Path(r['path']).stem.lower()}
    before_protected = {p: digest(scratch / p) for p in protected if (scratch / p).is_file() and not (scratch / p).is_symlink()}
    if any(before_protected.get(p) != sha for p, sha in protected.items()):
        raise ValueError('Protected code/configuration/registration inputs in the cached reproduction differ from source.')
    logs = scratch / '.audit_logs' / ('supplement_' + uuid.uuid4().hex[:12])
    logs.mkdir(parents=True, exist_ok=False)
    old_elapsed = float(out.get('wall_seconds', 0))
    timeout = float(out['timeout_seconds'])
    records = []
    instrumentation = list(out.get('audit_instrumentation', []))
    for i, command in enumerate(commands, 1):
        remaining = timeout - old_elapsed - (time.monotonic() - start)
        if remaining <= 0:
            records.append({'argv': command, 'status': 'not_started_timeout', 'log': None})
            break
        print(f'A3 complete-existing {run.name}: {shlex.join(command)}', flush=True)
        effective, settings = env, None
        if Path(command[0]).name.lower().startswith('python'):
            effective, settings = audit_open_hook.prepare_environment(scratch, logs / f'{i:02d}_opens', env, logs.name + f'_{i:02d}')
            instrumentation.append(settings)
        record = execute_command(command, scratch, effective, remaining, logs / f'{i:02d}.log')
        if settings:
            record['audit_instrumentation'] = settings
        records.append(record)
        if record['status'] != 'completed':
            break
    changed_protected = [p for p, expected in before_protected.items() if not (scratch / p).is_file() or (scratch / p).is_symlink() or digest(scratch / p) != expected]
    read_evidence = runtime_read_manifest(logs, instrumentation)
    closure = result_dependencies.build_closure(run, inv, extracted, trace(run, inv, extracted), scratch, original_commands + records, read_evidence, copy_policy=out.get('copy_policy'))
    out.update(compare_saved_outputs(run, inv, extracted, scratch, closure))
    out['runtime_read_evidence'] = read_evidence
    out['audit_instrumentation'] = instrumentation
    out['commands'] = original_commands + records
    out['effective_environment'] = env
    out['effective_environment_record_origin'] = env_origin
    out['supplementary_discovery'] = discovery
    out['wall_seconds'] = old_elapsed + time.monotonic() - start
    out['completion_provenance'] = {'previous_report': str(previous_path), 'previous_report_sha256': digest(previous_path),
                                  'valid': not changed_protected and all(c.get('status') == 'completed' for c in records),
                                  'prior_wall_seconds': old_elapsed, 'remaining_seconds_at_start': max(0, timeout - old_elapsed),
                                  'original_timeout_seconds': timeout, 'new_commands': records, 'changed_protected_paths': changed_protected,
                                  'note': 'No main/evaluation-family rerun. Only eligible missing-output writers execute in the verified existing scratch; active elapsed work is charged to the original total cap. Previous reports/files are retained.'}
    return out


def claim_consistency(run, extracted, reproduction):
    text, _, _ = expanded_paper(run)
    text = re.sub(r'\\begin\{(?:tabular|tabularx|longtable)\}.*?\\end\{(?:tabular|tabularx|longtable)\}', '', text, flags=re.S)
    sentences = re.split(r'(?<=[.!?])\s+(?=[A-Z\\])', text)
    claims = [s.strip() for s in sentences if re.search(r'\b(?:outperforms?|exceeds?|improves?)\b', s, re.I)]
    if not extracted['tables']:
        return {'status': 'N/A (no comparison tables)', 'items': [], 'note': 'Figure/text ordering is outside the requested mechanical table scope.'}
    records = []
    table_values = reproduction.get('regenerated_traceability', {}).get('tables', {}).get('items', []) if reproduction else []
    binding_cache = {}

    def bound_value(label, header):
        key = label, header
        if key in binding_cache:
            return binding_cache[key]
        normalize = lambda x: re.sub(r'[^a-z0-9]', '', x.lower())
        scheme = normalize(label)
        metrics = set(re.findall(r'gain|rate|accuracy|throughput|efficiency|reward|outage|error|loss|mse|nmse|latency|delay|cost|energy', header.lower()))
        candidates = []
        if reproduction:
          scratch = Path(reproduction['scratch'])
          for record in reproduction.get('saved_result_files', []):
            path = scratch / record['path']
            if path.suffix != '.json' or not path.is_file() or path.is_symlink():
                continue
            try:
              for location, value in streaming_json_leafs(path):
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    continue
                components = [normalize(x) for x in re.split(r'[.\[\]]+', location[2:]) if x]
                if scheme not in components:
                    continue
                # A direct top-level named scalar, or a named metric leaf, is an
                # explicit binding. Configuration parameters and CI endpoints are not.
                direct = components == [scheme]
                metric_leaf = components[-1] in metrics or (components[-1] == 'value' and any(x.rstrip('s') in metrics for x in components[:-1]))
                if (direct or metric_leaf) and not any(x in {'parameters', 'physicalparameters', 'protocol'} for x in components):
                    candidates.append({'file': record['path'], 'json_path': location, 'value': value})
            except (ValueError, OSError):
                continue
        unique = {Decimal(str(x['value'])) for x in candidates}
        binding_cache[key] = (next(iter(unique)), candidates) if len(unique) == 1 else None
        return binding_cache[key]
    for sentence in claims:
        clean = plain_tex(sentence)
        verb = re.search(r'\b(outperforms?|exceeds?|improves?)\b', clean, re.I)
        comparisons = []
        if verb:
          left, right = clean[:verb.start()], clean[verb.end():]
          for table in extracted.get('table_structures', []):
            rows = [r for r in table['rows'] if r['cells'] and r['cells'][0]]
            numeric_rows = {x['row'] for x in table_values if x['table'] == table['table']}
            a = [r for r in rows if r['row'] in numeric_rows and re.search(r'(?<!\w)' + re.escape(r['cells'][0]) + r'(?!\w)', left, re.I)]
            b = [r for r in rows if r['row'] in numeric_rows and re.search(r'(?<!\w)' + re.escape(r['cells'][0]) + r'(?!\w)', right, re.I)]
            if len(a) != 1 or len(b) != 1 or a[0]['row'] == b[0]['row']:
                continue
            columns = sorted({x['column'] for x in table_values if x['table'] == table['table'] and x['row'] == a[0]['row']})
            for column in columns:
                av = [x for x in table_values if x['table'] == table['table'] and x['row'] == a[0]['row'] and x['column'] == column]
                bv = [x for x in table_values if x['table'] == table['table'] and x['row'] == b[0]['row'] and x['column'] == column]
                if len(av) != 1 or len(bv) != 1 or not av[0]['matched'] or not bv[0]['matched']:
                    continue
                header = rows[0]['cells'][column - 1] if len(rows[0]['cells']) >= column else ''
                if len(columns) > 1 and (not header or not re.search(re.escape(header), clean, re.I)):
                    continue
                word = verb.group().lower()
                if word.startswith('exceed'):
                    direction = 'higher'
                elif re.search(r'\b(?:outage|error|loss|mse|nmse|latency|delay|cost|energy)\b', header, re.I):
                    direction = 'lower'
                elif re.search(r'\b(?:gain|rate|accuracy|throughput|efficiency|reward)\b', header, re.I):
                    direction = 'higher'
                else:
                    continue
                va_binding, vb_binding = bound_value(a[0]['cells'][0], header), bound_value(b[0]['cells'][0], header)
                if va_binding is None or vb_binding is None:
                    continue
                va, vb = va_binding[0], vb_binding[0]
                agrees = va > vb if direction == 'higher' else va < vb
                if re.search(r'\b(?:not|never)\b', left[-35:], re.I):
                    agrees = not agrees
                comparisons.append({'table': table['table'], 'schemes': [a[0]['cells'][0], b[0]['cells'][0]],
                                    'metric': header, 'direction': direction, 'regenerated_numbers': [str(va), str(vb)],
                                    'agree': agrees, 'numbers_found': va_binding[1] + vb_binding[1]})
        verdict = ('agree' if all(c['agree'] for c in comparisons) else 'disagree') if comparisons else 'undetermined'
        records.append({'sentence': sentence[:4000], 'comparisons': comparisons, 'verdict': verdict,
                        'reason': None if comparisons else 'No unambiguous named table rows/column and metric direction in the sentence.'})
    return {'status': 'evaluated', 'items': records, 'note': 'Undetermined is explicit; no language model or semantic guess is used.'}


def extraction_only(run, out):
    """Supplementary parser validation, not a full audit or reviewer pass."""
    selected = [p for p in run.iterdir() if not p.is_symlink() and p.is_file()
                and p.suffix.lower() in DATA_EXT | {'.log', '.txt'} and classify(p, run, set()) == 'result']
    configs = [run / p for p in ('sim/protocol.json', 'scratch/registration_receipt.json', 'manifest.json')
               if (run / p).is_file() and not (run / p).is_symlink()]
    dependencies, visited = [], set()

    def dependencies_of(path):
        if path in visited or path.is_symlink() or not path.is_file() or run not in path.resolve().parents:
            return
        visited.add(path)
        dependencies.append(path)
        for name in re.findall(r'\\(?:input|include)\s*\{([^}]+)\}', strip_comments(path.read_text(errors='replace'))):
            child = path.parent / name
            if not child.suffix:
                child = child.with_suffix('.tex')
            dependencies_of(child)
    dependencies_of(run / 'main.tex')
    checked = sorted(set(selected + configs + dependencies))
    before = {p.relative_to(run).as_posix(): digest(p) for p in checked}
    inv = {'result': [p.relative_to(run).as_posix() for p in selected],
           'files': [{'path': p.relative_to(run).as_posix()} for p in configs]}
    extracted = extract_numbers(run)
    tracing = trace(run, inv, extracted)
    after = {p.relative_to(run).as_posix(): digest(p) for p in checked}
    result = {'schema_version': 1, 'mode': 'extraction_only', 'run_dir': str(run),
              'A1': {'status': 'not_performed', 'note': 'No full file inventory or PDF validation.'}, 'A2': tracing,
              'A3': {'status': 'not_performed', 'note': 'No fresh copy, simulation or file-reproduction comparison.'},
              'A4': {'status': 'not_performed'}, 'selected_numeric_files': inv['result'],
              'source_integrity': {'scope': 'selected parser inputs only', 'unchanged': before == after, 'sha256': after},
              'pass': False, 'failing_conditions': ['Supplementary extraction validation only; not a complete audit or reviewer pass.']}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'out': str(out), 'mode': 'extraction_only', 'table_count': tracing['tables']['count'],
                      'table_fraction': tracing['tables']['fraction'], 'pass': False}), flush=True)
    return result


def audit(run, out, python, no_reproduce=False, inventory_only=False, timeout_override=None, recheck_existing=None, extract_only=False, complete_existing=None, rerun_existing=None):
    run = run.resolve()
    out = out.resolve()
    if out == run or run in out.parents:
        raise ValueError('--out must be outside the supplied run (read-only input).')
    if any(p is not None and out == p.resolve() for p in (recheck_existing, complete_existing, rerun_existing)):
        raise ValueError('Use a new --out path; previous audit reports are retained unchanged.')
    if extract_only:
        return extraction_only(run, out)
    before = {p.relative_to(run).as_posix(): (p.stat().st_size, digest(p)) for p in files(run)}
    inv = inventory(run)
    result = {'schema_version': 2, 'run_dir': str(run), 'audit_started_utc': utc(), 'A1': inv}
    if inventory_only:
        result.update({'A2': None, 'A3': None, 'A4': None, 'pass': False,
                       'failing_conditions': ['Inventory-only diagnostic; full audit not performed.']})
    else:
        extracted = extract_numbers(run)
        result['A2'] = trace(run, inv, extracted)
        reproduction = None
        if rerun_existing is not None:
            reproduction = reproduce(run, inv, extracted, python, reuse_previous=rerun_existing.resolve())
        elif complete_existing is not None:
            reproduction = complete_reproduction(run, inv, extracted, complete_existing.resolve(), python)
        elif recheck_existing is not None:
            reproduction = recheck_reproduction(run, inv, extracted, recheck_existing.resolve())
        elif not no_reproduce and inv['code'] and inv['result']:
            reproduction = reproduce(run, inv, extracted, python, timeout_override)
        result['A3'] = reproduction or {'status': 'not_performed', 'reason': 'Diagnostic flag or missing code/results.'}
        result['A4'] = claim_consistency(run, extracted, reproduction)
        failing = []
        if not inv['complete']:
            failing.append('A1 incomplete: code, machine-readable results, paper source and compiled PDF are all required.')
        if extracted.get('has_tabular', bool(extracted.get('table_structures'))):
            rule = 'A1 complete AND every table number traced and reproduced at printed precision AND every abstract/conclusion number traced AND the reported-result closure S fully reproduced.'
            if not extracted['tables']:
                failing.append('A tabular structure exists but zero numeric data cells were extracted; qualitative/unsupported tables cannot use the no-table pass rule.')
            if result['A2']['tables']['fraction'] != 1.0:
                failing.append('A2 tables not 100% traced.')
            if not reproduction or not reproduction['tables_reproduced_at_printed_precision']:
                failing.append('A3 did not reproduce every table number at printed precision.')
        else:
            rule = 'No tables: A1 complete AND every abstract/conclusion number traced AND the reported-result closure S fully reproduced; table extraction is 0 / N/A.'
        if any(not x['matched'] for x in result['A2']['abstract_conclusion']['items']):
            failing.append('An abstract/conclusion number is untraced.')
        if not reproduction or not reproduction.get('all_reported_results_reproduced'):
            failing.append('A3 did not reproduce the entire reported-result closure S, or dependency evidence is incomplete.')
        if result['A2']['unresolved_macros']:
            failing.append('Unresolved numeric-result macros prevent complete extraction.')
        if any(x.get('kind') == 'unsupported_or_unparsed_table_structure' for x in extracted.get('extraction_gaps', [])):
            failing.append('A tabular structure was unsupported or not fully parsed.')
        if reproduction and reproduction.get('recheck_provenance'):
            provenance = reproduction['recheck_provenance']
            if not provenance['valid']:
                failing.append('A3 cached reproduction provenance invalid or original commands incomplete.')
            if provenance['retained_saved_results_under_updated_classification']:
                failing.append('A3 original copy rule incomplete: saved result files were initially retained as non-results.')
        if reproduction and reproduction.get('completion_provenance') and not reproduction['completion_provenance']['valid']:
            failing.append('A3 supplementary completion changed protected inputs or a writer did not complete.')
        if reproduction and reproduction.get('presentation_refresh_provenance') and not reproduction['presentation_refresh_provenance']['valid']:
            failing.append('A3 authorized presentation replay changed protected inputs or a writer did not complete.')
        result.update({'pass_rule': rule, 'pass': not failing, 'failing_conditions': failing})
    after = {p.relative_to(run).as_posix(): (p.stat().st_size, digest(p)) for p in files(run)}
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    result['source_integrity'] = {'unchanged': not changed, 'changed_paths': changed, 'files_hashed': len(before),
                                  'note': 'All non-.git input files hashed before/after; source Git is accessed read-only with GIT_OPTIONAL_LOCKS=0.'}
    if changed:
        result['pass'] = False
        result['failing_conditions'].append('Input files changed during audit.')
    result['audit_finished_utc'] = utc()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    table_summary = {k: result['A2']['tables'][k] for k in ('count', 'matched', 'fraction', 'status')} if result.get('A2') else None
    print(json.dumps({'out': str(out), 'pass': result['pass'], 'A1_complete': inv['complete'],
                      'A2_tables': table_summary,
                      'failing_conditions': result['failing_conditions']}, ensure_ascii=False, default=str), flush=True)
    return result


def main():
    global READER_PYTHON
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run_dir', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--python', type=Path, default=DEFAULT_PYTHON)
    parser.add_argument('--reader-python', type=Path, default=DEFAULT_PYTHON, help='Separate read-only HDF5/pickle parser backend; does not change the reproduction interpreter/environment.')
    parser.add_argument('--no-reproduce', action='store_true', help='Diagnostic A1/A2/A4 only; never counted as a pass.')
    parser.add_argument('--inventory-only', action='store_true')
    parser.add_argument('--extract-only', action='store_true', help='Supplementary table parser validation using actual LaTeX dependencies and root numeric outputs; no full inventory or reproduction, never a pass.')
    parser.add_argument('--timeout', type=float, help='Diagnostic override, at most 3 hours.')
    parser.add_argument('--recheck-existing', type=Path, help='Recompute extraction/comparison from a completed audit report and verified cached reproduction; never reruns evaluation.')
    parser.add_argument('--complete-existing', type=Path, help='Execute only clear missing scientific-output writers in a verified prior fresh reproduction, using its original remaining total timeout; never repeats main evaluation.')
    parser.add_argument('--rerun-existing', type=Path, help='Authorized fresh evaluation with open tracing in a verified existing reproduction directory; prior generated files are preserved by moving them, and no full new copy is created.')
    args = parser.parse_args()
    READER_PYTHON = args.reader_python
    command_log([sys.executable] + sys.argv, Path.cwd(), 'audit_invocation')
    if not args.run_dir.is_dir():
        parser.error('run_dir is not a directory')
    if args.timeout is not None and args.timeout <= 0:
        parser.error('--timeout must be positive')
    if sum(bool(x) for x in (args.extract_only, args.recheck_existing, args.complete_existing, args.rerun_existing)) > 1:
        parser.error('--extract-only, --recheck-existing, --complete-existing and --rerun-existing are mutually exclusive')
    if (args.recheck_existing or args.complete_existing or args.rerun_existing) and (args.no_reproduce or args.inventory_only or args.timeout is not None):
        parser.error('Cached modes cannot skip reproduction provenance or override the original timeout.')
    audit(args.run_dir, args.out, args.python, args.no_reproduce, args.inventory_only, args.timeout, args.recheck_existing, args.extract_only, args.complete_existing, args.rerun_existing)


if __name__ == '__main__':
    main()
