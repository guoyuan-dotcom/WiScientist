"""Deterministic research-evidence checks. No model calls, no scientific edits.

All submitted Python executes only in a clean temporary tree, inside one
offline sandbox (Docker on Linux or Seatbelt on macOS) without the source run. Unsupported
hosts fail closed. Comparison is recursive, with rel=1e-9 and abs=1e-12 for
finite numbers; labels, keys, sequence lengths and booleans must match exactly.
"""
from __future__ import annotations

import hashlib
from decimal import Decimal
import io
import json
import math
import operator
import os
from pathlib import Path
import random
import re
import shutil
import signal
import stat
import subprocess
import sys
import tarfile
import tempfile
import time

try:
    from tools.window_convergence import plan_details, record_details
except ImportError:
    from window_convergence import plan_details, record_details

DEFAULTS = {"evidence_spotcheck_units": 8, "evidence_unit_timeout_s": 120,
            "evidence_total_budget_s": 1200}
OPS = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge}


class EvidenceError(RuntimeError):
    pass


class EvidenceTimeout(EvidenceError):
    """A subprocess deadline, not a solver or validation failure."""
    pass


def paper_type_from_run(run, protocol):
    """The run identity is authoritative; old standalone fixtures may lack it."""
    path = Path(run) / "ledger.json"
    ledger = read_json(run, "ledger.json") if path.exists() else {}
    return ledger.get("settings", {}).get("paper_type") or protocol.get("paper_type") or "design"


def validate_analysis_window(protocol, results, analysis_kind=None, *, v112=True):
    if v112 and protocol.get("protocol_version") == 2 and (analysis_kind or protocol.get("analysis_kind")) == "A2":
        problems = plan_details(protocol.get("window_convergence_plan"))
        problems += record_details(results.get("window_convergence"), protocol.get("window_convergence_plan"))
        if problems:
            raise EvidenceError("; ".join(dict.fromkeys(problems)))


def settings(values):
    out = {k: values.get(k, v) for k, v in DEFAULTS.items()}
    for key, value in out.items():
        if type(value) is not int or value <= 0:
            raise EvidenceError(f"{key} must be a positive integer")
    if out["evidence_unit_timeout_s"] > 120:
        raise EvidenceError("evidence_unit_timeout_s cannot exceed 120")
    return out


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def loads(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise EvidenceError(f"duplicate JSON key: {key}")
            result[key] = value
        return result
    try:
        result = json.loads(raw, object_pairs_hook=pairs,
                            parse_constant=lambda x: (_ for _ in ()).throw(EvidenceError(f"nonfinite JSON: {x}")))
        canonical(result)  # also rejects overflowed exponents such as 1e999
        return result
    except (ValueError, TypeError, UnicodeError) as exc:
        raise EvidenceError(f"invalid JSON: {exc}") from exc


def safe_file(root, name):
    root = Path(root).resolve()
    path = root / name
    if not path.resolve().is_relative_to(root) or any(p.is_symlink() for p in (path, *path.parents) if p != root.parent):
        # macOS /var is a system symlink; callers always pass resolved roots.
        raise EvidenceError(f"unsafe evidence path: {name}")
    st = path.stat()
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        raise EvidenceError(f"evidence file must be regular and single-link: {name}")
    return path


def read_json(root, name):
    return loads(safe_file(root, name).read_bytes())


def git_bytes(root, *args):
    result = subprocess.run(["git", "--no-replace-objects", "-c", "core.hooksPath=/dev/null", *args],
                            cwd=root, capture_output=True, env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})
    if result.returncode:
        raise EvidenceError("git " + args[0] + ": " + result.stderr.decode(errors="replace").strip())
    return result.stdout


def tree_sim_hashes(root, commit):
    output = {}
    for row in git_bytes(root, "ls-tree", "-r", "-z", commit, "--", "sim/").split(b"\0"):
        if not row:
            continue
        head, name = row.split(b"\t", 1)
        mode, kind, oid = head.split()
        if kind != b"blob" or mode not in (b"100644", b"100755"):
            raise EvidenceError("non-regular file in registration tree: " + name.decode())
        output[name.decode()] = sha(git_bytes(root, "cat-file", "blob", oid.decode()))
    if not output:
        raise EvidenceError("registration tree has no sim/ files")
    return output


def sim_hashes(root):
    root = Path(root).resolve()
    sim = root / "sim"
    if not sim.is_dir() or sim.is_symlink():
        raise EvidenceError("missing regular sim/ directory")
    output = {}
    for path in sorted(sim.rglob("*")):
        if path.is_symlink():
            raise EvidenceError(f"symlink under sim/: {path.relative_to(root)}")
        if path.is_file():
            name = path.relative_to(root).as_posix()
            output[name] = sha(safe_file(root, name).read_bytes())
        elif not path.is_dir():
            raise EvidenceError(f"non-regular sim/ entry: {path}")
    return output


def export_tree(root, commit, destination):
    """Extract regular tracked files only. Never follow links or extract secrets."""
    # Linux replays use the same registered inputs as preflight. Never export
    # ledger, review data, a prior results.json or an old aggregated.json.
    paths = ("--", "sim/") if sys.platform == "linux" else ()
    with tarfile.open(fileobj=io.BytesIO(git_bytes(root, "archive", "--format=tar", commit, *paths))) as archive:
        for item in archive:
            path = Path(destination) / item.name
            if (not path.resolve().is_relative_to(Path(destination).resolve()) or
                    ".env" in path.parts or ".git" in path.parts):
                raise EvidenceError(f"unsafe registered tree member: {item.name}")
            if item.isdir():
                path.mkdir(parents=True, exist_ok=True)
            elif item.isfile():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(archive.extractfile(item).read())
                path.chmod(0o700 if item.mode & 0o111 else 0o600)
            else:
                raise EvidenceError(f"non-regular registered tree member: {item.name}")


def path_tokens(path):
    if not isinstance(path, str):
        raise EvidenceError("statistic JSON path must be a string")
    if path.startswith("/"):
        if re.search(r"~(?![01])", path):
            raise EvidenceError(f"invalid JSON pointer: {path}")
        return [p.replace("~1", "/").replace("~0", "~") for p in path[1:].split("/")]
    clean = path[2:] if path.startswith("$.") else path
    if not re.fullmatch(r"[A-Za-z_][\w-]*(?:\[\d+\]|\.[A-Za-z_][\w-]*)*", clean):
        raise EvidenceError(f"unparseable statistic JSON path: {path}")
    return re.findall(r"[A-Za-z_][\w-]*|\d+", clean)


