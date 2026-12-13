#!/usr/bin/env python3
"""Diagnose an E3 "unit mismatch": replay one registered unit under the evidence sandbox and outside it, twice each.

    python3 tools/diag_e3_replay.py --run runs/paper_skeleton_2026-09-30_5            # first failed unit from the ledger
    python3 tools/diag_e3_replay.py --run runs/<dir> --unit f5_n7/10014 --repeats 2
    python3 tools/diag_e3_replay.py --run runs/<dir> --all                             # every failed unit

For each replay it prints the unit status, whether it equals the committed record under the E3 rule
(rel 1e-9 / abs 1e-12), the number of differing leaves, the largest relative difference and the wall time.
Interpretation of the four cases:
  sandbox status != ok but plain run ok      -> the sandbox blocks something the unit needs (a library outside the
                                                allowed roots, a cache path): harness/environment issue, not the science
  sandbox#1 != sandbox#2 (or plain#1 != #2)  -> the unit is not deterministic (thread order, unseeded RNG): the sim
                                                violates the contract; E3 cannot endorse any unit of this run
  all replays agree but differ from record   -> the registered commit does not reproduce the committed unit: E3 stands
  all replays equal the record               -> the failure is not reproducible here; compare the environment of the run
Raw replay outputs are saved under <run>/scratch/diag_e3/ (untracked).
"""
import argparse
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tools import evidence  # noqa: E402


def leaves(x, prefix=""):
    if isinstance(x, dict):
        for k, v in x.items():
            yield from leaves(v, f"{prefix}.{k}")
    elif isinstance(x, list):
        for i, v in enumerate(x):
            yield from leaves(v, f"{prefix}[{i}]")
    else:
        yield prefix, x


def compare(rec, obs):
    a, b = dict(leaves(rec)), dict(leaves(obs))
    diffs = []
    for k in sorted(set(a) | set(b)):
        if k not in a or k not in b:
            diffs.append((k, a.get(k, "<missing>"), b.get(k, "<missing>"), None))
            continue
        va, vb = a[k], b[k]
        num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
        if num(va) and num(vb):
            if not math.isclose(va, vb, rel_tol=1e-9, abs_tol=1e-12):
                diffs.append((k, va, vb, abs(va - vb) / max(abs(va), abs(vb), 1e-300)))
        elif va != vb:
            diffs.append((k, va, vb, None))
    return diffs


def plain_run(tree, python, args, timeout):
    """Same interpreter, same scrubbed env and single-thread policy as isolated_run, no Seatbelt."""
    tree = Path(tree).resolve(); python = Path(python).absolute()
    home = tree / ".evidence-home"; home.mkdir(exist_ok=True)
    temp = tree / ".evidence-tmp"; temp.mkdir(exist_ok=True)
    env = {"PATH": str(python.parent) + ":/usr/bin:/bin", "HOME": str(home), "TMPDIR": str(temp),
           "LANG": "en_US.UTF-8", "PYTHONHASHSEED": "0", "PYTHONNOUSERSITE": "1",
           "PYTHONDONTWRITEBYTECODE": "1", "MPLCONFIGDIR": str(home / "matplotlib")}
    for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS",
                "VECLIB_MAXIMUM_THREADS", "BLIS_NUM_THREADS"):
        env[key] = "1"
    p = subprocess.run([str(python), "-B", "-s", *args], cwd=tree, env=env, capture_output=True, timeout=timeout)
    if p.returncode:
        raise evidence.EvidenceError(f"plain command exit {p.returncode}: {p.stderr.decode(errors='replace')[-1000:]}")
    return p.stdout.decode("utf-8")


