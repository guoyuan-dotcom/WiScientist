"""Bounded read-only source spans and disk-backed scalar rows for r5 reuse.

No scientific module is imported. Source JSON is canonical indent=2; data JSON
uses a separate incremental parser. Unsupported layouts fail explicitly.
"""
from __future__ import annotations
import codecs
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import time

CHUNK = 64 * 1024
TOKEN_LIMIT = 1024 * 1024
SMALL_LIMIT = 4 * 1024 * 1024
LINE_LIMIT = 2 * 1024 * 1024
MAX_DEPTH = 128


def pointer(parts):
    return ''.join('/' + str(x).replace('~', '~0').replace('/', '~1') for x in parts)


def signature(st):
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, stat.S_IFMT(st.st_mode),
            getattr(st, 'st_file_attributes', 0), getattr(st, 'st_reparse_tag', 0))


def regular(path):
    path = Path(path).absolute()
    for node in reversed((path, *path.parents)):
        st = node.lstat()
        if stat.S_ISLNK(st.st_mode) or getattr(st, 'st_file_attributes', 0) & 0x400:
            raise ValueError('Link/reparse source refused: ' + str(node))
        if node == path:
            if not stat.S_ISREG(st.st_mode):
                raise ValueError('Source is not an ordinary file: ' + str(path))
        elif not stat.S_ISDIR(st.st_mode):
            raise ValueError('Source ancestor is not an ordinary directory')
    return path


def file_ref(path):
    path = regular(path); before = signature(path.lstat())
    h = hashlib.sha256(); size = 0
    with path.open('rb') as stream:
        if signature(os.fstat(stream.fileno())) != before:
            raise ValueError('Source changed before opening')
        for block in iter(lambda: stream.read(CHUNK), b''):
            h.update(block); size += len(block)
        if signature(os.fstat(stream.fileno())) != before:
            raise ValueError('Source changed during hashing')
    if signature(path.lstat()) != before:
        raise ValueError('Source changed after hashing')
    return {'path': str(path), 'bytes': size, 'sha256': h.hexdigest()}


def verify(ref):
    actual = file_ref(ref['path'])
    if actual['bytes'] != ref['bytes'] or actual['sha256'] != ref['sha256']:
        raise ValueError('Hash-closed source differs: ' + str(ref['path']))
    return actual


def database(path):
    con = sqlite3.connect(str(path))
    try:
        con.execute('PRAGMA cache_size=-2048')
        con.execute('PRAGMA temp_store=FILE')
        con.execute('PRAGMA mmap_size=0')
        con.execute('PRAGMA journal_mode=DELETE')
    except BaseException:
        con.close()
        raise
    return con


class Span:
    def __init__(self, source, start, stop):
        self.source, self.start, self.stop = source, start, stop

    def chunks(self):
        self.source.check_identity()
        with self.source.path.open('rb') as stream:
            if signature(os.fstat(stream.fileno())) != self.source.identity:
                raise ValueError('Source changed before span read')
            stream.seek(self.start); left = self.stop - self.start
            decoder = codecs.getincrementaldecoder('utf-8')()
            while left:
                raw = stream.read(min(CHUNK, left))
                if not raw:
                    raise ValueError('Source span was truncated')
                left -= len(raw); yield decoder.decode(raw)
            yield decoder.decode(b'', final=True)
            if signature(os.fstat(stream.fileno())) != self.source.identity:
                raise ValueError('Source changed during span read')
        self.source.check_identity()

    def small(self, limit=SMALL_LIMIT):
        if self.stop - self.start > limit:
            raise ValueError('Selected evidence exceeds bounded scalar/object limit')
        return json.loads(''.join(self.chunks()))


class FileSource:
    def __init__(self, ref):
        self.ref = verify(ref); self.path = regular(ref['path']); self.identity = signature(self.path.lstat())
    def check_identity(self):
        if signature(regular(self.path).lstat()) != self.identity:
            raise ValueError('Spool identity changed')


def file_span(ref):
    return Span(FileSource(ref), 0, ref['bytes'])


