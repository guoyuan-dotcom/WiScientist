"""A string-compatible TeX expansion with source-file/line provenance."""
from dataclasses import dataclass
from difflib import SequenceMatcher
import re


@dataclass(frozen=True)
class Segment:
    start: int
    stop: int
    file: str
    original: str
    offset: int
    anchored: bool = False


class MappedTex(str):
    def __new__(cls, text, segments=()):
        result = super().__new__(cls, text)
        result.segments = tuple(segments)
        return result

    @classmethod
    def original(cls, text, file):
        return cls(text, [Segment(0, len(text), file, text, 0)])

    def _locate(self, offset):
        offset = max(0, min(offset, max(0, len(self) - 1)))
        for part in self.segments:
            if part.start <= offset < part.stop:
                origin = part.offset + (0 if part.anchored else offset - part.start)
                return part.file, part.original.count('\n', 0, origin) + 1
        return 'main.tex', 1

    def __getitem__(self, key):
        if not isinstance(key, slice) or key.step not in (None, 1):
            return super().__getitem__(key)
        start, stop, _ = key.indices(len(self))
        parts = [Segment(max(p.start, start) - start, min(p.stop, stop) - start,
                         p.file, p.original, p.offset + (0 if p.anchored else max(start - p.start, 0)),
                         p.anchored)
                 for p in self.segments if p.stop > start and p.start < stop]
        return MappedTex(super().__getitem__(key), parts)

    @classmethod
    def join_parts(cls, parts):
        text, segments, cursor = [], [], 0
        for part in parts:
            text.append(str(part))
            segments.extend(Segment(p.start + cursor, p.stop + cursor, p.file,
                                    p.original, p.offset, p.anchored) for p in part.segments)
            cursor += len(part)
        return cls(''.join(text), segments)


def mapped_sub(pattern, replacement, source, flags=0):
    """Preserve unchanged ranges; rewritten spelling belongs to its source anchor."""
    if not isinstance(source, MappedTex):
        return re.sub(pattern, replacement, source, flags=flags)
    parts, cursor = [], 0
    for match in re.finditer(pattern, source, flags):
        parts.append(source[cursor:match.start()])
        text = replacement(match) if callable(replacement) else match.expand(replacement)
        anchor = source[match.start():match.start() + 1]
        segments = [Segment(0, len(text), p.file, p.original, p.offset, True)
                    for p in anchor.segments]
        parts.append(MappedTex(text, segments))
        cursor = match.end()
    parts.append(source[cursor:])
    return MappedTex.join_parts(parts)


def location(source, offset):
    file, line = (source._locate(offset) if isinstance(source, MappedTex)
                  else ('main.tex', source.count('\n', 0, max(0, offset)) + 1))
    return f'{file}:{line}'


def mapped_transform(transform, source):
    """Retain provenance through Unicode normalization, including non-Latin NFC."""
    text = transform(source)
    if not isinstance(source, MappedTex) or text == source:
        return source if text == source else text
    parts = []
    for tag, a, b, c, d in SequenceMatcher(None, source, text, autojunk=False).get_opcodes():
        if tag == 'equal':
            parts.append(source[a:b])
        elif c != d:
            anchor = source[min(a, len(source) - 1):min(a, len(source) - 1) + 1]
            parts.append(MappedTex(text[c:d], [
                Segment(0, d - c, p.file, p.original, p.offset, True) for p in anchor.segments]))
    return MappedTex.join_parts(parts)