def at(value, path):
    try:
        for token in path_tokens(path):
            value = value[int(token)] if isinstance(value, list) else value[token]
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise EvidenceError(f"statistic path not found: {path}") from exc
    return value


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def equal(a, b):
    if number(a) and number(b):
        return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(equal(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(equal(x, y) for x, y in zip(a, b))
    return a == b


def validate_protocol(p, earlier=(), paper_type="design", *, v112=True, analysis_kind=None):
    if not isinstance(p, dict):
        raise EvidenceError("protocol must be an object")
    if p.get("protocol_version") == 2:
        return validate_protocol_v2(p, paper_type, earlier, v112=v112, analysis_kind=analysis_kind)
    points = p.get("evaluation_points")
    if not isinstance(points, list) or not points:
        raise EvidenceError("evaluation_points must be a nonempty array")
    ids = []
    for point in points:
        if not isinstance(point, dict) or not isinstance(point.get("id"), str) or not point["id"]:
            raise EvidenceError("every evaluation point needs a nonempty string id")
        if not isinstance(point.get("parameters"), dict):
            raise EvidenceError("every evaluation point needs parameters")
        if "group" in point and (not isinstance(point["group"], str) or not point["group"]):
            raise EvidenceError("point group must be a nonempty string")
        ids.append(point["id"])
    if len(set(ids)) != len(ids):
        raise EvidenceError("duplicate evaluation point ids")
    for name in ("evaluation_seeds", "development_seeds"):
        seeds = p.get(name)
        if not isinstance(seeds, list) or not seeds or any(type(s) is not int or s < 0 for s in seeds):
            raise EvidenceError(name + " must contain nonnegative integer seeds")
        if len(set(seeds)) != len(seeds):
            raise EvidenceError(name + " repeats a seed")
    evaluation = set(p["evaluation_seeds"])
    if evaluation & set(p["development_seeds"]):
        raise EvidenceError("development/evaluation seed families overlap")
    for previous in earlier:
        if evaluation & set(previous["evaluation_seeds"] + previous["development_seeds"]):
            raise EvidenceError("evaluation seeds overlap an earlier family")
    rules = p.get("verdict_rules")
    if not isinstance(rules, list) or not rules or p.get("combine") not in ("all", "any"):
        raise EvidenceError("verdict_rules must be nonempty and combine must be all or any")
    rule_ids = []
    for rule in rules:
        if not isinstance(rule, dict) or not isinstance(rule.get("id"), str) or not rule["id"]:
            raise EvidenceError("verdict rule needs an id")
        rule_ids.append(rule["id"])
        tokens = path_tokens(rule.get("statistic"))
        if tokens[0] in ("evaluation_units", "previous_evaluation", "falsification_outcome"):
            raise EvidenceError("rule must refer to an aggregate statistic")
        if rule.get("comparison") not in OPS or not number(rule.get("threshold")):
            raise EvidenceError("unparseable rule comparison/threshold")
    if len(set(rule_ids)) != len(rule_ids):
        raise EvidenceError("duplicate verdict rule id")
    paths = p.get("result_macro_paths")
    if not isinstance(paths, dict):
        raise EvidenceError("protocol needs result_macro_paths mapping macros to JSON paths")
    for name, path in paths.items():
        if not re.fullmatch(r"[A-Za-z@]+", name):
            raise EvidenceError(f"invalid result macro name {name!r}: macro names are ASCII letters only "
                                "(a LaTeX control word cannot contain digits or underscores)")
        path_tokens(path)
    if paper_type == "analysis" and not any(path_tokens(r["statistic"])[0] == "analysis_validation" for r in rules):
        raise EvidenceError("analysis validation tolerance must be a verdict rule")
    return p


def _nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def _aggregate_path(path):
    tokens = path_tokens(path)
    if tokens[0] in ("evaluation_units", "previous_evaluation", "falsification_outcome"):
        raise EvidenceError("v2 rule must refer to an aggregate statistic")
    return tokens


def _interval_paths(interval):
    if not isinstance(interval, dict) or set(interval) != {"low", "high"}:
        raise EvidenceError("v2 interval needs low and high JSON paths")
    for path in interval.values():
        _aggregate_path(path)
    if path_tokens(interval["low"]) == path_tokens(interval["high"]):
        raise EvidenceError("v2 interval low and high must name different statistics")


def _oracle_interval(rule):
    """Explicit paths, or ci95_low/ci95_high siblings of oracle_statistic."""
    if "oracle_interval" in rule:
        return rule["oracle_interval"]
    tokens = path_tokens(rule["oracle_statistic"])
    parent = tokens[:-1]
    # JSON pointers avoid reconstructing dot paths or evaluating expressions.
    prefix = "/" + "/".join(t.replace("~", "~0").replace("/", "~1") for t in parent)
    prefix = prefix.rstrip("/")
    return {"low": prefix + "/ci95_low", "high": prefix + "/ci95_high"}


class _ProtocolProblems:
    """Collect independent failures, ordered by the submitted document."""
    def __init__(self, protocol):
        self.protocol, self.items = protocol, []

    def add(self, path, message):
        self.items.append((tuple(path), message))

    def check(self, condition, path, message):
        if not condition:
            self.add(path, message)
        return bool(condition)

    def call(self, path, function, *args):
        try:
            return function(*args)
        except EvidenceError as exc:
            self.add(path, str(exc))
            return None

    def interval(self, path, interval):
        if not self.check(isinstance(interval, dict), path,
                          "v2 interval needs low and high JSON paths; endpoint checks skipped"):
            return
        self.check(set(interval) == {"low", "high"}, path, "v2 interval needs exactly low and high JSON paths")
        tokens = [self.call(path + (key,), _aggregate_path, interval.get(key)) for key in ("low", "high")]
        if all(tokens):
            self.check(tokens[0] != tokens[1], path, "v2 interval low and high must name different statistics")

    def finish(self):
        def order(item):
            obj, indices = self.protocol, []
            for key in item[0]:
                if isinstance(obj, dict):
                    keys = list(obj)
                    indices.append(keys.index(key) if key in obj else len(keys))
                    obj = obj.get(key)
                elif isinstance(obj, list) and isinstance(key, int):
                    indices.append(key)
                    obj = obj[key] if key < len(obj) else None
                else:
                    indices.append(0)
                    obj = None
            return indices
        if self.items:
            lines = []
            for i, (path, message) in enumerate(sorted(self.items, key=order), 1):
                label, obj = "", self.protocol
                for key in path:
                    label += f"[{key}]" if isinstance(key, int) else ("." if label else "") + key
                    obj = obj.get(key) if isinstance(obj, dict) else (
                        obj[key] if isinstance(obj, list) and isinstance(key, int) and key < len(obj) else None)
                    if isinstance(obj, dict) and isinstance(obj.get("id"), str):
                        label += f" ({obj['id']})"
                lines.append(f"{i}. {label or 'protocol'}: {message}")
            raise EvidenceError("Protocol registration rejected:\n" + "\n".join(lines))


def validate_protocol_v2(p, paper_type, earlier=(), *, v112=True, analysis_kind=None):
    """v1.1.2: collect independent schema errors without executing submitted code."""
    d = _ProtocolProblems(p)
    points, rules, schemes = p.get("evaluation_points"), p.get("verdict_rules"), p.get("schemes", [])
    if not d.check(isinstance(points, list) and bool(points), ("evaluation_points",),
                   "must be a nonempty array; point and regime coverage checks skipped"):
        points = []
    point_map = {}
    for i, point in enumerate(points):
        path = ("evaluation_points", i)
        if not d.check(isinstance(point, dict), path, "must be an object; point fields skipped"):
            continue
        pid = point.get("id")
        if d.check(_nonempty(pid), path + ("id",), "needs a nonempty string id"):
            d.check(pid not in point_map, path + ("id",), "duplicate evaluation point ids")
            point_map[pid] = point.get("parameters")
        d.check(isinstance(point.get("parameters"), dict), path + ("parameters",), "must be an object")
        if "group" in point:
            d.check(_nonempty(point["group"]), path + ("group",), "point group must be a nonempty string")
    seeds = {}
    for name in ("evaluation_seeds", "development_seeds"):
        values = p.get(name)
        if d.check(isinstance(values, list) and bool(values) and
                   all(type(s) is int and s >= 0 for s in values), (name,),
                   "must contain nonnegative integer seeds; family overlap checks skipped if unreadable"):
            seeds[name] = set(values)
            d.check(len(seeds[name]) == len(values), (name,), "repeats a seed")
    if len(seeds) == 2:
        d.check(not seeds["evaluation_seeds"] & seeds["development_seeds"], ("evaluation_seeds",),
                "development/evaluation seed families overlap")
    for previous in earlier:
        if "evaluation_seeds" in seeds:
            d.check(not seeds["evaluation_seeds"] & set(previous["evaluation_seeds"] + previous["development_seeds"]),
                    ("evaluation_seeds",), "evaluation seeds overlap an earlier family")
    if not d.check(isinstance(rules, list) and bool(rules), ("verdict_rules",),
                   "must be nonempty; rule checks skipped"):
        rules = []
    d.check(p.get("combine") in ("all", "any"), ("combine",), "combine must be all or any")
    paths = p.get("result_macro_paths")
    if d.check(isinstance(paths, dict), ("result_macro_paths",),
               "protocol needs result_macro_paths mapping macros to JSON paths; bindings skipped"):
        for name, path in paths.items():
            d.check(bool(re.fullmatch(r"[A-Za-z@]+", name)), ("result_macro_paths", name),
                    f"invalid result macro name {name!r}: macro names are ASCII letters only")
            d.call(("result_macro_paths", name), path_tokens, path)
    runtime = p.get("runtime_design")
    if v112:
        d.check(isinstance(runtime, dict) and number(runtime.get("max_development_unit_s")) and
                0 <= runtime["max_development_unit_s"] <= 40, ("runtime_design", "max_development_unit_s"),
                "required finite measured development time must be between 0 and 40 seconds inclusive")
    shape = '{"id": "...", "role": "proposed|baseline|ablation|strongest_causal|oracle"} (oracle also needs "information")'
    if not d.check(isinstance(schemes, list), ("schemes",), "must be an array; scheme checks skipped; " + shape):
        schemes = []
    scheme_ids, roles = set(), {}
    for i, scheme in enumerate(schemes):
        path = ("schemes", i)
        if not d.check(isinstance(scheme, dict), path, "scheme must be an object; fields skipped; " + shape):
            continue
        sid, role = scheme.get("id"), scheme.get("role")
        if d.check(_nonempty(sid), path + ("id",), "scheme needs a nonempty id; " + shape):
            d.check(sid not in scheme_ids, path + ("id",), "duplicate v2 scheme id")
            scheme_ids.add(sid)
        if d.check(isinstance(role, str) and role in {"proposed", "ablation", "baseline", "strongest_causal", "oracle"},
                   path + ("role",), "scheme needs a valid role; " + shape):
            if _nonempty(sid):
                roles.setdefault(role, []).append(sid)
        if role == "ablation":
            d.check(_nonempty(scheme.get("removes")), path + ("removes",), "v2 ablation needs removes")
        if role == "oracle":
            d.check(_nonempty(scheme.get("information")), path + ("information",), "v2 oracle needs information; " + shape)
    kinds = {"comparative", "existence", "validation", "bound", "completeness", "engagement", "prediction"}
    comparative, engagement, rule_map, tokens_by_rule = [], [], {}, {}
    engagement_shape = ('{"id": "...", "kind": "engagement", "statistic": "$...", "comparison": ">=", '
                        '"threshold": 0.05, "threshold_basis": "practical", "basis_note": "...", '
                        '"decision_key": "<unit field compared>", "comparator": "<scheme id>", '
                        '"interval": {"low": "$...", "high": "$..."}}')
    for i, rule in enumerate(rules):
        path = ("verdict_rules", i)
        if not d.check(isinstance(rule, dict), path, "must be an object; rule fields skipped"):
            continue
        rid, kind = rule.get("id"), rule.get("kind")
        if d.check(_nonempty(rid), path + ("id",), "verdict rule needs an id"):
            d.check(rid not in rule_map, path + ("id",), "duplicate verdict rule id")
            rule_map[rid] = rule
        tokens = d.call(path + ("statistic",), _aggregate_path, rule.get("statistic"))
        tokens_by_rule[i] = tokens
        d.check(isinstance(rule.get("comparison"), str) and rule["comparison"] in OPS,
                path + ("comparison",), "unparseable rule comparison; expected <, <=, >, >=")
        d.check(number(rule.get("threshold")), path + ("threshold",), "unparseable rule threshold; expected finite number")
        d.check(isinstance(kind, str) and kind in kinds, path + ("kind",), "v2 verdict rule needs a valid kind")
        if kind in ("comparative", "existence", "engagement") or "interval" in rule:
            d.interval(path + ("interval",), rule.get("interval"))
        if kind == "comparative":
            comparative.append((i, rule))
            basis = rule.get("threshold_basis")
            d.check(basis in ("skeleton", "practical", "pilot"), path + ("threshold_basis",),
                    "comparative rule needs threshold_basis: skeleton, practical or pilot")
            d.check(_nonempty(rule.get("basis_note")), path + ("basis_note",), "comparative rule needs basis_note")
            d.check(isinstance(rule.get("comparator"), str) and rule["comparator"] in scheme_ids,
                    path + ("comparator",), "comparative comparator is not in schemes")
            if basis == "pilot":
                pilot = rule.get("pilot")
                valid = d.check(isinstance(pilot, dict) and all(number(pilot.get(k)) for k in ("value", "ci_low", "ci_high"))
                                and pilot["ci_low"] <= pilot["value"] <= pilot["ci_high"], path + ("pilot",),
                                "pilot needs a finite value inside its confidence interval")
                if isinstance(pilot, dict):
                    ss = pilot.get("seeds")
                    d.check(isinstance(ss, list) and bool(ss) and all(type(s) is int for s in ss)
                            and len(set(ss)) == len(ss) and "development_seeds" in seeds
                            and set(ss).issubset(seeds["development_seeds"]), path + ("pilot", "seeds"),
                            "pilot seeds must be a nonempty subset of development_seeds")
                if valid and number(rule.get("threshold")):
                    d.check(rule["threshold"] <= pilot["ci_high"], path + ("threshold",), "pilot threshold exceeds pilot.ci_high")
            if "oracle_statistic" in rule:
                ot = d.call(path + ("oracle_statistic",), _aggregate_path, rule["oracle_statistic"])
                if ot:
                    d.check("gain_oracle" in ot, path + ("oracle_statistic",), "oracle_statistic must name gain_oracle")
                    d.interval(path + ("oracle_interval",), _oracle_interval(rule))
            elif paper_type == "design":
                d.add(path + ("oracle_statistic",),
                      'design comparative rule needs oracle_statistic; "oracle_statistic": "$.comparisons.<comparator>.gain_oracle.value"')
            if paper_type == "design" and tokens:
                d.check("gain_causal" in tokens, path + ("statistic",), "design comparative statistic must name gain_causal")
        elif kind == "engagement":
            engagement.append((i, rule))
            d.check(rule.get("threshold_basis") == "practical" and (not v112 or _nonempty(rule.get("basis_note"))) and
                    _nonempty(rule.get("decision_key")) and isinstance(rule.get("comparator"), str)
                    and rule["comparator"] in scheme_ids, path,
                    "engagement needs practical threshold_basis, basis_note, decision_key and comparator; " + engagement_shape)
            d.check(rule.get("comparison") in (">", ">=") and number(rule.get("threshold")) and 0 <= rule["threshold"] <= 1,
                    path + ("threshold",), "engagement must register a fraction floor between zero and one; " + engagement_shape)
        elif kind == "prediction":
            d.check(paper_type == "analysis", path + ("kind",),
                    "design studies register structural claims as kind: existence")
            if "estimated" in rule:
                d.check(type(rule["estimated"]) is bool, path + ("estimated",), "must be boolean")
            if rule.get("estimated") is not False and "interval" not in rule:
                d.add(path + ("interval",), "estimated prediction needs low/high paths; only exact structural results may set estimated: false")
        if v112 and paper_type == "analysis" and tokens and tokens[0] == "analysis_validation":
            d.check(kind == "validation", path + ("kind",), "analysis_validation max_error requires kind: validation, not prediction")
    if paper_type == "analysis":
        d.check(any(t and t[0] == "analysis_validation" for t in tokens_by_rule.values()),
                ("verdict_rules",), "analysis validation tolerance must be a verdict rule")
    if v112 and paper_type == "analysis":
        if (analysis_kind or p.get("analysis_kind")) == "A2":
            for problem in plan_details(p.get("window_convergence_plan")):
                d.add(("window_convergence_plan",), problem)
        entries = p.get("analysis_validation", p.get("analysis_results", []))
        if d.check(isinstance(entries, list), ("analysis_validation",), "must be an array; validation coverage skipped"):
            for index, entry in enumerate(entries):
                matching = [r for i, r in enumerate(rules) if isinstance(r, dict) and
                            tokens_by_rule.get(i) == ["analysis_validation", str(index), "max_error"] and
                            r.get("kind") == "validation" and r.get("comparison") in ("<", "<=")]
                tolerance = entry.get("tolerance") if isinstance(entry, dict) else None
                d.check(bool(matching) and (tolerance is None or any(r.get("threshold") == tolerance for r in matching)),
                        ("analysis_validation", index), "each analysis max_error needs its registered validation tolerance rule")
        for name in ("predictions", "predicted_trends", "predicted_crossovers", "predicted_optima", "predicted_slopes"):
            if name not in p:
                continue
            entries = p[name]
            if not d.check(isinstance(entries, list), (name,), "must be an array of {description, rule} objects; prediction coverage skipped"):
                continue
            for i, entry in enumerate(entries):
                rid = entry if isinstance(entry, str) else entry.get("rule") if isinstance(entry, dict) else None
                d.check(isinstance(rid, str) and rid in rule_map and rule_map[rid].get("kind") == "prediction", (name, i),
                        'every declared prediction must name a kind: prediction rule; expected {"description": "...", "rule": "<rule id>"} or a rule id')
    if paper_type == "design" and comparative:
        proposed, causal, oracle = (roles.get(k, []) for k in ("proposed", "strongest_causal", "oracle"))
        d.check(len(proposed) == 1 and bool(causal) and len(oracle) == 1, ("schemes",),
                "v2 design needs exactly one proposed, strongest_causal comparator(s), and exactly one oracle")
        tuning = p.get("tuning")
        if d.check(isinstance(tuning, dict), ("tuning",), "v2 design needs symmetric tuning; budget/grid checks skipped"):
            budget, grid, applies = (tuning.get(k) for k in ("budget", "grid", "applies_to"))
            d.check(isinstance(budget, dict) and type(budget.get("draws")) is int and budget["draws"] > 0
                    and budget.get("seeds") == "development" and isinstance(grid, dict) and bool(grid)
                    and all(_nonempty(k) and isinstance(v, list) and bool(v) for k, v in grid.items()), ("tuning",),
                    "tuning needs one positive draws budget, development seeds and a nonempty shared grid")
            d.check(isinstance(applies, list) and all(isinstance(s, str) and s in scheme_ids for s in applies)
                    and len(set(applies)) == len(applies) and set(proposed + causal).issubset(applies), ("tuning", "applies_to"),
                    "tuning.applies_to must include proposed and every strongest_causal comparator")
        for i, rule in comparative:
            d.check(any(r.get("comparator") == rule.get("comparator") and r.get("for_rule", rule.get("id")) == rule.get("id")
                        for _, r in engagement), ("verdict_rules", i),
                    "comparative rule lacks a corresponding engagement rule; " + engagement_shape)
        for i, rule in engagement:
            if "for_rule" in rule:
                d.check(any(r.get("id") == rule["for_rule"] for _, r in comparative),
                        ("verdict_rules", i, "for_rule"), "engagement for_rule must name a comparative rule")
        regime = p.get("regime")
        if not d.check(isinstance(regime, list) and bool(regime), ("regime",),
                       "v2 comparative design needs a nonempty regime array; sweep checks skipped"):
            regime = []
        for i, item in enumerate(regime):
            path = ("regime", i)
            if not d.check(isinstance(item, dict), path, "must be an object; regime fields skipped"):
                continue
            for field in ("parameter", "definition", "basis"):
                d.check(_nonempty(item.get(field)), path + (field,), "regime needs nonempty " + field)
            d.check(type(item.get("bounded")) is bool, path + ("bounded",), "regime needs bounded boolean")
            sweep, cross = item.get("sweep"), item.get("predicted_crossover")
            if d.check(isinstance(sweep, dict) and number(sweep.get("min")) and number(sweep.get("max")) and number(cross),
                       path + ("sweep",), "needs finite min/max and predicted_crossover; sweep range checks skipped"):
                low, high = sweep["min"], sweep["max"]
                d.check(low < cross < high, path + ("predicted_crossover",), "predicted_crossover must be strictly inside sweep")
                if item.get("bounded") is False:
                    d.check(low > 0 and high / low >= 10, path + ("sweep",), "unbounded regime sweep must span at least a decade with positive min")
                elif item.get("bounded") is True and not _nonempty(item.get("bounded_note")):
                    feasible = item.get("feasible")
                    d.check(isinstance(feasible, dict) and all(number(feasible.get(k)) for k in ("min", "max"))
                            and low <= feasible["min"] < feasible["max"] <= high, path + ("feasible",),
                            "bounded regime needs full feasible min/max coverage or bounded_note")
            else:
                low = high = None
            ids = item.get("points")
            valid_ids = d.check(isinstance(ids, list) and bool(ids) and all(isinstance(pid, str) and pid in point_map for pid in ids)
                               and len(set(ids)) == len(ids), path + ("points",), "regime points must be distinct registered evaluation point ids")
            key, derived = item.get("parameter_key"), item.get("derived_from")
            if not _nonempty(key):
                if d.check(isinstance(derived, list) and bool(derived) and all(_nonempty(k) for k in derived),
                           path + ("derived_from",), "regime needs parameter_key or nonempty derived_from keys"):
                    if valid_ids:
                        d.check(all(isinstance(point_map[pid], dict) and number(point_map[pid].get(k)) for pid in ids for k in derived),
                                path + ("derived_from",), "derived_from inputs must be finite point parameters")
                key = item.get("parameter")
            if valid_ids and all(isinstance(point_map[pid], dict) for pid in ids) and _nonempty(key) and low is not None:
                values = [point_map[pid].get(key) for pid in ids]
                d.check(all(number(v) for v in values) and low <= min(values) <= max(values) <= high and min(values) < cross < max(values),
                        path + ("points",), "regime point values must lie inside sweep and straddle predicted_crossover")
            elif valid_ids:
                d.add(path + ("points",), "point value checks skipped: unreadable parameters, parameter key or sweep")
    d.finish()
    return p


def require_protocol_version(run, protocol, *, legacy_smoke=False):
    """Use the copied contract, never the mutable global contract or old ledger state."""
    if legacy_smoke:
        return  # The offline v1 stub is a compatibility fixture, not a new study.
    for name in ("TASK.md", "EVIDENCE.md", "STYLE.md"):
        path = Path(run) / name
        if path.is_file() and re.search(r"<!-- contract-version: 1\.1(?:\.\d+)? -->", path.read_text(encoding="utf-8-sig")):
            if protocol.get("protocol_version") != 2:
                raise EvidenceError("contract v1.1 requires protocol_version: 2")
            return


def validate_unit(unit, point, seed):
    if not isinstance(unit, dict) or unit.get("point") != point or type(unit.get("seed")) is not int or unit["seed"] != seed:
        raise EvidenceError("unit point/seed does not match request")
    if not isinstance(unit.get("status"), str) or not unit["status"].strip() or not isinstance(unit.get("values"), dict):
        raise EvidenceError("unit must have a status and values object")
    canonical(unit)
    return unit


def isolated_run(tree, python, args, timeout, *, retry_timeout=False, remaining_timeout=None):
    """v2 replays retry a deadline once, serially, after killing its process group.

    Recompute the caller's remaining wall budget before the second attempt;
    solver exits, invalid output and other errors are never retried. v1 keeps
    its original single-attempt behavior.
    """
    try:
        return _isolated_run_once(tree, python, args, timeout)
    except EvidenceTimeout:
        if not retry_timeout:
            raise
        limit = remaining_timeout() if remaining_timeout else timeout
        return _isolated_run_once(tree, python, args, min(timeout, limit))


def _isolated_run_once(tree, python, args, timeout):
    """Run registered code on an isolated copy. Never fall back to host Python."""
    if sys.platform == "linux":
        from runtime.linux import replay
        from sandbox import SandboxError
        if timeout <= 0:
            raise EvidenceTimeout("Evidence deadline expired before Docker launch")
        try:
            result = replay(Path(tree).resolve(), args, timeout)
        except SandboxError as exc:
            if exc.kind == "timeout":
                raise EvidenceTimeout(f"Evidence exceeded {timeout:g} seconds") from exc
            raise EvidenceError(f"Docker evidence {exc.kind}: {exc}") from exc
        if result.returncode:
            raise EvidenceError(f"evidence command exit {result.returncode}: {result.stderr[-1000:]}")
        return result.stdout
    sandbox = shutil.which("sandbox-exec")
    if sys.platform != "darwin" or not sandbox:
        raise EvidenceError("isolated evidence execution requires macOS sandbox-exec")
    tree = Path(tree).resolve()
    python = Path(python).absolute()
    if not python.is_file():
        raise EvidenceError(f"executor interpreter missing: {python}")
    home = tree / ".evidence-home"
    home.mkdir(exist_ok=True)
    temp = tree / ".evidence-tmp"
    temp.mkdir(exist_ok=True)
    roots = {str(tree), str(python.parent.parent), str(python.resolve().parent.parent),
             "/System", "/usr/lib", "/usr/share", "/dev", "/opt/homebrew", "/Library/Apple"}
    # Keep macOS runtime/IPC operations available, but default-deny file data,
    # writes, executable mappings and all network operations. Only the clean
    # tree and the system/Python runtime roots are readable below.
    # dyld opens the root directory during startup. This literal grants no
    # access to its descendants (in particular, no home/run data access).
    profile = '(version 1)\n(allow default)\n(deny file-read* file-write* file-map-executable network*)\n(allow file-read-metadata)\n(allow file-read* (literal "/"))\n'
    profile += "\n".join(f"(allow file-read* file-map-executable (subpath {json.dumps(p)}))" for p in sorted(roots))
    profile += f'\n(allow file-write* (subpath {json.dumps(str(tree))}))\n(deny network*)\n'
    env = {"PATH": str(python.parent) + ":/usr/bin:/bin", "HOME": str(home), "TMPDIR": str(temp),
           "LANG": "en_US.UTF-8", "PYTHONHASHSEED": "0", "PYTHONNOUSERSITE": "1",
           "PYTHONDONTWRITEBYTECODE": "1", "MPLCONFIGDIR": str(home / "matplotlib")}
    for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS",
                "VECLIB_MAXIMUM_THREADS", "BLIS_NUM_THREADS"):
        env[key] = "1"
    with tempfile.TemporaryFile(dir=tree) as stdout, tempfile.TemporaryFile(dir=tree) as stderr:
        child = subprocess.Popen([sandbox, "-p", profile, str(python), "-B", "-s", *args],
                                 cwd=tree, env=env, stdout=stdout, stderr=stderr, start_new_session=True)
        try:
            child.wait(timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            os.killpg(child.pid, signal.SIGKILL)
            child.wait()
            raise EvidenceTimeout(f"evidence command exceeded {timeout:g} seconds") from exc
        finally:
            # Do not leave background descendants after an otherwise successful unit.
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        stdout.seek(0); stderr.seek(0)
        out, err = stdout.read(8_000_001), stderr.read(8_000_001)
        if len(out) > 8_000_000 or len(err) > 8_000_000:
            raise EvidenceError("evidence command output exceeds 8 MB")
        if child.returncode:
            raise EvidenceError(f"evidence command exit {child.returncode}: {err.decode(errors='replace')[-1000:]}")
        return out.decode("utf-8")


def preflight(run, protocol, registrations, python, limits, paper_type="design"):
    previous = [r["protocol"] for r in registrations]
    ledger = read_json(run, "ledger.json") if (Path(run) / "ledger.json").exists() else {}
    validate_protocol(protocol, previous, paper_type,
                      analysis_kind=ledger.get("settings", {}).get("analysis_kind"))
    before = sim_hashes(run)
    for name in ("sim/evaluate_point.py", "sim/aggregate.py", "sim/protocol.json"):
        if name not in before:
            raise EvidenceError("registration prerequisite missing: " + name)
    # Only current sim/ prerequisites are copied; no results or control-plane
    # records are exposed to the development-seed smoke test.
    with tempfile.TemporaryDirectory(prefix="wara-registration-") as td:
        tree = Path(td).resolve()
        for name in before:
            dst = tree / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(safe_file(run, name).read_bytes())
        point, seed = protocol["evaluation_points"][0]["id"], protocol["development_seeds"][0]
        started = time.monotonic()
        output = isolated_run(tree, python, ["sim/evaluate_point.py", "--point", point, "--seed", str(seed)],
                              min(limits["evidence_unit_timeout_s"], limits["evidence_total_budget_s"]))
        unit = validate_unit(loads(output), point, seed)
        if unit["status"] != "ok":
            raise EvidenceError("registration development unit failed: " + unit["status"])
        # A second sandboxed replay must reproduce the first (E3 compares replays with committed
        # records at 1e-9, so an evaluator that is not deterministic can never pass it). Added
        # 30 Sep 2026 after three ray-traced runs failed E3 on every sampled unit: multi-threaded
        # or auto-selected ray-tracing backends give run-to-run differences of 1e-5 to 1e-3.
        again = validate_unit(loads(isolated_run(tree, python, ["sim/evaluate_point.py", "--point", point, "--seed", str(seed)],
                                                 min(limits["evidence_unit_timeout_s"], limits["evidence_total_budget_s"]))), point, seed)
        if again["status"] != unit["status"] or not equal(again["values"], unit["values"]):
            raise EvidenceError(f"registration development unit is not reproducible: two sandboxed replays of {point}/{seed} differ; "
                                "make sim/evaluate_point.py deterministic before registering (seed every random stream, pin the "
                                "ray-tracing backend explicitly, run single-threaded: drjit.set_thread_count(1))")
        if sim_hashes(tree) != before:
            raise EvidenceError("entry point modified registration prerequisites")
    if sim_hashes(run) != before:
        raise EvidenceError("sim/ changed during registration preflight")
    return {"ok": True, "unit": unit, "elapsed_seconds": time.monotonic() - started, "sim_sha256": before}


def completeness(protocol, units, *, v112=True):
    if not isinstance(units, list):
        raise EvidenceError("evaluation_units must be an array")
    expected = {(p["id"], s) for p in protocol["evaluation_points"] for s in protocol["evaluation_seeds"]}
    actual = []
    for unit in units:
        if not isinstance(unit, dict):
            raise EvidenceError("unit is not an object")
        validate_unit(unit, unit.get("point"), unit.get("seed"))
        if v112 and protocol.get("protocol_version") == 2:
            validate_unit_attempts(unit)
            validate_failed_unit_error(unit)
        key = (unit["point"], unit["seed"])
        if key not in expected:
            raise EvidenceError(f"unregistered unit: {key}")
        actual.append(key)
    if len(actual) != len(set(actual)):
        raise EvidenceError("repeated evaluation unit")
    missing = expected - set(actual)
    if missing:
        raise EvidenceError(f"missing {len(missing)} evaluation units")


def failure_record(exc, elapsed_s, stderr=""):
    """Driver helper: bounded diagnostics stay outside scientific values."""
    error = {"type": type(exc).__name__, "message": str(exc) or type(exc).__name__,
             "stderr": "\n".join(str(stderr).splitlines()[-20:])}
    # Bound the entire UTF-8 JSON error object, including escaping/field names.
    for key in ("type", "message", "stderr"):
        error[key] = error[key][:1000] if key != "stderr" else error[key][-4096:]
    while len(json.dumps(error, ensure_ascii=False).encode("utf-8")) > 4096:
        key = "stderr" if error["stderr"] else "message"
        error[key] = error[key][1:] if key == "stderr" else error[key][:-1]
    record = {"error": error, "elapsed_s": elapsed_s}
    validate_failed_unit_error({"point": "driver", "seed": 0, "status": "execution_failure", **record})
    return record


def validate_failed_unit_error(unit):
    if unit["status"] == "ok":
        return
    error, elapsed = unit.get("error"), unit.get("elapsed_s")
    if (not isinstance(error, dict) or not all(_nonempty(error.get(k)) for k in ("type", "message"))
            or not isinstance(error.get("stderr"), str) or len(error["stderr"].splitlines()) > 20
            or len(json.dumps(error, ensure_ascii=False).encode("utf-8")) > 4096
            or not number(elapsed) or elapsed < 0):
        raise EvidenceError(f"unit {unit['point']}/{unit['seed']}: non-ok status requires error "
                            "{type, message, stderr (last <=20 lines; error <=4096 UTF-8 bytes)} "
                            "and finite nonnegative elapsed_s")


def validate_unit_attempts(unit):
    """The driver stores timing metadata; it is not part of scientific values."""
    label = f"unit {unit['point']}/{unit['seed']}"
    attempts = unit.get("attempts")
    if type(attempts) is not int or attempts not in (1, 2):
        raise EvidenceError(label + ": attempts must be 1 or 2")
    status = re.sub(r"[ -]+", "_", unit["status"].lower())
    values = unit.get("values", {})
    explicit_timeout = (values.get("error_type") == "TimeoutExpired" or
                        re.search(r"\btimed out after [\d.]+ seconds\b", str(values.get("error", ""))))
    if (status in {"timeout", "timed_out", "time_limit", "time_limit_exceeded", "timeoutexpired"}
            or (status != "ok" and explicit_timeout)) and attempts != 2:
        raise EvidenceError(label + ": time-limit status requires attempts == 2 (one serial retry)")
    if attempts == 2 and (not number(unit.get("first_attempt_elapsed_s")) or unit["first_attempt_elapsed_s"] < 0):
        raise EvidenceError(label + ": retried unit requires finite first_attempt_elapsed_s >= 0")


def verdict(protocol, aggregates, *, paper_type=None):
    rows = []
    for rule in protocol["verdict_rules"]:
        value = at(aggregates, rule["statistic"])
        if not number(value):
            raise EvidenceError("verdict statistic must be finite and numeric: " + rule["statistic"])
        rows.append({**rule, "value": value, "outcome": OPS[rule["comparison"]](value, rule["threshold"])})
    combine = protocol["combine"]
    result = {"rules": rows, "combine": combine,
              "overall": (all if combine == "all" else any)(r["outcome"] for r in rows)}
    if protocol.get("protocol_version") != 2:
        return result
    study_type = paper_type or protocol.get("paper_type") or "design"
    if study_type != "analysis" and any(r["kind"] == "prediction" for r in rows):
        raise EvidenceError("design studies register structural claims as kind: existence")
    attribution = {}
    for row in rows:
        kind = row["kind"]
        if kind in {"comparative", "existence", "engagement"}:
            low, high = _interval_values(aggregates, row["interval"], row["value"])
            row["effect_class"] = _effect_class(row["comparison"], low, high, row["outcome"])
            if kind == "engagement" and not 0 <= low <= row["value"] <= high <= 1:
                raise EvidenceError("engagement interval must describe a fraction between zero and one")
        elif kind == "prediction" and "interval" in row:
            _interval_values(aggregates, row["interval"], row["value"])
            row["effect_class"] = "pass" if row["outcome"] else "fail"
        else:
            row["effect_class"] = "pass" if row["outcome"] else "fail"
        if kind == "comparative" and "oracle_statistic" in row:
            oracle = at(aggregates, row["oracle_statistic"])
            low, high = _interval_values(aggregates, _oracle_interval(row), oracle)
            oracle_class = _effect_class(row["comparison"], low, high, OPS[row["comparison"]](oracle, row["threshold"]))
            if oracle_class == "material":
                if row["effect_class"] == "material":
                    label = "causal_material"
                else:  # A material mechanism can still have small, null or adverse causal gain.
                    label = "causal_gap"
                    row["gap"] = oracle - row["value"]
                    if not number(row["gap"]):
                        raise EvidenceError("oracle minus causal gain must be finite")
            else:
                label = "mechanism_" + oracle_class  # null, small or adverse; never no attribution.
            row.update(oracle_value=oracle, oracle_effect_class=oracle_class, attribution=label)
            attribution[row["id"]] = label
    failed = [r for r in rows if not r["outcome"]]
    comparisons = [r for r in failed if r["kind"] == "comparative"]
    if any(r["kind"] == "completeness" for r in failed):
        cls = "incomplete"
    elif any(r["kind"] in {"validation", "bound"} for r in failed):
        cls = "validation_failed"
    elif any(r["kind"] == "engagement" for r in failed):
        cls = "not_engaged"
    elif result["overall"]:
        cls = "material_true"
    elif study_type == "analysis" and any(r["kind"] == "prediction" for r in failed):
        cls = "prediction_false"
    elif comparisons and all(r["effect_class"] == "small" for r in comparisons):
        cls = "small_effect"
    elif any(r["effect_class"] == "adverse" for r in comparisons):
        cls = "adverse"
    else:
        cls = "null"
    result.update(outcome_class=cls, attribution=attribution)
    return result


def _interval_values(aggregates, interval, value):
    low, high = at(aggregates, interval["low"]), at(aggregates, interval["high"])
    if not all(number(v) for v in (low, value, high)) or not low <= value <= high:
        raise EvidenceError("v2 interval must be finite and contain its statistic")
    return low, high


def _effect_class(comparison, low, high, outcome):
    if low <= 0 <= high:
        return "null"
    expected = low > 0 if comparison in (">", ">=") else high < 0
    return ("material" if outcome else "small") if expected else "adverse"


def same_verdict_outcomes(left, right):
    """Replay comparison ignores v2 interpretive annotations, not rule identities."""
    if not isinstance(left, dict) or not isinstance(right, dict):
        return False
    return (left.get("overall") == right.get("overall") and
            [(r.get("id"), r.get("outcome")) for r in left.get("rules", [])] ==
            [(r.get("id"), r.get("outcome")) for r in right.get("rules", [])])


def first_unit_commit(root, registration, initial=False):
    for commit in git_bytes(root, "rev-list", "--reverse", "HEAD", "--", "results.json",
                            "evaluation_units.json", "sim/evaluation_units.json").decode().splitlines():
        if initial:
            names = git_bytes(root, "ls-tree", "-r", "--name-only", commit).decode().splitlines()
            if any(name in names for name in ("results.json", "evaluation_units.json", "sim/evaluation_units.json")):
                return commit
        try:
            obj = loads(git_bytes(root, "show", f"{commit}:results.json"))
        except EvidenceError:
            continue
        if initial or obj.get("registration_commit") == registration:
            return commit
        if any(p.get("registration_commit") == registration for p in obj.get("previous_evaluation", []) if isinstance(p, dict)):
            return commit
    return None


def history_checks(run, registrations):
    """Read-only E2: ancestry, registered tree integrity, effective sim snapshot."""
    problems, rows = [], []
    current = sim_hashes(run)
    head = git_bytes(run, "rev-parse", "HEAD").decode().strip()
    committed = tree_sim_hashes(run, head)
    for i, record in enumerate(registrations):
        commit = record["commit_hash"]
        registered = tree_sim_hashes(run, commit)
        first = first_unit_commit(run, commit, initial=i == 0)
        ancestors = git_bytes(run, "rev-list", first).decode().splitlines() if first else []
        before = bool(first and commit != first and commit in ancestors)
        if not before:
            problems.append(f"registration {commit} does not strictly precede its first results commit")
        if registered != record["sim_sha256"]:
            problems.append(f"registration {commit} manifest differs from its committed tree")
        if loads(git_bytes(run, "show", f"{commit}:sim/protocol.json")) != record["protocol"]:
            problems.append(f"registration {commit} protocol differs from its committed tree")
        changed = [name for name, digest in registered.items()
                   if current.get(name) != digest or committed.get(name) != digest]
        superseded = i < len(registrations) - 1
        if changed and not superseded:
            problems.append("registered sim/ files changed: " + ", ".join(changed))
        if commit not in git_bytes(run, "rev-list", head).decode().splitlines():
            problems.append(f"registration {commit} is not an ancestor of HEAD")
        rows.append({"registration_commit": commit, "first_results_commit": first,
                     "strictly_before": before, "changed_files": changed, "superseded": superseded})
    return problems, rows


def choose_units(families, k, seed_hex):
    rng = random.Random(int(seed_hex, 16))
    pool, groups = [], {}
    for family, (record, units) in enumerate(families):
        labels = {p["id"]: p.get("group", p["id"]) for p in record["protocol"]["evaluation_points"]}
        for index, unit in enumerate(units):
            key = (family, index)
            pool.append(key)
            groups.setdefault((family, labels.get(unit.get("point"))), []).append(key)
    count = min(k, len(pool))
    if count >= len(groups):
        selected = [rng.choice(group) for group in groups.values()]
        selected += rng.sample([key for key in pool if key not in selected], count - len(selected))
    else:
        selected = rng.sample(pool, count)
    return selected


def macro_bindings_check(run, bindings, *, allow_additional=False, _inputs=None):
    """Validate formatted macros against their exact registered source, not a
    coincidentally equal number elsewhere. Formatting precision may round it.
    Phase A requires an explicit source for every macro. After verification,
    check the original bindings; v2 style_lint also uses this same validator
    for official Phase B bindings against the byte-frozen results.json.
    _inputs is an internal, read-only (data, definitions) snapshot, allowing
    per-binding diagnostics without re-reading large artifacts for each macro.
    """
    try:
        from tools.gates import _parse_macro_definitions, _reported_numbers, _number_matches_json
    except ModuleNotFoundError:  # tools/gates.py invoked by absolute path
        from gates import _parse_macro_definitions, _reported_numbers, _number_matches_json
    if _inputs is None:
        data = read_json(run, "results.json")
        definitions = _parse_macro_definitions(safe_file(run, "results.tex").read_text())
    else:
        data, definitions = _inputs
    if not definitions:
        raise EvidenceError("results.tex contains no result macros")
    words = dict(zip("zero one two three four five six seven eight nine".split(), range(10)))
    for name, body, _ in definitions:
        if name not in bindings:
            if allow_additional:
                continue
            raise EvidenceError(f"result macro has no registered JSON path: {name}")
        value = at(data, bindings[name])
        rendered = body.strip()
        if rendered.lower() in words and number(value) and value == words[rendered.lower()]:
            continue
        if isinstance(value, str) and rendered == value:
            continue
        if value is None and rendered.lower() in {"na", "n/a", "—", "-", "null", "none"}:
            continue
        numbers = _reported_numbers(body)
        if number(value) and len(numbers) == 1 and not numbers[0][2]:
            # A rendering that denotes exactly the stored double (for example the 17-digit repr
            # 0.10000000000000001 of 0.1) reports its source; only its text differs from the JSON.
            try:
                if float(numbers[0][1]) == float(value):
                    continue
            except (OverflowError, ValueError):
                pass
        if not number(value) or not numbers or not all(
                _number_matches_json(token, num, percent, [Decimal(str(value))])
                for token, num, percent in numbers):
            raise EvidenceError(f"result macro {name} does not report its registered source {bindings[name]}")


def verified_hashes(run):
    result = read_json(run, "results.json")
    return {"results_json": sha(safe_file(run, "results.json").read_bytes()),
            "evaluation_units": sha(canonical({"current": result.get("evaluation_units"),
                                               "previous": result.get("previous_evaluation", [])})),
            "sim": sim_hashes(run)}


def verify(run, ledger, python, seed_hex):
    """Collect E1–E5 failures instead of invoking any executor repair."""
    run = Path(run).resolve()
    started = time.monotonic()
    limits = settings(ledger.get("settings", {}))
    # Replaying older receipts must not retroactively demand newly registered
    # fields. The copied contract, not today's global contract, selects schema.
    v112 = any(re.search(r"<!-- contract-version: 1\.1\.(?:[2-9]|[1-9]\d+) -->",
                        (run / name).read_text(encoding="utf-8-sig"))
               for name in ("TASK.md", "EVIDENCE.md", "STYLE.md") if (run / name).is_file())
    failures, checks, sampled = [], {}, []
    report = {"version": 1, "passed": False, "seed_hex": seed_hex,
              "sampling": "uniform within groups when k covers groups; uniform remaining units", "checks": checks,
              "failures": failures, "sampled_units": sampled}
    def fail(stage, exc):
        failures.append(f"{stage}: {str(exc).replace(chr(10), ' ')}")
        checks[stage] = False
    def timeout():
        remaining = limits["evidence_total_budget_s"] - (time.monotonic() - started)
        if remaining <= 0:
            raise EvidenceError("total evidence wall-time budget exhausted")
        return min(limits["evidence_unit_timeout_s"], remaining)
    try:
        initial_hashes = verified_hashes(run)
        results = read_json(run, "results.json")
        registrations = ledger.get("registrations", [])
        if not registrations:
            raise EvidenceError("no orchestrator registration record")
        latest = registrations[-1]
        if results.get("registration_commit") != latest["commit_hash"]:
            raise EvidenceError("results.json registration_commit does not match the latest receipt")
        previous = results.get("previous_evaluation", [])
        if not isinstance(previous, list) or len(previous) != len(registrations) - 1:
            raise EvidenceError("previous_evaluation must retain each earlier registered family once")
        families = []
        for i, record in enumerate(registrations):
            validate_protocol(record["protocol"], [r["protocol"] for r in registrations[:i]], ledger.get("settings", {}).get("paper_type", "design"), v112=v112,
                              analysis_kind=ledger.get("settings", {}).get("analysis_kind"))
            container = results if i == len(registrations) - 1 else previous[i]
            if container.get("registration_commit") != record["commit_hash"]:
                raise EvidenceError("previous evaluation registration order/identity mismatch")
            families.append((record, container.get("evaluation_units")))
    except (EvidenceError, OSError, TypeError, KeyError) as exc:
        fail("E1", exc)
        report["elapsed_seconds"] = time.monotonic() - started
        return report
    for stage in ("E1", "E2", "E3", "E4", "E5"):
        checks[stage] = True
    for record, units in families:
        try:
            completeness(record["protocol"], units, v112=v112)
        except (EvidenceError, TypeError, KeyError) as exc:
            fail("E1", exc)
        for unit in units or []:
            if not isinstance(unit, dict) or unit.get("seed") not in record["protocol"]["evaluation_seeds"]:
                fail("E2", "unit seed is outside its registered family")
        if record is not latest:
            try:
                first = first_unit_commit(run, record["commit_hash"])
                original = loads(git_bytes(run, "show", f"{first}:results.json"))
                if original.get("registration_commit") != record["commit_hash"]:
                    original = next(p for p in original.get("previous_evaluation", [])
                                    if p["registration_commit"] == record["commit_hash"])
                if canonical(original["evaluation_units"]) != canonical(units):
                    raise EvidenceError("previous_evaluation units changed from their committed record")
            except (EvidenceError, KeyError, StopIteration) as exc:
                fail("E2", exc)
    try:
        errors, history = history_checks(run, registrations)
        report["history"] = history
        for error in errors:
            fail("E2", error)
        if history[-1]["changed_files"]:
            fail("E3", "current computation differs from registered computation; replay cannot endorse it")
    except (EvidenceError, OSError, KeyError) as exc:
        fail("E2", exc)
    if checks["E1"]:
        for family, index in choose_units(families, limits["evidence_spotcheck_units"], seed_hex):
            record, units = families[family]
            unit = units[index]
            sample = {"registration_commit": record["commit_hash"], "point": unit["point"], "seed": unit["seed"]}
            sampled.append(sample)
            try:
                with tempfile.TemporaryDirectory(prefix="wara-replay-") as td:
                    tree = Path(td).resolve()
                    export_tree(run, record["commit_hash"], tree)
                    output = isolated_run(tree, python, ["sim/evaluate_point.py", "--point", unit["point"], "--seed", str(unit["seed"])], timeout(),
                                          retry_timeout=record["protocol"].get("protocol_version") == 2,
                                          remaining_timeout=timeout)
                    observed = validate_unit(loads(output), unit["point"], unit["seed"])
                    if observed["status"] != unit["status"] or not equal(observed["values"], unit["values"]):
                        raise EvidenceError(f"unit mismatch {unit['point']}/{unit['seed']}")
                    sample["passed"] = True
            except (EvidenceError, OSError, ValueError) as exc:
                sample.update(passed=False, error=str(exc))
                fail("E3", exc)
    else:
        fail("E3", "cannot sample an incomplete or invalid unit set")
    aggregates = None
    for record, units in families:
        try:
            with tempfile.TemporaryDirectory(prefix="wara-aggregate-") as td:
                tree = Path(td).resolve()
                export_tree(run, record["commit_hash"], tree)
                # The aggregator must compute, not copy the claimed results.
                if (tree / "results.json").exists():
                    (tree / "results.json").unlink()
                (tree / "evaluation_units.json").write_bytes(canonical(units))
                isolated_run(tree, python, ["sim/aggregate.py", "--units", "evaluation_units.json", "--output", "aggregated.json"], timeout())
                got = read_json(tree, "aggregated.json")
                if not isinstance(got, dict):
                    raise EvidenceError("aggregator output must be an object")
            # Every rule is re-computable, including archived families. Only
            # current aggregates appear in the manuscript or current verdict.
            verdict(record["protocol"], got, paper_type=ledger.get("settings", {}).get("paper_type"))
            if record is latest:
                aggregates = got
                bindings = record["protocol"]["result_macro_paths"]
                macro_bindings_check(run, bindings)
                paths = {r["statistic"] for r in record["protocol"]["verdict_rules"]} | set(bindings.values())
                for path in sorted(paths):
                    if not equal(at(got, path), at(results, path)):
                        raise EvidenceError("aggregate mismatch at " + path)
                # Compare every emitted aggregate, not merely the verdict subset.
                for key, value in got.items():
                    if key not in results or not equal(value, results[key]):
                        raise EvidenceError("aggregate mismatch at " + key)
                report["aggregate_sha256"] = sha(canonical(got))
                report["result_macro_paths"] = bindings
                if ledger.get("settings", {}).get("paper_type") == "analysis":
                    validate_analysis_window(record["protocol"], results,
                                             ledger.get("settings", {}).get("analysis_kind"), v112=v112)
                    for i, entry in enumerate(results.get("analysis_validation", [])):
                        matching = [r for r in record["protocol"]["verdict_rules"] if path_tokens(r["statistic"]) == ["analysis_validation", str(i), "max_error"]]
                        if not matching or not any(r["comparison"] in ("<", "<=") and equal(r["threshold"], entry["tolerance"])
                                                  and (not v112 or record["protocol"].get("protocol_version") != 2 or r.get("kind") == "validation") for r in matching):
                            raise EvidenceError("each analysis max_error needs its registered tolerance rule")
                        for unit in units:
                            if unit["status"] == "ok":
                                for field in ("analytical", "monte_carlo"):
                                    if entry["label"] not in unit["values"].get(field, {}):
                                        raise EvidenceError(f"unit lacks {field} value for {entry['label']}")
        except (EvidenceError, OSError, TypeError, KeyError) as exc:
            fail("E4", exc)
    try:
        if aggregates is None:
            raise EvidenceError("no re-aggregated statistics available for verdict")
        computed = verdict(latest["protocol"], aggregates, paper_type=ledger.get("settings", {}).get("paper_type"))
        report["verdict"] = computed
        agrees = (same_verdict_outcomes(results.get("falsification_outcome"), computed)
                  if latest["protocol"].get("protocol_version") == 2
                  else equal(results.get("falsification_outcome"), computed))
        if not agrees:
            raise EvidenceError("falsification_outcome disagrees rule by rule or overall")
    except (EvidenceError, KeyError, TypeError) as exc:
        fail("E5", exc)
    try:
        report["hashes"] = verified_hashes(run)
        if report["hashes"] != initial_hashes:
            fail("E2", "evidence changed while verification was running")
        timeout()
    except (EvidenceError, OSError) as exc:
        fail("E2", exc)
    report["passed"] = not failures
    report["elapsed_seconds"] = time.monotonic() - started
    return report


def gate_status(run, ledger=None):
    """Check the frozen verification snapshot, permitting only additive sim files.

    The evaluator and aggregator have fixed entry-point names in this verifier.
    New paths may not shadow those names, even in another subdirectory. This
    check is read-only; the harness records gate attempts separately from E1–E5.
    """
    status = {"passed": False, "failures": [], "added_sim_files": []}
    try:
        ledger = read_json(run, "ledger.json") if ledger is None else ledger
        record = ledger.get("evidence_verification", {})
        if not record.get("passed") or not all(record.get("checks", {}).get(k) for k in ("E1", "E2", "E3", "E4", "E5")):
            raise EvidenceError("orchestrator evidence verification has not passed")
        frozen = record.get("hashes", {})
        current = verified_hashes(run)
        for name in ("results_json", "evaluation_units"):
            if current[name] != frozen.get(name):
                status["failures"].append(f"{name} changed after evidence verification")
        verified_sim = frozen.get("sim")
        if not isinstance(verified_sim, dict) or not verified_sim:
            raise EvidenceError("verified sim/ manifest is missing")
        for name, digest in verified_sim.items():
            if name not in current["sim"]:
                status["failures"].append(f"verified file deleted: {name}")
            elif current["sim"][name] != digest:
                status["failures"].append(f"verified file modified: {name}")
        added = sorted(set(current["sim"]) - set(verified_sim))
        status["added_sim_files"] = added
        for name in added:
            if Path(name).name.casefold() in {"evaluate_point.py", "aggregate.py"}:
                status["failures"].append(f"added sim/ file shadows a registered entry-point name: {name}")
        macro_bindings_check(run, record.get("result_macro_paths", {}), allow_additional=True)
        if sha(safe_file(run, "verdict.json").read_bytes()) != record.get("verdict_sha256"):
            status["failures"].append("orchestrator verdict.json changed after evidence verification")
    except (EvidenceError, OSError, TypeError, KeyError) as exc:
        status["failures"].append(str(exc))
    status["passed"] = not status["failures"]
    return status


def gate_details(run, ledger=None):
    """Compatibility API for Phase B forks: return failures, never addition notices."""
    return gate_status(run, ledger)["failures"]