class DiskRows:
    """A repeatable indexed sequence without a resident result list."""
    def __init__(self, con, table, column='value', where='', args=()):
        if table not in {'details', 'values_out', 'paper_fields', 'shape_out', 'rows'}:
            raise ValueError('Unrecognized disk row table')
        self.con, self.table, self.column, self.where, self.args = con, table, column, where, args

    def __len__(self):
        return self.con.execute('SELECT count(*) FROM ' + self.table + self.where, self.args).fetchone()[0]

    def __iter__(self):
        for (value,) in self.con.execute('SELECT ' + self.column + ' FROM ' + self.table + self.where + ' ORDER BY id', self.args):
            yield json.loads(value)

    def __getitem__(self, index):
        # The shared JSON-pointer resolver indexes non-list containers with
        # pointer text. Accept only canonical array-index text here.
        if isinstance(index, str) and (index == '0' or index.isascii() and index.isdigit() and not index.startswith('0')):
            index = int(index)
        if not isinstance(index, int) or index < 0:
            raise IndexError(index)
        row = self.con.execute('SELECT ' + self.column + ' FROM ' + self.table + self.where + ' ORDER BY id LIMIT 1 OFFSET ?', (*self.args, index)).fetchone()
        if row is None:
            raise IndexError(index)
        return json.loads(row[0])


class SourceIndex:
    def __init__(self, ref, destination):
        self.ref = ref; self.path = regular(ref['path']); self.identity = signature(self.path.lstat())
        self.con = database(destination)
        try:
            self.con.execute('CREATE TABLE spans(pointer TEXT PRIMARY KEY,parent TEXT,ordinal INTEGER,key TEXT,start INTEGER,stop INTEGER)')
            self.con.execute('CREATE INDEX span_parent ON spans(parent,ordinal)')
            self.h = hashlib.sha256(); self.size = 0
            with self.path.open('rb') as stream:
                if signature(os.fstat(stream.fileno())) != self.identity:
                    raise ValueError('Audit changed before indexing')
                self.stream = stream
                start, raw = self.line()
                if raw.strip() != b'{':
                    raise ValueError('Reuse requires canonical indent=2 object JSON')
                self.container((), b'{', 0, start, True)
                for block in iter(lambda: stream.read(CHUNK), b''):
                    self.h.update(block); self.size += len(block)
                    if block.strip():
                        raise ValueError('Trailing audit JSON content')
                if signature(os.fstat(stream.fileno())) != self.identity:
                    raise ValueError('Audit changed during indexing')
            self.check_identity()
            if self.size != ref['bytes'] or self.h.hexdigest() != ref['sha256']:
                raise ValueError('Canonical audit hash differs from committed reuse source')
            self.con.commit()
        except BaseException:
            self.con.close()
            raise
        finally:
            self.__dict__.pop('stream', None)

    def check_identity(self):
        if signature(regular(self.path).lstat()) != self.identity:
            raise ValueError('Indexed audit identity changed')

    def line(self):
        start = self.size; raw = self.stream.readline(LINE_LIMIT + 1)
        if not raw or len(raw) > LINE_LIMIT:
            raise ValueError('Unexpected end or oversized canonical JSON line')
        self.h.update(raw); self.size += len(raw)
        return start, raw

    @staticmethod
    def descend(parts):
        if len(parts) <= 1:
            return True
        if parts[0] == 'A2':
            return len(parts) <= 2 or (len(parts) == 3 and parts[-1] == 'items')
        if parts == ('A1', 'files'):
            return True
        if parts[0] == 'A3':
            if parts[1] in {'numerical_files', 'final_command_results', 'closure_files', 'restored_inputs'}:
                return len(parts) <= 3 or (len(parts) == 4 and parts[-1] in {'v29_successful_reads', 'v29_successful_writes'})
            return parts[1] in {'entry_plan', 'reported_result_closure'} and len(parts) == 2
        if parts[0] == 'environment_boundary_reading':
            return len(parts) <= 3
        return parts[0] in {'v29', 'readings'} and len(parts) <= 2

    def insert(self, parts, ordinal, start, stop):
        self.con.execute('INSERT INTO spans VALUES(?,?,?,?,?,?)',
            (pointer(parts), pointer(parts[:-1]) if parts else None, ordinal,
             json.dumps(parts[-1]) if parts else None, start, stop))

    def container(self, parts, opening, indent, start, descend):
        if len(parts) > MAX_DEPTH:
            raise ValueError('Canonical nesting bound exceeded')
        close = b'}' if opening == b'{' else b']'
        count = 0
        while True:
            position, raw = self.line(); body = raw.strip(); depth = len(raw) - len(raw.lstrip(b' '))
            if depth == indent and body in (close, close + b','):
                return position + indent + 1
            if not descend:
                continue
            if depth != indent + 2:
                raise ValueError('Noncanonical source indentation')
            if opening == b'{':
                text = body.decode('utf-8')
                if not text.startswith('"'):
                    raise ValueError('Canonical object key missing')
                key, end = json.decoder.scanstring(text, 1)
                suffix = text[end:]
                if not suffix.startswith(': '):
                    raise ValueError('Canonical object colon missing')
                prefix = text[:end + 2].encode('utf-8')
                first = body[len(prefix):]; child_start = position + depth + len(prefix)
            else:
                key = count; first = body; child_start = position + depth
            child = parts + (key,)
            if first in (b'{', b'['):
                stop = self.container(child, first, depth, child_start, self.descend(child))
            else:
                token = first[:-1] if first.endswith(b',') else first
                stop = child_start + len(token)
            self.insert(child, count, child_start, stop); count += 1

    def span(self, path):
        row = self.con.execute('SELECT start,stop FROM spans WHERE pointer=?', (path,)).fetchone()
        return Span(self, *row) if row else None

    def get(self, path, default=None, limit=SMALL_LIMIT):
        span = self.span(path)
        return default if span is None else span.small(limit)

    def kind(self, path):
        span = self.span(path)
        if span is None: return None
        first = next(span.chunks(), '').lstrip()[:1]
        return 'array' if first == '[' else 'object' if first == '{' else 'scalar'

    def children(self, path):
        for p, key, start, stop in self.con.execute('SELECT pointer,key,start,stop FROM spans WHERE parent=? ORDER BY ordinal', (path,)):
            yield p, json.loads(key), Span(self, start, stop)

    def object_fields(self, path):
        return {key: span for _, key, span in self.children(path)}


