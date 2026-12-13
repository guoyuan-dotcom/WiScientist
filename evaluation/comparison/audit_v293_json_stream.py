"""JSON intermediate-allocation adapter; formulas and full rows stay resident.

This is not a whole-audit memory ceiling. Malformed/deep/encoding compatibility
fallback deliberately uses the original eager parser after releasing partial
maps. A caller can retain engineering receipts with receipt_scope(callback).
The callback never receives scientific scalar values or changes audit fields.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import sys
import traceback

from audit_v29_safe_copy import _consume_regular, UnsafeInput

CHUNK = 64 * 1024
_RECEIPT = ContextVar('v293_json_stream_receipt', default=None)


class ReceiptFailure(RuntimeError):
    """An engineering evidence write must not become a scientific reader gap."""


@contextmanager
def receipt_scope(callback):
    """Optional caller-owned JSONL sink; retain outside the scientific result."""
    if not callable(callback):
        raise TypeError('Receipt callback must be callable')
    token = _RECEIPT.set(callback)
    try:
        yield
    finally:
        _RECEIPT.reset(token)


def _receipt(event, **fields):
    callback = _RECEIPT.get()
    if callback is not None:
        record = {'schema': 'v293_fresh_json_stream_v1', 'event': event,
                  'whole_audit_memory_bounded': False,
                  'full_maps_and_legacy_and_r5_rows_retained': True,
                  'compatibility_fallback_can_retain_full_raw_decode_tree': True,
                  **fields}
        try:
            callback(record)
        except MemoryError:
            raise
        except Exception as error:
            raise ReceiptFailure('JSON streaming engineering receipt could not be retained') from error


def compatible(observer, rules):
    """Only the registered standard observer has proved scalar-only effects.

Custom observers keep the original full-container callbacks and eager route.
The caller's registered source binding covers the standard readings module.
"""
    if observer is None:
        return True
    module = sys.modules.get(type(observer).__module__)
    return (module is not None and type(observer) is getattr(module, '_Observer', None)
            and Path(getattr(module, '__file__', '')).name == 'audit_v293_readings.py'
            and getattr(getattr(module, 'numeric', None), '__dict__', None) is rules
            and type(getattr(observer, 'literal', None)) is dict
            and set(observer.literal) == {'saved', 'regenerated'}
            and all(type(x) is dict for x in observer.literal.values())
            and observer.maps is None)


def _identity(row):
    return (row.st_dev, row.st_ino, row.st_size, row.st_mtime_ns, row.st_mode,
            getattr(row, 'st_file_attributes', 0), getattr(row, 'st_reparse_tag', 0))


def _consume(path, consume):
    # Preserve numeric._file's ordinary-file guard and diagnostic translation.
    try:
        return _consume_regular(path, consume)
    except UnsafeInput as error:
        raise ValueError('Input is not an ordinary file: ' + str(error)) from error


def file_ref(path):
    """First-pass reference; no raw object is returned or retained."""
    path = Path(path)
    before = path.lstat()
    def consume(stream):
        digest = hashlib.sha256(); size = 0
        for block in iter(lambda: stream.read(CHUNK), b''):
            digest.update(block); size += len(block)
        return digest.hexdigest(), size
    sha, size = _consume(path, consume)
    after = path.lstat()
    if _identity(before) != _identity(after) or size != before.st_size:
        raise ValueError('File changed during numerical reading')
    return {'path': str(path), 'sha256': sha, 'bytes': size}


def _same_ref(expected, digest, size):
    if digest.hexdigest() != expected['sha256'] or size != expected['bytes']:
        raise ValueError('File changed during numerical reading')


def raw_equal(saved, regenerated, saved_ref, regenerated_ref):
    """Real dual-stream byte equality, never an equality inferred from hashes."""
    def old_open(old):
        def new_open(new):
            old_hash, new_hash = hashlib.sha256(), hashlib.sha256()
            old_size = new_size = 0; equal = True
            while True:
                left, right = old.read(CHUNK), new.read(CHUNK)
                if not left and not right:
                    break
                equal = equal and left == right
                old_hash.update(left); new_hash.update(right)
                old_size += len(left); new_size += len(right)
            _same_ref(saved_ref, old_hash, old_size)
            _same_ref(regenerated_ref, new_hash, new_size)
            return equal
        return _consume(regenerated, new_open)
    value = _consume(saved, old_open)
    _receipt('byte_pair_verified', saved=saved_ref, regenerated=regenerated_ref,
             raw_byte_equal=value, maximum_pair_read_bytes=2 * CHUNK)
    return value


class _CompatibilityFallback(Exception):
    pass


class _Parser:
    """One chunk plus one scalar token; no tree or file-sized decoded string.

