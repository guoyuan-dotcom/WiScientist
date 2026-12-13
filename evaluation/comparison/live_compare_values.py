"""Independent full structural diagnostics, with frozen r5 value semantics."""

from collections import Counter
from decimal import Decimal, localcontext
import json
from pathlib import Path
import sqlite3
import zipfile

import audit_v293_json_stream as stream_rules
import audit_v293_numeric as numeric
import audit_v293_readings as readings


MISSING = {"type": "missing", "value": None}
SMALL_INPUT = 4 * 1024 * 1024
STRUCTURED = numeric.DATA_EXTENSIONS | {".jsonl"}


def typed(value):
    if isinstance(value, readings._Number):
        return {"type": "number", "value": value.lexeme}
    number = numeric._decimal(value)
    if number is not None and not isinstance(value, str):
        return {"type": "number", "value": str(number)}
    if isinstance(value, bytes):
        return {"type": "bytes", "value": numeric._display(value)}
    if value is None or isinstance(value, (str, bool)):
        return readings._typed(value)
    result = numeric._display(value)
    if not isinstance(result, (str, int, float, bool, type(None), dict)):
        result = str(result)
    return {"type": type(value).__name__, "value": result}


def numeric_value(value):
    kind = value["type"]
    if kind == "number":
        return Decimal(value["value"])
    if kind == "string":
        return numeric._decimal(value["value"])
    return None


class Differences:
    def __init__(self, relative, emit):
        self.relative = relative
        self.emit = emit
        self.counts = Counter()
        self.maximum = None

    def scalar(self, path, before, after):
        if before == after:
            return
        left, right = numeric_value(before), numeric_value(after)
        same_special = (before["type"] == after["type"] == "number"
                        and numeric._same_nonfinite(left, right))
        if same_special:
            return
        terms = readings.metadata(path)
        missing = "missing" in {before["type"], after["type"]}
        paired = left is not None and right is not None
        finite = paired and left.is_finite() and right.is_finite()
        absolute = relative = outside = None
        if finite:
            precision = max(left.adjusted(), right.adjusted()) - min(left.as_tuple().exponent, right.as_tuple().exponent) + 8
            with localcontext() as context:
                context.prec = max(60, precision)
                absolute = abs(right - left)
                relative = absolute / abs(left) if left else None
            outside = not readings._numeric_equal(left, right) if not terms else None
            if not terms and relative is not None and (self.maximum is None or relative > self.maximum[0]):
                self.maximum = (relative, {
                    "file": self.relative, "field": numeric._pointer(path),
                    "saved": str(left), "regenerated": str(right),
                    "absolute_error": str(absolute), "relative_error": str(relative),
                })
        self.counts["scalar_differences"] += 1
        if terms:
            self.counts["excluded_scalar_differences"] += 1
        else:
            self.counts["nonexcluded_scalar_differences"] += 1
            if not paired and (left is not None or right is not None):
                self.counts["numeric_missing_or_type_gaps"] += 1
            elif paired and not finite and not numeric._same_nonfinite(left, right):
                self.counts["nonfinite_mismatches"] += 1
            if outside is True:
                self.counts["over_tolerance"] += 1
            if finite and left == 0 and right != 0:
                self.counts["zero_reference_nonzero"] += 1
        self.emit({
            "kind": "scalar", "file": self.relative, "field": numeric._pointer(path),
            "saved": before, "regenerated": after, "metadata": bool(terms), "metadata_terms": terms,
            "absolute_error": str(absolute) if absolute is not None else None,
            "relative_error": str(relative) if relative is not None else None, "over_tolerance": outside,
            "change_kind": "missing" if missing else "type" if before["type"] != after["type"] else "value",
            "nonfinite_mismatch": bool(paired and not finite and not numeric._same_nonfinite(left, right)),
        })

    def shape(self, path, before, after):
        if before == after:
            return
        terms = readings.metadata(path)
        runtime_columns = False
        if before and after and before[0] == after[0] == "table":
            strip_columns = lambda row: (row[0], row[1], tuple(c for c in row[2] if not readings.metadata((c,))))
            runtime_columns = strip_columns(before) == strip_columns(after)
        excluded = bool(terms) or runtime_columns
        self.counts["structure_differences"] += 1
        self.counts["nonexcluded_structure_differences"] += not excluded
        self.emit({
            "kind": "structure", "file": self.relative, "field": numeric._pointer(path),
            "saved": before, "regenerated": after, "metadata": excluded,
            "metadata_terms": terms, "metadata_only_table_columns": runtime_columns,
        })


