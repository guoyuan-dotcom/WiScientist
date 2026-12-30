#!/usr/bin/env python3
"""discover.py — from a keyword to ten scored skeletons.

  python discover.py smoke                              # one tiny Codex call; must print SMOKE PASS
  python discover.py run --topic T1 --keyword "low-altitude UAV sensing and communication" \
      --n-cards 10 --sionna-min 3                       # Codex (gpt-6-astra) by default; --executor claude --model opus

Stages (each resumable with --from):
  context   read magazines/standards/regulators/white papers/testbeds -> sources
  technical read peer-reviewed works in full -> papers, notes
  scenes    judge scenes, write candidate cards -> scenes, cards
  skeletons write one skeleton per card (parallel) -> skeletons/ + PDFs
  score     one score per skeleton -> scores
  report    portfolio.md

Nothing here reads .env. Costs come from the CLI's own receipts.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from config_loader import discovery_root  # noqa: E402
from discovery import executors, stages, latex, report  # noqa: E402
from discovery.library import Library  # noqa: E402

STAGES = ["context", "technical", "scenes", "skeletons", "score", "report"]


def build_parser() -> argparse.ArgumentParser:
    data_root = discovery_root()
    library = str(data_root / "library_v3")
    runs = str(data_root / "runs")
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    ref = sub.add_parser("reference_set", help="propose 8--10 metadata-verified references; no PDF downloads")
    ref.add_argument("--topic", required=True)
    ref.add_argument("--genre", required=True, choices=("design", "analysis"))
    ref.add_argument("--pages", required=True, type=int, choices=(6, 13))
    ref.add_argument("--library", default=library)
    ref.add_argument("--candidates", type=Path)
    ref.add_argument("--keyword")
    r = sub.add_parser("run")
    r.add_argument("--topic", required=True, help="topic id, e.g. T1")
    r.add_argument("--keyword", required=True)
    r.add_argument("--paper-type", choices=("design", "analysis"), default="design")
    r.add_argument("--library", default=library)
    r.add_argument("--runs", default=runs)
    r.add_argument("--executor", default="codex", choices=["codex", "claude", "stub"])
    r.add_argument("--model", default="", help="default: gpt-6-astra for codex, opus for claude")
    r.add_argument("--reasoning-effort", default="high", help="codex only")
    r.add_argument("--codex-bin", default="", help="Codex binary inside sbx on Linux, local CLI on other platforms")
    r.add_argument("--timeout", type=int, default=3600, help="seconds per executor call (reading stages get at least 5400)")
    r.add_argument("--n-sources", type=int, default=8)
    r.add_argument("--n-papers", type=int, default=12)
    r.add_argument("--n-cards", type=int, default=10)
    r.add_argument("--max-per-scene", type=int, default=3)
    r.add_argument("--sionna-min", type=int, help="default: 3 for design, 0 for analysis")
    r.add_argument("--parallel", type=int, default=3)
    r.add_argument("--budget-per-call", type=float, default=4.0, help="claude only (--max-budget-usd)")
    r.add_argument("--from", dest="start", default="context", choices=STAGES)
    r.add_argument("--to", dest="stop", default="report", choices=STAGES)
    r.add_argument("--run-id", default="")
    r.add_argument("--rescore", action="store_true", help="score every skeleton of the topic again")
    r.add_argument("--pdf-style", default="article", choices=["article", "ieee"],
                   help="article = the P2 exemplar look (default); ieee = IEEEtran conference")
    s = sub.add_parser("summary")
    s.add_argument("--library", default=library)
    p = sub.add_parser("pdf")
    p.add_argument("skeleton_md")
    p.add_argument("--library", default=library)
    p.add_argument("--style", default="article", choices=["article", "ieee"],
                   help="article = the P2 exemplar look (default); ieee = IEEEtran conference")
    c = sub.add_parser("check", help="every pointer in every skeleton resolves to a library record")
    c.add_argument("--library", default=library)
    t = sub.add_parser("retitle", help="rewrite a topic's skeleton titles in ComSoc style (one executor call), rebuild PDFs")
    t.add_argument("--topic", required=True)
    t.add_argument("--library", default=library)
    t.add_argument("--runs", default=runs)
    t.add_argument("--run-id", default="")
    t.add_argument("--executor", default="codex", choices=["codex", "claude", "stub"])
    t.add_argument("--model", default="")
    t.add_argument("--reasoning-effort", default="high")
    t.add_argument("--codex-bin", default="")
    t.add_argument("--budget-per-call", type=float, default=2.0)
    t.add_argument("--pdf-style", default="article", choices=["article", "ieee"])
    rt = sub.add_parser("retarget", help="write and score a new analysis skeleton from existing library evidence")
    rt.add_argument("--skeleton", required=True, help="source id, e.g. sk:T2-04; destination adds a")
    rt.add_argument("--paper-type", choices=("analysis",), required=True)
    rt.add_argument("--analysis-kind", choices=("A1", "A2", "A3"), required=True)
    rt.add_argument("--library", default=library)
    rt.add_argument("--runs", default=runs)
    rt.add_argument("--run-id", default="")
    rt.add_argument("--executor", choices=("codex", "claude", "stub"), default="codex")
    rt.add_argument("--model", default="")
    rt.add_argument("--reasoning-effort", default="high")
    rt.add_argument("--codex-bin", default="")
    rt.add_argument("--timeout", type=int, default=3600)
    rt.add_argument("--budget-per-call", type=float, default=4.0)
    rt.add_argument("--pdf-style", choices=("article", "ieee"), default="article")
    m = sub.add_parser("smoke", help="one tiny executor call; prints the parsed receipt (run this before spending money)")
    m.add_argument("--executor", default="codex", choices=["codex", "claude", "stub"])
    m.add_argument("--model", default="")
    m.add_argument("--reasoning-effort", default="low")
    m.add_argument("--codex-bin", default="")
    m.add_argument("--runs", default=runs)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.cmd == "reference_set":
        from discovery.reference_sets import propose
        print(propose(Path(args.library), args.topic, args.genre, args.pages,
                      candidates=args.candidates, keyword=args.keyword))
        return 0

    if args.cmd == "retarget":
        lib = Library(Path(args.library))
        run_id = args.run_id or f"retarget_{args.skeleton.replace(':', '_')}_{time.strftime('%Y%m%dT%H%M%S')}"
        spec = executors.ExecutorSpec(name=args.executor, model=args.model, reasoning_effort=args.reasoning_effort,
                                      codex_bin=args.codex_bin, timeout_s=args.timeout, max_budget_usd=args.budget_per_call)
        result = stages.retarget_skeleton(lib, Path(args.runs) / run_id, args.skeleton,
                                          args.analysis_kind, spec, pdf_style=args.pdf_style)
        print(json.dumps(result, ensure_ascii=False, indent=1))
        return 0

    if args.cmd == "smoke":
        spec = executors.ExecutorSpec(name=args.executor, model=args.model, reasoning_effort=args.reasoning_effort,
                                      codex_bin=args.codex_bin, network=False, search=False, sandbox="workspace-write",
                                      timeout_s=600, max_turns=3, max_budget_usd=0.5,
                                      stub_outputs={"*": '{"ok": true, "file_written": true}'})
        wd = Path(args.runs) / "smoke"
        wd.mkdir(parents=True, exist_ok=True)
        print("argv:", executors.shell_preview(spec, wd))
        rc = executors.run("Write the single line `smoke ok` to the file smoke.txt in the current directory, "
                           "then reply with exactly this JSON and nothing else: "
                           '{"ok": true, "file_written": true}', wd, spec, stage="smoke")
        wrote = (wd / "smoke.txt").exists() or spec.name == "stub"
        parsed = stages._extract_json(rc.result_text)
        print(json.dumps({"returncode": rc.returncode, "elapsed_s": rc.elapsed_s, "usage": rc.usage, "cost_usd": rc.cost_usd,
                          "file_written": wrote, "parsed_reply": parsed, "stdout": rc.stdout_path, "stderr": rc.stderr_path},
                         indent=1))
        ok = rc.returncode == 0 and wrote and parsed.get("ok") is True
        print("SMOKE", "PASS" if ok else "FAIL")
        return 0 if ok else 1

    if args.cmd == "retitle":
        lib = Library(Path(args.library))
        run_dir = Path(args.runs) / (args.run_id or args.topic)
        spec = executors.ExecutorSpec(name=args.executor, model=args.model, reasoning_effort=args.reasoning_effort,
                                      codex_bin=args.codex_bin, max_budget_usd=args.budget_per_call)
        changes = stages.retitle_topic(lib, run_dir, args.topic, spec)
        for c in changes:
            md = Path(next(s for s in lib.load("skeletons") if s["id"] == c["id"])["path_md"])
            pdf = latex.build_pdf(md, library_root=lib.root, style=args.pdf_style) if md.exists() else None
            stages.attach_pdf(lib, c["id"], pdf)
            print(json.dumps({**c, "pdf": str(pdf) if pdf else None}, ensure_ascii=False), flush=True)
        print(f"retitled {len(changes)} skeleton(s)")
        return 0

    if args.cmd == "check":
        from discovery.library import pointer_check
        res = pointer_check(Library(Path(args.library)))
        bad = {k: v["unresolved"] for k, v in res.items() if v["unresolved"]}
        print(json.dumps({"skeletons": len(res), "with_unresolved_pointers": bad}, indent=1))
        return 1 if bad else 0

    if args.cmd == "summary":
        print(json.dumps(Library(Path(args.library)).summary(), indent=2))
        return 0
    if args.cmd == "pdf":
        out = latex.build_pdf(Path(args.skeleton_md), library_root=Path(args.library), style=args.style)
        print(out or "no pdf (pandoc/pdflatex missing or build failed)")
        return 0

    lib = Library(Path(args.library))
    run_id = args.run_id or f"{args.topic}_{time.strftime('%Y%m%dT%H%M%S')}"
    run_dir = Path(args.runs) / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    spec = executors.ExecutorSpec(name=args.executor, model=args.model, max_budget_usd=args.budget_per_call,
                                  reasoning_effort=args.reasoning_effort, codex_bin=args.codex_bin, timeout_s=args.timeout)
    log = {"run_id": run_id, "topic": args.topic, "keyword": args.keyword, "executor": spec.name,
           "model": spec.model, "paper_type": args.paper_type, "stages": []}
    i0, i1 = STAGES.index(args.start), STAGES.index(args.stop)
    active = STAGES[i0:i1 + 1]

    def record(entry):
        log["stages"].append(entry)
        (run_dir / "run.json").write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps(entry, ensure_ascii=False), flush=True)

    if "context" in active:
        record(stages.context_pass(lib, run_dir, args.keyword, args.topic, spec, args.n_sources))
    if "technical" in active:
        record(stages.technical_pass(lib, run_dir, args.keyword, args.topic, spec, args.n_papers))
    if "scenes" in active:
        record(stages.scene_select(lib, run_dir, args.keyword, args.topic, spec, args.n_cards,
                                   args.max_per_scene, args.sionna_min, paper_type=args.paper_type))
    if "skeletons" in active:
        cards = [c for c in lib.load("cards") if c.get("topic") == args.topic
                 and c.get("paper_type", "design") == args.paper_type]
        latest = {}
        for s in lib.load("skeletons"):
            latest[s["id"]] = s
        done = {s["card"] for s in latest.values() if s.get("ok") and s.get("paper_type", "design") == args.paper_type}
        todo = [c for c in cards if c["id"] not in done]
        with cf.ThreadPoolExecutor(max_workers=args.parallel) as pool:
            futs = {pool.submit(stages.write_skeleton, lib, run_dir, args.topic, c, spec): c for c in todo}
            for f in cf.as_completed(futs):
                rec = f.result()
                if rec.get("ok"):
                    try:
                        pdf = latex.build_pdf(Path(rec["path_md"]), library_root=lib.root, style=args.pdf_style)
                    except Exception as exc:  # a PDF failure must not stop the other writers
                        print(f"pdf build failed for {rec['id']}: {exc}", file=sys.stderr, flush=True)
                        pdf = None
                    rec["pdf"] = str(pdf) if pdf else None
                    stages.attach_pdf(lib, rec["id"], pdf)
                record({"stage": "skeleton", **{k: rec.get(k) for k in ("id", "title", "word_count", "cost_usd", "pdf", "ok")}})
    if "score" in active:
        # recover scores whose JSON was malformed in an earlier run (no CLI call)
        for rec in stages.reparse_scores(lib, run_dir):
            record({"stage": "score", "skeleton": rec["skeleton"], "score": rec["score"], "cost_usd": 0.0, "reparsed": True})
        latest = {}
        for s in lib.load("skeletons"):
            latest[s["id"]] = s
        sks = [s for s in latest.values() if s.get("topic") == args.topic and s.get("ok")
               and s.get("paper_type", "design") == args.paper_type]
        scored = {s["skeleton"] for s in lib.load("scores") if s.get("score") is not None}
        todo = sks if args.rescore else [s for s in sks if s["id"] not in scored]
        with cf.ThreadPoolExecutor(max_workers=args.parallel) as pool:
            futs = [pool.submit(stages.score_skeleton, lib, run_dir, s["id"], spec) for s in todo]
            for f in cf.as_completed(futs):
                rec = f.result()
                record({"stage": "score", "skeleton": rec["skeleton"], "score": rec["score"], "cost_usd": rec["cost_usd"]})
        for rec in stages.reparse_scores(lib, run_dir):
            record({"stage": "score", "skeleton": rec["skeleton"], "score": rec["score"], "cost_usd": 0.0, "reparsed": True})
    if "report" in active:
        topics = {args.topic: args.keyword}
        # include earlier topics present in the library
        for s in lib.load("runs"):
            if s.get("topic") and s.get("topic") != "ALL":
                topics.setdefault(s.get("topic"), s.get("keyword"))
        out = report.portfolio(lib, topics, Path(args.library) / "portfolio.md")
        merged = report.bundle(lib, args.topic, args.keyword, Path(args.library) / "bundles")
        record({"stage": "report", "path": str(out), "bundle": str(merged) if merged else None})
    lib.append("runs", {"id": f"run:{run_id}", "topic": args.topic, "keyword": args.keyword,
                        "executor": spec.name, "model": spec.model, "paper_type": args.paper_type,
                        "cost_usd": round(sum((e.get("cost_usd") or 0) for e in log["stages"]), 2),
                        "stages": [e.get("stage") for e in log["stages"]]})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