There is no new token/depth rejection limit. Native recursion and scalar
decoder incompatibilities return to the original parser outside this frame.
"""
    def __init__(self, stream, rules, observer, side):
        self.stream, self.rules, self.observer, self.side = stream, rules, observer, side
        self.digest = hashlib.sha256(); self.size = 0
        self.buffer = self.read(3); self.position = 0
        if self.buffer == b'\xef\xbb\xbf':
            self.position = 3
        self.numbers, self.labels, self.containers = {}, {}, {}
        self.key_memo = {}
        self.number = Decimal if observer is None else observer.number_token

    def read(self, size):
        block = self.stream.read(size)
        self.digest.update(block); self.size += len(block)
        return block

    def peek(self):
        if self.position == len(self.buffer):
            self.buffer = self.read(CHUNK); self.position = 0
        return self.buffer[self.position:self.position + 1]

    def take(self):
        value = self.peek(); self.position += bool(value)
        return value

    def space(self):
        while self.peek() and self.peek() in b' \t\r\n':
            self.position += 1

    def string(self):
        raw = bytearray(self.take()); escaped = False
        while True:
            value = self.take()
            if not value:
                raise _CompatibilityFallback('unterminated_string')
            raw.extend(value)
            if value == b'"' and not escaped:
                # Delegate escapes, surrogate pairs and strict control checks.
                return json.loads(raw.decode('utf-8'))
            escaped = value == b'\\' and not escaped

    def scalar(self, value, path):
        if self.observer is not None:
            self.observer.observe_scalar(self.side, path, value)
        number = self.rules['_decimal'](value)
        if number is not None:
            self.numbers[path] = number
        else:
            self.labels[path] = (type(value).__name__, self.rules['_display'](value))

    def value(self, path=()):
        self.space(); char = self.peek()
        if char == b'{':
            self.take(); self.space()
            self.containers[path] = ('object',)
            duplicate = None
            if self.peek() != b'}':
                while True:
                    if self.peek() != b'"':
                        raise _CompatibilityFallback('object_key')
                    key = self.string(); key = self.key_memo.setdefault(key, key)
                    target = path + (key,)
                    if duplicate is None and (target in self.numbers or target in self.labels or target in self.containers):
                        duplicate = key
                    self.space()
                    if self.take() != b':':
                        raise _CompatibilityFallback('object_colon')
                    self.value(target); self.space()
                    if self.peek() == b'}':
                        break
                    if self.take() != b',':
                        raise _CompatibilityFallback('object_comma')
                    self.space()
            self.take()
            # object_pairs_hook runs only after every value has parsed. Its
            # original error (including duplicate-empty-key detail) is emitted
            # by the compatibility path, after this partial state is released.
            if duplicate is not None:
                raise _CompatibilityFallback('duplicate_object_key')
            return
        if char == b'[':
            self.take(); self.space(); count = 0
            self.containers[path] = ('array', 0)
            if self.peek() != b']':
                while True:
                    self.value(path + (count,)); count += 1; self.space()
                    if self.peek() == b']':
                        break
                    if self.take() != b',':
                        raise _CompatibilityFallback('array_comma')
            self.take(); self.containers[path] = ('array', count)
            return
        if char == b'"':
            self.scalar(self.string(), path); return
        raw = bytearray()
        while self.peek() and self.peek() not in b' \t\r\n,]}':
            raw.extend(self.take())
        value = json.loads(raw.decode('utf-8'), parse_float=self.number,
                           parse_int=self.number, parse_constant=self.number)
        self.scalar(value, path)

    def parse(self):
        self.value(); self.space()
        if self.peek():
            raise _CompatibilityFallback('trailing_data')
        return self.numbers, self.labels, self.containers

    def discard(self):
        self.numbers.clear(); self.labels.clear(); self.containers.clear()
        self.key_memo.clear(); self.buffer = b''


def _attempt(path, reference, rules, observer, side):
    parser = None
    reason = None
    try:
        def consume(stream):
            nonlocal parser
            parser = _Parser(stream, rules, observer, side)
            return parser.parse()
        maps = _consume(path, consume)
    except (_CompatibilityFallback, json.JSONDecodeError, UnicodeError,
            RecursionError, ArithmeticError) as error:
        reason = type(error).__name__
        if isinstance(error, _CompatibilityFallback):
            reason += ':' + str(error)
        if parser is not None:
            parser.discard()
        if observer is not None:
            observer.literal[side].clear()
        traceback.clear_frames(error.__traceback__)
        error.__traceback__ = None
        error.__context__ = None
        error.__cause__ = None
        # No traceback/error object leaves this except block. The caller starts
        # the eager path only after this whole invocation/frame has returned.
    else:
        _same_ref(reference, parser.digest, parser.size)
        return maps, None
    return None, reason


def structured_json(path, reference, rules, *, reading_observer=None, side=None):
    """Return exactly the old (numbers, labels, containers) interface."""
    maps, reason = _attempt(path, reference, rules, reading_observer, side)
    if reason is None:
        _receipt('streamed_json_complete', source=reference, side=side,
                 numbers=len(maps[0]), labels=len(maps[1]), containers=len(maps[2]),
                 complete_raw_decode_tree_materialized=False)
        return maps
    _receipt('legacy_compatibility_fallback', source=reference, side=side,
             reason=reason, partial_maps_released_before_fallback=True,
             this_side_observer_literal_cleared_before_fallback=True,
             eager_error_path_may_use_file_sized_memory=True)
    raw, actual = rules['_file'](path)
    if actual != reference:
        del raw
        raise ValueError('File changed during numerical reading')
    try:
        if reading_observer is None:
            return rules['_structured'](raw, '.json')
        return rules['_structured'](raw, '.json', reading_observer=reading_observer, side=side)
    finally:
        del raw