def maps_pair(saved, regenerated, suffix, record, prefix=()):
    """Use the pinned parser and observer, as in the existing compare_complete.py."""
    observer = readings._Observer(Path(record.relative), ())
    left, labels, old_shapes = numeric._structured(saved, suffix, reading_observer=observer, side="saved")
    right, new_labels, new_shapes = numeric._structured(regenerated, suffix, reading_observer=observer, side="regenerated")
    observer.parsed(left, right, labels, new_labels, old_shapes, new_shapes, True)
    for path in sorted(left.keys() | right.keys() | labels.keys() | new_labels.keys(), key=numeric._pointer):
        record.scalar(prefix + path, observer.typed("saved", path), observer.typed("regenerated", path))
    for path in sorted(old_shapes.keys() | new_shapes.keys(), key=numeric._pointer):
        record.shape(prefix + path, old_shapes.get(path), new_shapes.get(path))


def json_lines(saved, regenerated, record):
    from itertools import zip_longest
    missing = object()
    def lines(path):
        with path.open("rb") as stream:
            yield from (row for row in stream if row.strip())
    for index, (left, right) in enumerate(zip_longest(lines(saved), lines(regenerated), fillvalue=missing)):
        if left is missing or right is missing:
            record.shape((index,), None if left is missing else ("jsonl_row",),
                         None if right is missing else ("jsonl_row",))
            walk_json(json.loads(right if left is missing else left, parse_float=readings._Number,
                                 parse_int=readings._Number, parse_constant=readings._Number,
                                 object_pairs_hook=numeric._json_object), (index,), record, left is not missing)
        elif left != right:
            maps_pair(left, right, ".json", record, (index,))


def walk_json(value, path, record, saved_side):
    if isinstance(value, (dict, list)):
        shape = ("object",) if isinstance(value, dict) else ("array", len(value))
        record.shape(path, shape if saved_side else None, None if saved_side else shape)
        for key, child in value.items() if isinstance(value, dict) else enumerate(value):
            walk_json(child, path + (key,), record, saved_side)
    else:
        leaf = typed(value)
        record.scalar(path, leaf if saved_side else MISSING, MISSING if saved_side else leaf)


class DiskMap:
    """Path-keyed SQLite sink for the pinned streaming parser."""
    def __init__(self, connection, table, kind):
        self.connection, self.table, self.kind = connection, table, kind

    def __setitem__(self, path, value):
        self.connection.execute(
            f"INSERT INTO {self.table} VALUES (?, ?, ?) ON CONFLICT(path,kind) DO UPDATE SET value=excluded.value",
            (json.dumps(path, ensure_ascii=True), self.kind, json.dumps(value, ensure_ascii=True, allow_nan=False)),
        )

    def __contains__(self, path):
        return self.connection.execute(f"SELECT 1 FROM {self.table} WHERE path=? AND kind=?",
                                       (json.dumps(path, ensure_ascii=True), self.kind)).fetchone() is not None


class NoMemo:
    def setdefault(self, key, default):
        return default


class DiskParser(stream_rules._Parser):
    """Same pinned tokenizer and path traversal, with disk-backed typed leaves."""
    def __init__(self, handle, connection, table):
        super().__init__(handle, vars(numeric), None, table)
        self.numbers = DiskMap(connection, table, "scalar")
        self.labels = self.numbers
        self.containers = DiskMap(connection, table, "shape")
        self.key_memo = NoMemo()
        self.number = readings._Number

    def scalar(self, value, path):
        self.numbers[path] = typed(value)


def large_json(saved, regenerated, refs, record, database):
    with database.open("xb"):
        pass
    connection = sqlite3.connect(database)
    try:
        connection.execute("PRAGMA journal_mode=OFF")
        connection.execute("PRAGMA cache_size=-8192")
        for name, path, reference in zip(("before", "after"), (saved, regenerated), refs, strict=True):
            connection.execute(f"CREATE TABLE {name} (path TEXT, kind TEXT, value TEXT, "
                               "PRIMARY KEY(path,kind)) WITHOUT ROWID")
            with path.open("rb") as handle:
                parser = DiskParser(handle, connection, name)
                parser.parse()
                stream_rules._same_ref(reference, parser.digest, parser.size)
            connection.commit()
        rows = connection.execute("""
          SELECT before.path,before.kind,before.value,after.value
            FROM before LEFT JOIN after USING(path,kind)
           WHERE after.value IS NULL OR before.value <> after.value
          UNION ALL
          SELECT after.path,after.kind,NULL,after.value
            FROM after LEFT JOIN before USING(path,kind)
           WHERE before.path IS NULL
        """)
        for raw_path, kind, left, right in rows:
            path = tuple(json.loads(raw_path))
            if kind == "scalar":
                record.scalar(path, json.loads(left) if left is not None else MISSING,
                              json.loads(right) if right is not None else MISSING)
            else:
                record.shape(path, json.loads(left) if left is not None else None,
                             json.loads(right) if right is not None else None)
    finally:
        connection.close()


