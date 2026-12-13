"""Find the recorded result locations cited by the paper, without value-only reassignment."""

from collections import Counter, defaultdict
import json
from pathlib import Path
import re


MACROS = re.compile(r'\\([A-Za-z@]+)(?![A-Za-z@])')
INCLUDE = re.compile(r'\\(?:input|include)\s*\{([^{}]+)\}')
COMMENT = re.compile(r'(?<!\\)%[^\n]*')
DEFINITION = re.compile(r'\\(?:re)?(?:newcommand|providecommand|DeclareRobustCommand)\s*\{\\([A-Za-z@]+)\}')
RESULT_BINDINGS = ('research/phase_b_macro_bindings.json', 'sim/phase_b_macro_bindings.json', 'phase_b_macro_bindings.json')
PATH_INDEX = re.compile(r'\[([0-9]+)\]')
MACRO_NAME = re.compile(r'[A-Za-z@]+')
CONFIGURATION = re.compile(r'^/(?:protocol|registration|frozen_config|configuration|model_parameters|metadata)(?:/|$)')


def text(path):
    if path.is_file() and not path.is_symlink() and path.stat().st_size <= 8_000_000:
        return path.read_text(encoding='utf-8', errors='replace')
    return ''


def relevant_tex(root):
    initial = (root / 'main.tex', root / 'paper/main.tex', root / 'paper.tex', root / 'manuscript.tex', root / 'research/main.tex')
    primary = next((path for path in initial if r'\documentclass' in text(path)), None)
    if not primary:
        return {}, set()
    stack = [primary]
    seen = set()
    body = defaultdict(list)
    definitions = set()
    while stack:
        p = stack.pop()
        if p in seen or p.is_symlink() or p.resolve() != p:
            continue
        seen.add(p)
        content = COMMENT.sub('', text(p)).split(r'\end{document}', 1)[0]
        if not content:
            continue
        for name in INCLUDE.findall(content):
            path = Path(name)
            if path.is_absolute() or '..' in path.parts:
                continue
            choices = (p.parent / path, root / path)
            h = next((c for base in choices for c in (base, base.with_suffix('.tex')) if c.is_file()), None)
            if h is not None:
                stack.append(h)
        for number, line in enumerate(content.splitlines(), 1):
            declared = DEFINITION.findall(line)
            if declared:
                definitions.update(declared)
                continue
            for macro in set(MACROS.findall(line)):
                body[macro].append({'path': str(p), 'line': number})
    return dict(body), definitions


def paper_pointer(raw):
    if isinstance(raw, list) and all(type(item) in (str, int) for item in raw):
        parts = raw
    elif isinstance(raw, str):
        if raw.startswith('/'):
            return raw
        key = re.sub(r'^\$\.?', '', raw)
        key = PATH_INDEX.sub(r'.\1', key)
        if any(c in key for c in '[]'):
            return None
        parts = key.split('/') if '/' in key else key.split('.')
    else:
        return None
    if not parts or any(str(item) == '' for item in parts):
        return None
    return '/' + '/'.join(str(item).replace('~', '~0').replace('/', '~1') for item in parts)


def archived_bindings(receipt):
    blocks = [receipt.get(k) or {} for k in ('frozen_after_record', 'A2_after_record')]
    if isinstance(receipt.get('A2'), dict):
        blocks.append(receipt['A2'])
    for block in blocks:
        for section in ('text', 'tables', 'abstract_conclusion'):
            items = (block.get(section) or {}).get('items')
            if not isinstance(items, list):
                continue
            for row in items:
                if row.get('matched') is not True:
                    continue
                location = row.get('frozen_binding') or row.get('match') or {}
                name = location.get('source_file') or location.get('file')
                path = paper_pointer(location.get('field_path') or location.get('source_jsonpath') or location.get('pointer'))
                if isinstance(name, str):
                    yield name, path, row.get('macro') or location.get('macro')


def anchored_writer(root, leaf):
    candidates = [path for parent in (root, root / 'sim', root / 'code', root / 'src', root / 'research')
                  for path in parent.glob('*.py') if re.search(r'present|table|macro|report|render', path.stem, re.I)]
    for candidate in sorted(set(candidates)):
        lines = text(candidate).splitlines()
        destinations = [index for index, line in enumerate(lines, 1) if leaf in line]
        opens = [index for index, line in enumerate(lines, 1) if 'results.json' in line and re.search(r'read_text|json.load|open\(', line)]
        if destinations and opens:
            return 'results.json', [{'path': str(candidate), 'lines': [opens[0], destinations[0]]}]
    return None, []


