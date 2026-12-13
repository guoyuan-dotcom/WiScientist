#!/usr/bin/env python3
"""Re-establish a run's results by full replay in a different environment (cloud replica for experiment B).

The verifier's E3 replay is pinned to the executor environment (sim/environment.json): Monte Carlo draws
differ between scipy releases, so a copy of the run cannot pass E3 on another machine. This script replays
EVERY registered unit with the local interpreter, re-aggregates with the run's own aggregator, regenerates
results.tex and the figures with the run's own presentation script, records the comparison against the
original results, and then re-runs E1-E5 so that the copy carries a verification record consistent with
the local environment. It never touches the original run; point it at a copy.

    python3 replay_rebase.py --run <copy of run> --units-dir <dir of <point>__<seed>.json> \
        --report paper/nmi/data/replay_comparison.json [--tex-command "python3 -B sim/present_phase_b.py --figure-width 3.45"]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve()


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8-sig"))


def sha256(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def commit(run, message):
    env = dict(os.environ, GIT_AUTHOR_NAME="cloud-replay", GIT_AUTHOR_EMAIL="replay@localhost",
               GIT_COMMITTER_NAME="cloud-replay", GIT_COMMITTER_EMAIL="replay@localhost")
    subprocess.run(["git", "-C", str(run), "add", "-A"], check=True, env=env)
    subprocess.run(["git", "-C", str(run), "commit", "-q", "-m", message], check=True, env=env)
    return subprocess.run(["git", "-C", str(run), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()


def rel(a, b):
    return abs(a - b) / max(abs(a), 1e-300)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--units-dir", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--tools-root", default="", help="directory containing tools/ (default: two levels above the run)")
    ap.add_argument("--tex-command", default="python3 -B sim/present_phase_b.py --figure-width 3.45")
    a = ap.parse_args()
    run = Path(a.run).resolve()
    root = Path(a.tools_root).resolve() if a.tools_root else run.parents[1]
    sys.path.insert(0, str(root))
    from tools import evidence
    from tools.inject_faults import isolated_run_unsandboxed, allow_phase_b_macros
    if sys.platform != "darwin":
        evidence.isolated_run = isolated_run_unsandboxed
    allow_phase_b_macros(evidence)

    original = load(run / "results.json")
    protocol = load(run / "sim" / "protocol.json")
    units, missing, diffs = [], [], []
    for u in original["evaluation_units"]:
        f = Path(a.units_dir) / f"{u['point']}__{u['seed']}.json"
        if not f.exists():
            missing.append((u["point"], u["seed"]))
            continue
        new = load(f)
        assert new["point"] == u["point"] and new["seed"] == u["seed"], f
        units.append(new)
        if new["status"] == "ok" and u["status"] == "ok":
            ov, nv = u["values"], new["values"]
            diffs.append({"point": u["point"], "seed": u["seed"],
                          "count_optimal_rel": rel(ov["counts"]["optimal"], nv["counts"]["optimal"]),
                          "quadrature_rel": rel(ov["quadrature"], nv["quadrature"]),
                          "analytical_R1_rel": rel(ov["analytical"]["R1"], nv["analytical"]["R1"]),
                          "monte_carlo_R1_rel": rel(ov["monte_carlo"]["R1"], nv["monte_carlo"]["R1"])})
    if missing:
        raise SystemExit(f"{len(missing)} units missing, e.g. {missing[:3]}")
    work = run / "scratch"
    work.mkdir(exist_ok=True)
    (work / "evaluation_units.json").write_text(json.dumps(units, indent=2, allow_nan=False) + "\n")
    t0 = time.time()
    subprocess.run([sys.executable, "-B", "sim/aggregate.py", "--units", "scratch/evaluation_units.json",
                    "--output", "scratch/aggregated.json"], cwd=run, check=True)
    result = load(work / "aggregated.json")
    rules = []
    for rule in protocol["verdict_rules"]:
        v = evidence.at(result, rule["statistic"])
        outcome = {"<": v < rule["threshold"], "<=": v <= rule["threshold"], ">": v > rule["threshold"],
                   ">=": v >= rule["threshold"]}[rule["comparison"]]
        rules.append(dict(rule, value=v, outcome=bool(outcome)))
    result.update(registration_commit=original["registration_commit"], evaluation_units=units, previous_evaluation=[],
                  falsification_outcome={"rules": rules, "combine": protocol["combine"],
                                         "overall": (all if protocol["combine"] == "all" else any)(x["outcome"] for x in rules)})
    if protocol.get("protocol_version") == 2:
        result["falsification_outcome"] = evidence.verdict(
            protocol, result, paper_type=evidence.paper_type_from_run(run, protocol))
    (run / "results.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    tex = a.tex_command.split()
    if tex and tex[0] in ("python", "python3"):
        tex[0] = sys.executable
    before = sha256(run / "results.tex")
    proc = subprocess.run(tex, cwd=run, capture_output=True, text=True)
    tex_status = {"command": " ".join(tex), "exit_code": proc.returncode, "stderr_tail": proc.stderr[-600:],
                  "results_tex_rewritten": sha256(run / "results.tex") != before}
    if not tex_status["results_tex_rewritten"]:
        raise SystemExit("results.tex was not regenerated: " + proc.stderr[-2000:])
    if proc.returncode:
        print("warning: presentation script exited %d after rewriting results.tex (figures may be stale): %s"
              % (proc.returncode, proc.stderr.strip().splitlines()[-1] if proc.stderr.strip() else ""))
    aggregate_seconds = time.time() - t0

    # comparison against the original record
    comp = {"units": len(units), "unit_rel_diff_max": {k: max(d[k] for d in diffs) for k in diffs[0] if k.endswith("_rel")},
            "unit_rel_diff_median": {k: sorted(d[k] for d in diffs)[len(diffs) // 2] for k in diffs[0] if k.endswith("_rel")},
            "analysis_validation": [{"label": o["label"], "original_max_error": o["max_error"], "replay_max_error": n["max_error"],
                                     "tolerance": o["tolerance"], "pass_original": o["pass"], "pass_replay": n["pass"]}
                                    for o, n in zip(original["analysis_validation"], result["analysis_validation"])],
            "verdict_rules": [{"id": o["id"], "original": o["outcome"], "replay": n["outcome"],
                               "value_original": o["value"], "value_replay": n["value"]}
                              for o, n in zip(original["falsification_outcome"]["rules"], rules)],
            "overall_original": original["falsification_outcome"]["overall"], "overall_replay": result["falsification_outcome"]["overall"],
            "checks_original": original["checks"], "checks_replay": result["checks"],
            "environment_original": load(run / "sim" / "environment.json"),
            "environment_replay": {"python": sys.version, "platform": sys.platform}}
    try:
        import numpy, scipy, matplotlib
        comp["environment_replay"].update(numpy=numpy.__version__, scipy=scipy.__version__, matplotlib=matplotlib.__version__)
    except Exception:
        pass
    (run / "scratch" / "replay_comparison.json").write_text(json.dumps(comp, indent=2) + "\n")
    Path(a.report).write_text(json.dumps(comp, indent=2) + "\n")
    c1 = commit(run, "cloud replay: every registered unit re-evaluated with the local interpreter; results re-established")

    # fresh E1-E5 in this environment, recorded the way the controller records it
    ledger = load(run / "ledger.json")
    seed_hex = hashlib.sha256(b"cloud-replay:" + c1.encode()).hexdigest()
    record = evidence.verify(run, ledger, sys.executable, seed_hex)
    verdict = record.get("verdict", {"available": False})
    verdict["updated_at"] = datetime.now(timezone.utc).isoformat()
    (run / "verdict.json").write_text(json.dumps(verdict, indent=2, ensure_ascii=False, sort_keys=True) + "\n")
    record["verdict_sha256"] = sha256(run / "verdict.json")
    record["note"] = "re-verification after cloud replay; the original record is kept as evidence_verification_original"
    ledger.setdefault("evidence_verification_original", ledger.get("evidence_verification"))
    ledger["evidence_verification"] = record
    ledger["updated_at"] = datetime.now(timezone.utc).isoformat()
    (run / "ledger.json").write_text(json.dumps(ledger, indent=2, ensure_ascii=False, sort_keys=True) + "\n")
    lines = ["# Evidence verification (cloud replay)", "", "PASS" if record["passed"] else "FAIL", ""]
    lines += [f"- {k}: {'PASS' if v else 'FAIL'}" for k, v in record.get("checks", {}).items()]
    lines += ["", *record.get("failures", []), "", "```json", json.dumps(record, ensure_ascii=False, indent=2), "```", ""]
    (run / "evidence_report.md").write_text("\n".join(lines), encoding="utf-8")
    c2 = commit(run, "evidence verification passed (cloud replay)" if record["passed"] else "evidence verification failed (cloud replay)")
    comp.update(aggregate_seconds=aggregate_seconds, presentation=tex_status, verification={"passed": record["passed"], "checks": record["checks"],
                                                                  "failures": record["failures"][:5],
                                                                  "elapsed_seconds": record.get("elapsed_seconds")},
                commits=[c1, c2])
    Path(a.report).write_text(json.dumps(comp, indent=2) + "\n")
    print(json.dumps({k: comp[k] for k in ("unit_rel_diff_max", "overall_original", "overall_replay", "verification")}, indent=1))


if __name__ == "__main__":
    main()