def array_pair(left, right, path, record):
    import numpy as np
    if any(value is not None and (not isinstance(value, np.ndarray) or value.dtype.hasobject)
           for value in (left, right)):
        raise ValueError("Unsupported array type or object array")
    old_shape = ("ndarray", tuple(left.shape)) if left is not None else None
    new_shape = ("ndarray", tuple(right.shape)) if right is not None else None
    record.shape(path, old_shape, new_shape)
    old_names = left.dtype.names if left is not None else None
    new_names = right.dtype.names if right is not None else None
    if old_names or new_names:
        for key in sorted(set(old_names or ()) | set(new_names or ())):
            array_pair(left[key] if old_names and key in old_names else None,
                       right[key] if new_names and key in new_names else None, path + (key,), record)
        if left is not None and not old_names:
            plain_array_pair(left, None, path, record)
        if right is not None and not new_names:
            plain_array_pair(None, right, path, record)
        return
    plain_array_pair(left, right, path, record)


def plain_array_pair(left, right, path, record):
    import numpy as np
    if left is not None and right is not None and left.shape == right.shape and left.dtype == right.dtype:
        dtype = left.dtype
        if dtype.kind == "c" and dtype.itemsize <= 16:
            # Frozen np.ndindex appends the complex component after array indices.
            for component in ("real", "imag"):
                equal_shape_array(getattr(left, component), getattr(right, component), path, record, (component,))
            return
        if dtype.kind in "biuf" and dtype.itemsize <= 8:
            equal_shape_array(left, right, path, record)
            return

    def cells(value):
        value = value.item()
        return {"real": typed(value.real), "imag": typed(value.imag)} if isinstance(value, complex) else {None: typed(value)}

    def compare_at(index, old, new):
        a, b = cells(old) if old is not None else {}, cells(new) if new is not None else {}
        for component in sorted(a.keys() | b.keys(), key=str):
            tail = index + ((component,) if component is not None else ())
            record.scalar(path + tail, a.get(component, MISSING), b.get(component, MISSING))

    def in_shape(index, value):
        return value is not None and len(index) == value.ndim and all(i < n for i, n in zip(index, value.shape))

    if left is not None:
        for index in np.ndindex(left.shape):
            compare_at(index, left[index], right[index] if in_shape(index, right) else None)
    if right is not None:
        for index in np.ndindex(right.shape):
            if not in_shape(index, left):
                compare_at(index, None, right[index])


def equal_shape_array(left, right, path, record, component=()):
    import numpy as np
    offset = 0
    iterator = np.nditer([left, right], flags=["external_loop", "buffered", "zerosize_ok"],
                         op_flags=[["readonly"], ["readonly"]], order="C", buffersize=65536)
    for old, new in iterator:
        different = np.not_equal(old, new)
        if old.dtype.kind == "f":
            different &= ~(np.isnan(old) & np.isnan(new))
            different |= (old == 0) & (new == 0) & (np.signbit(old) != np.signbit(new))
        for position in np.flatnonzero(different):
            indices = tuple(map(int, np.unravel_index(offset + int(position), left.shape)))
            record.scalar(path + indices + component, typed(old[position].item()), typed(new[position].item()))
        offset += old.size


def arrays_pair(saved, regenerated, suffix, record):
    import numpy as np
    if suffix == ".npy":
        array_pair(np.load(saved, mmap_mode="r", allow_pickle=False),
                   np.load(regenerated, mmap_mode="r", allow_pickle=False), (), record)
        return
    for path in (saved, regenerated):
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            if len(names) != len(set(names)):
                raise ValueError("Duplicate NPZ member")
    with np.load(saved, allow_pickle=False) as left, np.load(regenerated, allow_pickle=False) as right:
        a, b = set(left.files), set(right.files)
        for key in sorted(a | b):
            array_pair(left[key] if key in a else None, right[key] if key in b else None, ("arrays", key), record)


def compare_values(saved, regenerated, suffix, refs, record, database):
    if suffix in {".npy", ".npz"}:
        arrays_pair(saved, regenerated, suffix, record)
    elif suffix == ".jsonl":
        json_lines(saved, regenerated, record)
    elif suffix == ".json" and max(row["bytes"] for row in refs) > SMALL_INPUT:
        large_json(saved, regenerated, refs, record, database)
    else:
        maps_pair(saved.read_bytes(), regenerated.read_bytes(), suffix, record)
