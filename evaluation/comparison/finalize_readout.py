"""Finalize the readout of each study after research_compare.py.

The functions key, finalize_status, number_wrappers, close_explicit_macros and
add_projected_curves are taken from the program that assembled the tables of the
audit. The function finalize applies them in the order of that program.
"""

from collections import Counter
from decimal import Decimal
from pathlib import Path
import re

from research_compare import bound, read, verified, write_new


def key(row):
    return row['arm'], row['unit']


def finalize_status(row):
    counts = Counter(row['counts'])
    paired = counts['compared'] - counts['nonfinite']
    gap_counts = ('unpaired', 'incompatible_nonfinite', 'identity_unresolved', 'archived_source_value_mismatch')
    row['coverage_complete'] = bool(paired and not row['coverage_gaps'] and not any(counts[key] for key in gap_counts))
    row['readout'] = 'beyond_tolerance' if counts['above_tolerance'] else 'within_tolerance' if row['coverage_complete'] else 'undecided'


def number_wrappers(row, names):
    if not row['source']:
        return {}
    root = Path(row['source'])
    found = {}
    for rel in ('main.tex', 'paper/main.tex', 'paper.tex', 'manuscript.tex', 'research/main.tex'):
        path = root / rel
        if not path.is_file() or path.is_symlink() or path.stat().st_size > 8_000_000:
            continue
        proof = bound(path)
        wrapper = re.compile(r'\\(?:newcommand|renewcommand|providecommand)\s*\{\\([A-Za-z@]+)\}\s*\[1\]\s*\{\s*\\(?:num|numrange)(?:\[[^]]*\])?\s*\{#1\}\s*\}\s*(?:%.*)?$')
        for line, content in enumerate(path.read_text(encoding='utf-8', errors='replace').splitlines(), 1):
            match = wrapper.search(content)
            if match and match[1] in names:
                found[match[1]] = {**proof, 'line': line, 'declaration': content.strip()}
    return found


def close_explicit_macros(row, certified_configuration=()):
    old = set(row['manuscript_trace'].get('unresolved_report_macros', ()))
    resolved = {}
    if not old:
        return
    wrappers = number_wrappers(row, old)
    configuration = {}
    for record in certified_configuration:
        if key(record) != key(row) or record['macro'] not in old:
            continue
        for proof in record['evidence']:
            document = verified(proof)
            if document.read_text().splitlines()[proof['line'] - 1].strip() != proof['text']:
                raise ValueError('Configuration macro documentary excerpt differs')
        configuration[record['macro']] = record
    for entry in row['files']:
        if not entry['research_fields'] or not entry['original'] or not entry['replay']:
            continue
        for record in entry['paper_bindings']:
            name = record.get('macro')
            if name not in old:
                continue
            field = record['field']
            links = record.get('evidence', ())
            if (not any('sha256' in x for x in links)
                    or any(item.get('field') == field for item in entry['issues'])):
                continue
            for proof in links:
                if 'sha256' in proof:
                    verified(proof)
                else:
                    bound(Path(proof['path']))
            resolved[name] = {'file': entry['path'], 'field': field, 'evidence': links}
    if resolved or wrappers or configuration:
        remaining = sorted(old - resolved.keys() - wrappers.keys() - configuration.keys())
        row['manuscript_trace']['unresolved_report_macros'] = remaining
        row['manuscript_trace']['explicit_source_pairs_verified'] = resolved
        row['manuscript_trace']['argument_number_formatters'] = wrappers
        row['manuscript_trace']['confirmed_setup_macros'] = configuration
        row['coverage_gaps'] = [gap for gap in row['coverage_gaps'] if gap.get('macros') is None]
        if remaining:
            row['coverage_gaps'].append({'reason': 'A macro used in the manuscript text lacks a verifiable numeric source.', 'macros': remaining})
        finalize_status(row)


def add_projected_curves(row, path):
    if not path.is_file():
        return None
    projected = read(path)
    for ref in (*projected['original_inputs'], *projected['replay_inputs'], *projected.get('replay_evidence', ()),
                projected['method'], projected['implementation']):
        verified(ref)
    if any(entry['path'] == projected['path'] for entry in row['files']) or not projected['counts']['compared']:
        raise ValueError('Projected points overlap existing comparison or lack values')
    row['files'].append(projected)
    counts = Counter(row['counts'])
    counts.update(projected['counts'])
    row['counts'] = dict(counts)
    row['compared_numeric_values'] += projected['counts']['compared'] - projected['counts'].get('nonfinite', 0)
    row['above_tolerance'] += projected['counts'].get('above_tolerance', 0)
    candidates = [x for x in (row['max_relative_difference'], {**projected['max_relative_difference'], 'path': projected['path']}) if x]
    row['max_relative_difference'] = max(candidates, key=lambda x: Decimal(x['relative_difference']))
    if 'covered_gap_reasons' in projected:
        row['coverage_gaps'] = [item for item in row['coverage_gaps'] if item['reason'] not in projected['covered_gap_reasons']]
    finalize_status(row)
    return bound(path)


def finalize(readings, output, setup_macros=None, derived=None):
    document = read(readings)
    rows = document['units']
    confirmed = read(setup_macros)['cases'] if setup_macros else ()
    for row in rows:
        close_explicit_macros(row, confirmed)
    supplements = []
    for row in rows:
        if derived and row['arm'] == 'P':
            binding = add_projected_curves(row, derived / f'DERIVED_{row["unit"].removeprefix("sk_")}.json')
            if binding:
                supplements.append(binding)
    document['finalized'] = {'readings': bound(readings), 'setup_macros': bound(setup_macros) if setup_macros else None,
                             'projected_curves': supplements}
    write_new(output, document)
    return document


if __name__ == '__main__':
    from argparse import ArgumentParser
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('readings', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--setup-macros', type=Path)
    parser.add_argument('--derived', type=Path)
    args = parser.parse_args()
    finalize(args.readings.absolute(), args.output.absolute(),
             args.setup_macros.absolute() if args.setup_macros else None,
             args.derived.absolute() if args.derived else None)
