"""Strict paper profiles and lossless, line-based typed contract composition."""
from __future__ import annotations

import re


def validate_paper_type(paper_type='design', analysis_kind=None):
    if paper_type not in ('design', 'analysis'):
        raise ValueError('paper_type must be design or analysis')
    if paper_type == 'analysis' and analysis_kind not in ('A1', 'A2', 'A3'):
        raise ValueError('--analysis-kind {A1,A2,A3} is required for analysis')
    if paper_type == 'design' and analysis_kind is not None:
        raise ValueError('--analysis-kind is not allowed for design')
    return paper_type, analysis_kind


def compose_contract(source: str, paper_type: str = 'design') -> str:
    """Keep the selected blocks, preserving every unmarked/selected byte.

    Markers occupy entire lines. Nested, unknown and unclosed blocks fail
    rather than leaking the other paper type's instructions into a run.
    """
    if paper_type not in ('design', 'analysis'):
        raise ValueError('paper_type must be design or analysis')
    active = None
    output = []
    for line in source.splitlines(keepends=True):
        marker = re.fullmatch(r'<!-- paper-type: (design|analysis) -->', line.rstrip('\r\n'))
        if marker:
            if active is not None:
                raise ValueError('Nested paper-type block')
            active = marker[1]
        elif line.rstrip('\r\n') == '<!-- /paper-type -->':
            if active is None:
                raise ValueError('Unmatched paper-type closing marker')
            active = None
        elif '<!-- paper-type:' in line or '<!-- /paper-type' in line:
            raise ValueError('Invalid paper-type marker')
        elif active is None or active == paper_type:
            output.append(line)
    if active is not None:
        raise ValueError('Unclosed paper-type block')
    return ''.join(output)