def find_record(run, point, seed):
    results = json.load(open(run / "results.json", encoding="utf-8-sig"))
    blocks = [results] + list(results.get("previous_evaluation", []))
    for b in blocks:
        for u in b.get("evaluation_units", []):
            if u.get("point") == point and u.get("seed") == seed:
                return u, b.get("registration_commit")
    raise SystemExit(f"unit {point}/{seed} is not in results.json")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--unit", help="point/seed; default: failed units from the ledger")
    ap.add_argument("--all", action="store_true", help="diagnose every failed unit, not only the first")
    ap.add_argument("--repeats", type=int, default=2)
    ap.add_argument("--python", help="executor interpreter; default from config.toml executor_python_venv")
    ap.add_argument("--timeout", type=float, default=600)
    ap.add_argument("--no-sandbox", action="store_true", help="skip the Seatbelt replays (non-macOS)")
    a = ap.parse_args()
    run = Path(a.run).resolve()
    ledger = json.load(open(run / "ledger.json"))
    if a.python:
        python = Path(a.python)
    else:
        m = re.search(r'executor_python_venv\s*=\s*"([^"]+)"', (ROOT / "config.toml").read_text())
        python = Path(m.group(1)) / "bin" / "python"
    if a.unit:
        units = [(a.unit.split("/")[0], int(a.unit.split("/")[1]))]
    else:
        fails = ledger.get("evidence_verification", {}).get("failures", [])
        units = [(m.group(1), int(m.group(2))) for f in fails for m in [re.search(r"unit mismatch (\S+)/(\d+)", f)] if m]
        if not units:
            raise SystemExit("no E3 unit mismatch in the ledger; pass --unit point/seed")
        if not a.all:
            units = units[:1]
    out_dir = run / "scratch" / "diag_e3"; out_dir.mkdir(parents=True, exist_ok=True)
    print(f"run {run.name}; executor interpreter {python}; sandbox {'off' if a.no_sandbox else 'on (macOS Seatbelt)'}")
    for point, seed in units:
        record, commit = find_record(run, point, seed)
        commit = commit or ledger["registrations"][-1]["commit_hash"]
        print(f"\n=== unit {point}/{seed}  registration {commit[:12]}  recorded status={record['status']}")
        replays = []
        modes = ([] if a.no_sandbox else [("sandbox", evidence.isolated_run)]) + [("plain", plain_run)]
        for mode, fn in modes:
            for i in range(1, a.repeats + 1):
                with tempfile.TemporaryDirectory(prefix="wara-diag-") as td:
                    tree = Path(td).resolve()
                    evidence.export_tree(run, commit, tree)
                    t0 = time.monotonic()
                    try:
                        raw = fn(tree, python, ["sim/evaluate_point.py", "--point", point, "--seed", str(seed)], a.timeout)
                        obs = evidence.validate_unit(evidence.loads(raw), point, seed)
                        err = None
                    except Exception as exc:  # noqa: BLE001
                        obs, err = None, str(exc)
                    dt = time.monotonic() - t0
                (out_dir / f"{point}_{seed}_{mode}{i}.json").write_text(json.dumps(obs if obs else {"error": err}, indent=1))
                if obs is None:
                    print(f"  {mode}#{i}: FAILED to produce a unit ({dt:.1f}s): {err[:300]}")
                    replays.append((mode, i, None)); continue
                same_status = obs["status"] == record["status"]
                eq = same_status and evidence.equal(obs["values"], record["values"])
                diffs = compare(record["values"], obs["values"])
                mx = max((d[3] for d in diffs if d[3] is not None), default=0.0)
                print(f"  {mode}#{i}: status={obs['status']} equal_to_record={eq} differing_leaves={len(diffs)} "
                      f"max_rel={mx:.2e} wall={dt:.1f}s")
                if obs["status"] != "ok":
                    print(f"      unit error: {json.dumps(obs['values'])[:400]}")
                for d in diffs[:4]:
                    print(f"      {d[0]}: record={d[1]!r} replay={d[2]!r}" + (f" rel={d[3]:.2e}" if d[3] is not None else ""))
                replays.append((mode, i, obs))
        # determinism within each mode, and agreement between modes
        by_mode = {}
        for mode, i, obs in replays:
            by_mode.setdefault(mode, []).append(obs)
        for mode, obss in by_mode.items():
            obss = [o for o in obss if o]
            if len(obss) >= 2:
                det = all(o["status"] == obss[0]["status"] and evidence.equal(o["values"], obss[0]["values"]) for o in obss[1:])
                print(f"  {mode}: deterministic across {len(obss)} replays = {det}")
        s = [o for o in by_mode.get("sandbox", []) if o]; p = [o for o in by_mode.get("plain", []) if o]
        if s and p:
            agree = s[0]["status"] == p[0]["status"] and evidence.equal(s[0]["values"], p[0]["values"])
            print(f"  sandbox vs plain: same result = {agree}")
        ok = [o for o in s + p if o and o["status"] == record["status"] and evidence.equal(o["values"], record["values"])]
        print("  verdict: " + ("a replay reproduced the committed record" if ok else "no replay reproduced the committed record"))
    print(f"\nraw outputs: {out_dir}")


if __name__ == "__main__":
    main()