def write_json(path, value, *, progress=None):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    encoder = json.JSONEncoder(ensure_ascii=False, allow_nan=True, separators=(',', ':'))
    disk_rows = 0
    def chunks(item):
        nonlocal disk_rows
        if isinstance(item, Span):
            yield from item.chunks()
        elif isinstance(item, dict):
            yield '{'
            for i, (key, child) in enumerate(item.items()):
                if i: yield ','
                yield encoder.encode(key); yield ':'; yield from chunks(child)
            yield '}'
        elif isinstance(item, DiskRows):
            yield '['
            for i, child in enumerate(item):
                if i: yield ','
                # Decode exactly as before, then encode the ordinary JSON row
                # in one call. Raw stored text is not trusted or copied: this
                # preserves duplicate-key normalization, whitespace, floats,
                # nonfinite values, Unicode and insertion order.
                encoded = encoder.encode(child)
                disk_rows += 1
                yield encoded
            yield ']'
        elif isinstance(item, (list, tuple)):
            yield '['
            for i, child in enumerate(item):
                if i: yield ','
                yield from chunks(child)
            yield ']'
        else:
            yield from encoder.iterencode(item)
    with path.open('x', encoding='utf-8', newline='\n') as stream:
        pending = []; pending_chars = 0
        reported_rows = 0; reported_at = time.monotonic()
        def flush():
            nonlocal pending_chars
            if pending:
                stream.write(''.join(pending)); pending.clear(); pending_chars = 0
        def report(complete=False):
            nonlocal reported_rows, reported_at
            flush(); stream.flush()
            progress({'disk_rows_written': disk_rows, 'output_bytes': stream.tell(),
                      'serialization_complete': complete})
            reported_rows = disk_rows; reported_at = time.monotonic()
        for chunk in chunks(value):
            # Bounded aggregation removes per-punctuation TextIO calls. A
            # single larger row/span is written directly, not duplicated into
            # a joined batch. No list of rows or entire artifact is retained.
            if len(chunk) >= CHUNK:
                flush(); stream.write(chunk)
            else:
                if pending_chars + len(chunk) > CHUNK: flush()
                pending.append(chunk); pending_chars += len(chunk)
            if progress is not None and (disk_rows - reported_rows >= 50000
                                         or time.monotonic() - reported_at >= 30):
                report()
        flush()
        stream.write('\n'); stream.flush(); os.fsync(stream.fileno())
        if progress is not None: report(complete=True)
    return file_ref(path)