def direct_map(d, default):
    cells = d.get('bindings') if isinstance(d, dict) else None
    if not isinstance(cells, (dict, list)):
        cells = d
    if isinstance(cells, list):
        cells = {str(i): item for i, item in enumerate(cells)}
    if not isinstance(cells, dict):
        return
    for raw, spec in cells.items():
        if isinstance(spec, str) and default and MACRO_NAME.fullmatch(spec.lstrip('\\')):
            yield spec.lstrip('\\'), default, paper_pointer(raw)
        elif isinstance(spec, dict):
            macro = str(spec.get('macro') or raw).lstrip('\\')
            file = spec.get('source_file') or spec.get('file') or default
            path = paper_pointer(spec.get('field_path') or spec.get('source_jsonpath') or spec.get('pointer') or spec.get('path'))
            if file and path and MACRO_NAME.fullmatch(macro):
                yield macro, file, path


def source_pointers(root, audit_paths, checked):
    if root is None:
        return [], {}
    body, definitions = relevant_tex(root)
    paper_fields = {}
    counts = Counter()
    bindings_seen = set()
    tracked = {}
    evidence_files = []
    for path in audit_paths:
        p = Path(path)
        if not (p.name in {'M1B.json', 'M1B_AMENDMENT_C.json', 'SOURCE_A1_A2.json'} or p.name.startswith(('WARA2_sk_', 'U_sk_', 'P_sk_'))) or not p.is_file() or p.stat().st_size > 20_000_000:
            continue
        try:
            proof = checked(p)
            doc = json.loads(p.read_bytes())
        except (OSError, ValueError):
            continue
        evidence_files.append(proof)
        for item in doc.get('frozen_binding_files', ()):
            if item.get('verified') is True and item.get('verified_binding_container') and item.get('expected_sha256'):
                tracked[item['path']] = item['expected_sha256']
        inventory = doc.get('A1') or (doc.get('audit') or {}).get('A1') or {}
        for item in inventory.get('files', ()) if isinstance(inventory, dict) else ():
            if isinstance(item, dict) and item.get('path') in RESULT_BINDINGS and item.get('sha256'):
                tracked[item['path']] = item['sha256']
        for relative, field, macro in archived_bindings(doc):
            if not field:
                counts[f'legacy_file_only · {relative}'] += 1
            elif not CONFIGURATION.match(field) and Path(relative).suffix in {'.json', '.jsonl', '.csv', '.tsv', '.npz', '.npy'}:
                paper_fields[(relative, field)] = {'path': relative, 'field': field,
                    'basis': 'The existing manuscript tracing record locates this result value explicitly.', 'evidence': [proof]}
                if macro:
                    bindings_seen.add(macro)
    for relative in dict.fromkeys((*tracked, *RESULT_BINDINGS)):
        path = root / relative
        try:
            proof = checked(path)
            if relative not in tracked or proof['sha256'] != tracked[relative]:
                counts['local_binding_without_matching_A1'] += 1
                continue
            default, origin = anchored_writer(root, path.name)
            mapping = json.loads(path.read_bytes())
        except (OSError, ValueError):
            continue
        candidates = defaultdict(set)
        for macro, filename, field in direct_map(mapping, default):
            if macro in body and isinstance(filename, str) and field:
                candidates[macro].add((filename, field))
        for macro, possible in candidates.items():
            if len(possible) != 1:
                counts['ambiguous_macro_mapping'] += 1
                continue
            filename, field = next(iter(possible))
            if CONFIGURATION.match(field):
                counts['used_macro_with_configuration_source'] += 1
                bindings_seen.add(macro)
                continue
            if Path(filename).suffix not in {'.json', '.jsonl', '.csv', '.tsv', '.npz', '.npy'}:
                counts['used_macro_with_unsupported_source'] += 1
                continue
            paper_fields[(filename, field)] = {'path': filename, 'field': field,
                'basis': 'The manuscript text invokes this macro, the bytes of the binding agree with A1, and the source field is determined by the binding and the writer.',
                'evidence': [proof, *origin, *body[macro][:3]], 'macro': macro}
            bindings_seen.add(macro)
    counts['numeric_source_locations'] = len(paper_fields)
    unresolved = sorted(macro for macro in (definitions & body.keys()) - bindings_seen if re.match(r'(Result|Res|Metric|Val|Stat|Observed|Tab)', macro, flags=re.I))
    return list(paper_fields.values()), {'counts': dict(counts), 'unresolved_report_macros': unresolved,
                                        'audits_checked': evidence_files}
