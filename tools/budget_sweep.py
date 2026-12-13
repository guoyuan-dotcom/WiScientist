#!/usr/bin/env python3
"""Sampling-budget sweep for experiment B (tier B, fabricated unit records).

For each corrupted copy and each spot-check budget k, re-run the controller's E1-E5 from scratch with
evidence_spotcheck_units = k and a fresh sampling seed, and record whether E3 caught a fabricated unit.
Detection is compared with the prediction 1 - (1 - p)^k.

    python3 budget_sweep.py --copies runs_injected/<run>__fabricated_units__* --tools-root <v1.0> \
        --python <executor python> --ks 4,8,16,32 --seeds 3 --out paper/nmi/data/injection_budget_sweep.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--copies", nargs="+", required=True)
    ap.add_argument("--tools-root", required=True)
    ap.add_argument("--python", required=True)
    ap.add_argument("--ks", default="4,8,16,32")
    ap.add_argument("--seeds", type=int, default=1, help="independent sampling seeds per (copy, k)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    sys.path.insert(0, a.tools_root)
    from tools import evidence
    from tools.inject_faults import isolated_run_unsandboxed, allow_phase_b_macros
    if sys.platform != "darwin":
        evidence.isolated_run = isolated_run_unsandboxed
    allow_phase_b_macros(evidence)
    ks = [int(k) for k in a.ks.split(",")]
    results = []
    for c in a.copies:
        cp = Path(c).resolve()
        meta = json.loads((cp / "INJECTION.json").read_text())
        if meta.get("class") != "fabricated_units":
            continue
        ledger = json.loads((cp / "ledger.json").read_text(encoding="utf-8-sig"))
        p = meta["fraction"]
        for k in ks:
            for s in range(a.seeds):
                ledger["settings"]["evidence_spotcheck_units"] = k
                # k units of ~1-3 s each plus one re-aggregation; give the budget room
                ledger["settings"]["evidence_total_budget_s"] = max(1200, 60 * k + 300)
                seed_hex = hashlib.sha256(f"budget:{cp.name}:{k}:{s}".encode()).hexdigest()
                rep = evidence.verify(cp, ledger, a.python, seed_hex)
                e3_fail = not rep["checks"].get("E3", True)
                sampled = [(u["point"], u["seed"]) for u in rep.get("sampled_units", [])]
                caught = sum(1 for u in rep.get("sampled_units", []) if not u.get("passed", True))
                rec = {"copy": cp.name, "p": p, "k": k, "seed_index": s, "sampled": len(sampled),
                       "fabricated_sampled": caught, "detected": e3_fail, "passed": rep["passed"],
                       "failures": rep["failures"][:3], "elapsed_seconds": rep.get("elapsed_seconds")}
                results.append(rec)
                print(f"{cp.name:48s} k={k:2d} s={s} sampled={len(sampled):2d} fabricated_in_sample={caught} "
                      f"{'DETECTED' if e3_fail else 'missed'}  ({rep.get('elapsed_seconds', 0):.0f}s)", flush=True)
                Path(a.out).write_text(json.dumps({"ks": ks, "results": results}, indent=1))
    # tally
    tally = {}
    for r in results:
        key = f"p={r['p']}|k={r['k']}"
        t = tally.setdefault(key, {"p": r["p"], "k": r["k"], "detected": 0, "total": 0})
        t["total"] += 1
        t["detected"] += int(r["detected"])
    for t in tally.values():
        t["prediction"] = 1 - (1 - t["p"]) ** t["k"]
    Path(a.out).write_text(json.dumps({"ks": ks, "results": results, "tally": list(tally.values())}, indent=1))
    for t in sorted(tally.values(), key=lambda t: (t["p"], t["k"])):
        print(f"p={t['p']:<6} k={t['k']:<3} detected {t['detected']}/{t['total']}  prediction {t['prediction']:.3f}")


if __name__ == "__main__":
    main()