class JSONScalars:
    """Incremental JSON visitor. At most one bounded token is resident."""
    def __init__(self, stream, visit):
        self.stream, self.visit = stream, visit
        self.buffer = b''; self.pos = 0

    def peek(self):
        if self.pos == len(self.buffer):
            self.buffer = self.stream.read(CHUNK); self.pos = 0
        return self.buffer[self.pos:self.pos + 1]

    def take(self):
        char = self.peek(); self.pos += bool(char); return char

    def space(self):
        while self.peek() and self.peek() in b' \t\n\r': self.pos += 1

    def string(self):
        raw = bytearray(self.take()); escaped = False
        while True:
            char = self.take()
            if not char: raise ValueError('Unterminated JSON string')
            raw.extend(char)
            if len(raw) > TOKEN_LIMIT: raise ValueError('JSON scalar exceeds bounded token limit')
            if char == b'"' and not escaped: return json.loads(raw.decode('utf-8'))
            escaped = char == b'\\' and not escaped

    def value(self, parts=(), terms=()):
        if len(parts) > MAX_DEPTH: raise ValueError('JSON nesting bound exceeded')
        self.space(); char = self.peek()
        if char == b'{':
            self.take(); self.space(); count = 0
            if self.peek() != b'}':
                while True:
                    if self.peek() != b'"': raise ValueError('JSON object key missing')
                    key = self.string(); self.space()
                    if self.take() != b':': raise ValueError('JSON colon missing')
                    self.value(parts + (key,), terms); count += 1; self.space()
                    if self.peek() == b'}': break
                    if self.take() != b',': raise ValueError('JSON object comma missing')
                    self.space()
            self.take(); self.visit(parts, 'object', None); return
        if char == b'[':
            self.take(); self.space(); count = 0
            if self.peek() != b']':
                while True:
                    self.value(parts + (count,), terms); count += 1; self.space()
                    if self.peek() == b']': break
                    if self.take() != b',': raise ValueError('JSON array comma missing')
            self.take(); self.visit(parts, 'array', count); return
        if char == b'"':
            self.visit(parts, 'string', self.string()); return
        raw = bytearray()
        while self.peek() and self.peek() not in b' \n\r\t,]}':
            raw.extend(self.take())
            if len(raw) > TOKEN_LIMIT: raise ValueError('JSON number token bound exceeded')
        token = raw.decode('ascii')
        if token == 'true': self.visit(parts, 'bool', True)
        elif token == 'false': self.visit(parts, 'bool', False)
        elif token == 'null': self.visit(parts, 'null', None)
        else:
            # json.loads validates JSON numeric syntax; the retained lexeme is
            # interpreted by Decimal in the comparison layer.
            json.loads(token, parse_int=str, parse_float=str)
            self.visit(parts, 'number', token)

    def read(self):
        # UTF-8 BOM is accepted by the historical reader.
        self.buffer = self.stream.read(CHUNK)
        if self.buffer.startswith(b'\xef\xbb\xbf'): self.pos = 3
        self.value(); self.space()
        if self.peek(): raise ValueError('Trailing JSON data')
