"""Disk representation for COMPLETE fresh r5 reading rows, not new audit rules.

Every row and source pointer is retained. Small/default API calls keep lists;
the driver explicitly owns a spool_scope for large results. Sealed row views
are immutable/repeatable and survive deepcopy without copying their contents.
Unaware json.dumps fails with TypeError rather than silently emitting [].

No scientific input is read here. Spools are ordinary private work artifacts.
No cleanup path deletes evidence, including incomplete stores. This is not a
bound on the comparator's existing full numeric/label/container maps or legacy
result arrays, and it is not a whole-fresh-audit memory guarantee.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import uuid

from audit_v293_reuse_store import DiskRows, file_ref, regular, signature

_SCOPE = ContextVar('v293_fresh_reading_row_spool', default=None)
TABLES = ('values_out', 'additional_out', 'shape_out')
DEFAULT_THRESHOLD = 10000
CHUNK = 65536
SCHEMA = 'v293_fresh_reading_rows_v1'


class RowStoreError(RuntimeError):
    """An engineering failure; never translated to a successful reading."""


def _require(value, reason):
    if not value:
        raise RowStoreError(reason)


def _directory(path):
    path = Path(path).absolute()
    for item in reversed((path, *path.parents)):
        st = item.lstat()
        _require(stat.S_ISDIR(st.st_mode) and not stat.S_ISLNK(st.st_mode)
                 and not getattr(st, 'st_file_attributes', 0) & 0x400,
                 'Ordinary spool directory required: ' + str(item))
    return path


def _tuple_paths(value, parts=()):
    """Preserve Python tuple/list distinctions as well as JSON logical values."""
    paths = []
    if type(value) is dict:
        for key, child in value.items():
            _require(type(key) is str, 'Fresh row object keys must be strings')
            paths.extend(_tuple_paths(child, parts + (key,)))
    elif type(value) in (list, tuple):
        if type(value) is tuple:
            paths.append(list(parts))
        for index, child in enumerate(value):
            paths.extend(_tuple_paths(child, parts + (index,)))
    else:
        _require(type(value) in (str, int, float, bool, type(None)),
                 'Unsupported fresh row scalar; no conversion or truncation')
    return paths


def _encode(row):
    _require(type(row) is dict, 'Fresh detail row must be an object')
    tuples = _tuple_paths(row)
    payload = json.dumps({'row': row, 'tuple_paths': tuples},
                         ensure_ascii=True, allow_nan=True, separators=(',', ':')).encode('ascii')
    return payload, hashlib.sha256(payload).hexdigest()


def _decode(payload, digest):
    _require(type(payload) is bytes and hashlib.sha256(payload).hexdigest() == digest,
             'Fresh row payload hash differs')
    item = json.loads(payload)
    _require(type(item) is dict and set(item) == {'row', 'tuple_paths'}
             and type(item['row']) is dict and type(item['tuple_paths']) is list,
             'Invalid fresh row encoding')
    row = item['row']
    # Children first: restoring a parent tuple then addressing its child would
    # require mutating an immutable tuple. Paths are emitted in preorder.
    for parts in reversed(item['tuple_paths']):
        _require(type(parts) is list and parts, 'Invalid tuple location')
        parent = row
        for part in parts[:-1]:
            parent = parent[part]
        _require(type(parent[parts[-1]]) is list, 'Invalid tuple payload')
        parent[parts[-1]] = tuple(parent[parts[-1]])
    _require(_tuple_paths(row) == item['tuple_paths'], 'Tuple layout differs')
    return row


def _connection(path, *, readonly=False):
    if readonly:
        con = sqlite3.connect(Path(path).as_uri() + '?mode=ro', uri=True)
    else:
        con = sqlite3.connect(str(path))
    try:
        con.execute('PRAGMA cache_size=-256')
        con.execute('PRAGMA temp_store=FILE')
        con.execute('PRAGMA mmap_size=0')
        if readonly:
            con.execute('PRAGMA query_only=ON')
        else:
            con.execute('PRAGMA journal_mode=DELETE')
            con.execute('PRAGMA synchronous=FULL')
    except BaseException:
        con.close()
        raise
    return con


class _Seal:
    def __init__(self, reference, counts, *, verified=False):
        actual = reference if verified else file_ref(reference['path'])
        _require(actual == reference, 'Sealed fresh row reference differs')
        self.reference = dict(reference)
        self.path = regular(reference['path'])
        self.identity = signature(self.path.lstat())
        _require(set(counts) == set(TABLES) and all(type(x) is int and x >= 0 for x in counts.values()),
                 'Invalid sealed row counts')
        self.counts = dict(counts)

    def check(self):
        _require(signature(regular(self.path).lstat()) == self.identity,
                 'Sealed fresh row file identity changed')

    def connect(self):
        self.check()
        con = _connection(self.path, readonly=True)
        try:
            row = con.execute('SELECT schema,counts FROM seal WHERE id=1').fetchone()
            _require(row == (SCHEMA, json.dumps(self.counts, sort_keys=True)), 'Fresh row seal differs')
            self.check()
        except BaseException:
            con.close()
            raise
        return con


class FreshRows(DiskRows):
    """Sealed disk sequence with exact integer/string source-pointer indexing.

    No resident SQLite connection or row cache is retained. Iterators close
    their private read-only handle in finally, including on early termination.
    Each returned row is a new ordinary object; caller mutation cannot alter
    later reads or another deepcopy of the logical result.
    """
    def __init__(self, seal, table):
        _require(isinstance(seal, _Seal) and table in TABLES, 'Unsealed fresh rows refused')
        self._seal, self._table = seal, table

    def __len__(self):
        self._seal.check()
        return self._seal.counts[self._table]

    def __iter__(self):
        con = self._seal.connect()
        try:
            expected = 0
            for index, payload, digest in con.execute(
                    'SELECT id,value,sha256 FROM ' + self._table + ' ORDER BY id'):
                _require(index == expected, 'Fresh row ordinal gap or duplicate')
                expected += 1
                yield _decode(payload, digest)
            _require(expected == self._seal.counts[self._table], 'Fresh row count differs')
            self._seal.check()
        finally:
            try:
                con.close()
            finally:
                self._seal.check()

    def __getitem__(self, index):
        if isinstance(index, str) and (index == '0' or index.isascii() and index.isdigit() and not index.startswith('0')):
            index = int(index)
        if type(index) is not int or index < 0 or index >= len(self):
            raise IndexError(index)
        con = self._seal.connect()
        try:
            row = con.execute('SELECT value,sha256 FROM ' + self._table + ' WHERE id=?', (index,)).fetchone()
            _require(row is not None, 'Fresh row ordinal missing')
            value = _decode(*row)
            self._seal.check()
            return value
        finally:
            con.close()

    def __deepcopy__(self, memo):
        self._seal.check()
        memo[id(self)] = self
        return self

    @property
    def storage_reference(self):
        self._seal.check()
        return {'file': dict(self._seal.reference), 'table': self._table,
                'rows': len(self), 'schema': SCHEMA}


class _Appender:
    def __init__(self, builder, table):
        self.builder, self.table = builder, table

    def __len__(self):
        return self.builder.counts[self.table]

    def append(self, row):
        self.builder.append(self.table, row)


class _LegacyIndex:
    """Exact first-seen source pointer lookup without another resident map."""
    def __init__(self, builder):
        self.builder = builder

    @staticmethod
    def key(path):
        _require(type(path) is str, 'Legacy source path must be a string')
        # ensure_ascii also preserves lone surrogates without sqlite TEXT errors.
        return json.dumps(path, ensure_ascii=True)

    def setdefault(self, path, source):
        _require(self.builder.state == 'building', 'Legacy index is sealed')
        key = self.key(path)
        self.builder.con.execute('INSERT OR IGNORE INTO legacy_index VALUES(?,?)', (key, source))
        return self.get(path)

    def get(self, path, default=None):
        _require(self.builder.state == 'building', 'Legacy index is sealed')
        row = self.builder.con.execute('SELECT source FROM legacy_index WHERE path=?', (self.key(path),)).fetchone()
        return row[0] if row is not None else default


class _Builder:
    def __init__(self, root):
        self.root = _directory(root) / ('comparison_' + uuid.uuid4().hex)
        self.root.mkdir(exist_ok=False)
        _directory(self.root)
        self.path = self.root / 'rows.sqlite3'
        with self.path.open('xb'):
            pass
        self.con = _connection(self.path)
        self.counts = dict.fromkeys(TABLES, 0)
        self.state = 'building'
        try:
            for table in TABLES:
                self.con.execute('CREATE TABLE ' + table + '(id INTEGER PRIMARY KEY,value BLOB NOT NULL,sha256 TEXT NOT NULL)')
            self.con.execute('CREATE TABLE seal(id INTEGER PRIMARY KEY,schema TEXT NOT NULL,counts TEXT NOT NULL)')
            self.con.execute('CREATE TABLE legacy_index(path TEXT PRIMARY KEY,source TEXT NOT NULL)')
            self.legacy = _LegacyIndex(self)
            self.rows = {table: _Appender(self, table) for table in TABLES}
        except BaseException:
            self.con.close()
            self.state = 'failed'
            raise

    def append(self, table, row):
        _require(self.state == 'building' and table in TABLES, 'Fresh row builder is not writable')
        payload, digest = _encode(row)
        index = self.counts[table]
        self.con.execute('INSERT INTO ' + table + ' VALUES(?,?,?)', (index, payload, digest))
        self.counts[table] = index + 1
        if sum(self.counts.values()) % 4096 == 0:
            self.con.commit()

    def seal(self):
        _require(self.state == 'building', 'Fresh row builder cannot seal twice')
        for table, count in self.counts.items():
            actual = self.con.execute('SELECT count(*),min(id),max(id) FROM ' + table).fetchone()
            _require(actual == (count, 0 if count else None, count - 1 if count else None),
                     'Fresh row ordinals/count differ before seal')
        self.con.execute('INSERT INTO seal VALUES(1,?,?)', (SCHEMA, json.dumps(self.counts, sort_keys=True)))
        self.con.commit()
        self.con.close()
        self.state = 'sealed'
        reference = file_ref(self.path)
        seal = _Seal(reference, self.counts, verified=True)
        receipt = {'schema': SCHEMA, 'complete': True, 'database': reference,
                   'counts': dict(self.counts), 'all_rows_retained': True,
                   'scientific_inputs_read_by_store': False,
                   'whole_fresh_audit_memory_bounded': False}
        with (self.root / 'SEALED.json').open('x', encoding='utf-8', newline='\n') as stream:
            json.dump(receipt, stream, ensure_ascii=False, indent=2)
            stream.write('\n'); stream.flush(); os.fsync(stream.fileno())
        return {table: FreshRows(seal, table) for table in TABLES}

    def abort(self):
        if self.state == 'building':
            try:
                self.con.commit()  # Preserve accepted prefix as failed evidence.
            finally:
                self.con.close()
                self.state = 'failed'
            with (self.root / 'INCOMPLETE.json').open('x', encoding='utf-8', newline='\n') as stream:
                json.dump({'schema': SCHEMA, 'complete': False, 'rows_appended': self.counts,
                           'partial_store_retained': True, 'not_usable_as_reading': True}, stream, indent=2)
                stream.write('\n'); stream.flush(); os.fsync(stream.fileno())


@contextmanager
def spool_scope(root, *, threshold=DEFAULT_THRESHOLD):
    """Explicit caller-owned new directory; no environment-based activation."""
    _require(type(threshold) is int and threshold >= 0, 'Invalid fresh row threshold')
    root = Path(root).absolute()
    _directory(root.parent)
    root.mkdir(exist_ok=False)
    _directory(root)
    token = _SCOPE.set((root, threshold))
    try:
        yield root
    finally:
        _SCOPE.reset(token)


@contextmanager
def row_builder(estimated_rows):
    selected = _SCOPE.get()
    builder = _Builder(selected[0]) if selected is not None and estimated_rows >= selected[1] else None
    try:
        yield builder
    finally:
        if builder is not None:
            builder.abort()


def reopen(receipt):
    """Hash-bind a previously sealed owned store before constructing views."""
    _require(type(receipt) is dict and receipt.get('schema') == SCHEMA and receipt.get('complete') is True,
             'Incomplete fresh row receipt refused')
    seal = _Seal(receipt['database'], receipt['counts'])
    con = seal.connect()
    try:
        for table, count in seal.counts.items():
            actual = con.execute('SELECT count(*),min(id),max(id) FROM ' + table).fetchone()
            _require(actual == (count, 0 if count else None, count - 1 if count else None),
                     'Reopened fresh row ordinals/count differ')
    finally:
        con.close()
    return {table: FreshRows(seal, table) for table in TABLES}


def iterencode(value, *, ensure_ascii=False, indent=2, allow_nan=True, separators=None,
               sort_keys=False, skipkeys=False):
    """Stdlib-equivalent JSON layout with explicit logical DiskRows arrays.

    One disk row is passed intact to the ordinary encoder. This preserves all
    nested keys/scalars and avoids per-token SQL lookups; it never assembles
    the full array. Unaware encoders reject FreshRows rather than dropping it.
    """
    encoder = json.JSONEncoder(ensure_ascii=ensure_ascii, indent=indent, allow_nan=allow_nan,
                               separators=separators, sort_keys=sort_keys, skipkeys=skipkeys)
    unit = indent if isinstance(indent, str) else ' ' * indent if indent is not None else None
    active = set()

    def key_text(key):
        if isinstance(key, str):
            return encoder.encode(key)
        if isinstance(key, float):
            return encoder.encode(encoder.encode(key))
        if key is True:
            return encoder.encode('true')
        if key is False:
            return encoder.encode('false')
        if key is None:
            return encoder.encode('null')
        if isinstance(key, int):
            return encoder.encode(int.__repr__(key))
        if skipkeys:
            return None
        raise TypeError('keys must be str, int, float, bool or None, not ' + type(key).__name__)

    def walk(item, depth):
        if not isinstance(item, (dict, list, tuple, DiskRows)):
            yield from encoder.iterencode(item)
            return
        if id(item) in active:
            raise ValueError('Circular reference detected')
        active.add(id(item))
        disk_iterator = None
        try:
            if not item:
                yield '{}' if isinstance(item, dict) else '[]'
                return
            dictionary = isinstance(item, dict)
            yield '{' if dictionary else '['
            newline = '\n' + unit * (depth + 1) if unit is not None else ''
            separator = encoder.item_separator + newline
            first = True
            if isinstance(item, DiskRows):
                disk_iterator = iter(item)
                items = enumerate(disk_iterator)
            else:
                items = sorted(item.items()) if dictionary and sort_keys else item.items() if dictionary else enumerate(item)
            for key, child in items:
                key_encoded = key_text(key) if dictionary else None
                if dictionary and key_encoded is None:
                    continue
                yield newline if first else separator
                first = False
                if dictionary:
                    yield key_encoded
                    yield encoder.key_separator
                if isinstance(item, DiskRows):
                    # Rows are validated ordinary objects with no lazy children.
                    text = encoder.encode(child)
                    yield text.replace('\n', '\n' + unit * (depth + 1)) if unit is not None else text
                else:
                    yield from walk(child, depth + 1)
            if unit is not None:
                yield '\n' + unit * depth
            yield '}' if dictionary else ']'
        finally:
            try:
                if disk_iterator is not None:
                    disk_iterator.close()
            finally:
                active.remove(id(item))
    yield from walk(value, 0)


def write_json(path, value, *, indent=2, progress=None):
    """Exclusive complete JSON, bounded chunk buffer, fsync and full file ref."""
    path = Path(path).absolute()
    _directory(path.parent)
    pending, size = [], 0
    with path.open('x', encoding='utf-8', newline='\n') as stream:
        for chunk in iterencode(value, indent=indent):
            if len(chunk) >= CHUNK:
                if pending:
                    stream.write(''.join(pending)); pending.clear(); size = 0
                stream.write(chunk)
            else:
                if size + len(chunk) > CHUNK:
                    stream.write(''.join(pending)); pending.clear(); size = 0
                pending.append(chunk); size += len(chunk)
        if pending:
            stream.write(''.join(pending))
        stream.write('\n'); stream.flush(); os.fsync(stream.fileno())
    reference = file_ref(path)
    if progress is not None:
        progress({'event': 'fresh_reading_output_complete', 'output': reference})
    return reference
