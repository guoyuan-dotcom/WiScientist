#!/usr/bin/env python3
"""Score all manuscripts listed in the id map with llm_paper_review_agent_icc_v4.py.

Each manuscript is scored once (or `--repeats` times) by the scoring model on the eight manuscript
dimensions (80 points); the two audit dimensions (20 points) are read from the audit table.
Finished runs are kept, so the command can be stopped and started again.
"""
from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import statistics
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent


def load_agent() -> Any:
    spec = importlib.util.spec_from_file_location("scoring_agent_v4", HERE / "llm_paper_review_agent_icc_v4.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def find_pdfs(pdf_dir: Path) -> dict[str, Path]:
    found: dict[str, Path] = {}
    for path in sorted(pdf_dir.rglob("*.pdf")):
        if path.name in found:
            raise SystemExit(f"Two PDFs with the same name under {pdf_dir}: {path.name}")
        found[path.name] = path
    return found


def run_is_complete(path: Path) -> bool:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return False
    return isinstance(payload.get("total_score"), int)


def aggregate(agent: Any, id_rows: list[dict[str, str]], runs_dir: Path, out_dir: Path) -> None:
    rubric = agent.RESEARCH_VALIDITY_RUBRIC
    audit = agent.AUDIT_DIMENSIONS
    fields = ["paper_id", "system", "study", "pdf", "runs"]
    fields += [item["key"] for item in rubric] + ["manuscript_score", "manuscript_score_sd"]
    fields += [item["key"] for item in audit] + ["total_score"]
    table: list[dict[str, Any]] = []
    for row in id_rows:
        payloads = []
        for path in sorted(runs_dir.glob(f"{row['paper_id']}_r*.json")):
            if run_is_complete(path):
                payloads.append(json.loads(path.read_text(encoding="utf-8")))
        if not payloads:
            continue
        line: dict[str, Any] = {"paper_id": row["paper_id"], "system": row["system"], "study": row["study"], "pdf": row["pdf"], "runs": len(payloads)}
        for item in rubric:
            values = [p["reviews"]["research_validity"]["dimension_scores"][item["key"]]["score"] for p in payloads]
            line[item["key"]] = round(statistics.mean(values), 2)
        manuscript = [p["manuscript_score"] for p in payloads]
        line["manuscript_score"] = round(statistics.mean(manuscript), 2)
        line["manuscript_score_sd"] = round(statistics.stdev(manuscript), 2) if len(manuscript) > 1 else ""
        for item in audit:
            line[item["key"]] = payloads[0]["audit_dimensions"][item["key"]]["score"]
        line["total_score"] = round(line["manuscript_score"] + sum(line[item["key"]] for item in audit), 2)
        table.append(line)
    if not table:
        print("[aggregate] no finished runs yet")
        return
    with (out_dir / "scores_by_paper.csv").open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(table)
    summary_fields = ["system", "papers"] + [item["key"] for item in rubric] + ["manuscript_score"] + [item["key"] for item in audit] + ["total_score"]
    summary: list[dict[str, Any]] = []
    for system in sorted({line["system"] for line in table}):
        part = [line for line in table if line["system"] == system]
        entry: dict[str, Any] = {"system": system, "papers": len(part)}
        for key in summary_fields[2:]:
            entry[key] = round(statistics.mean(float(line[key]) for line in part), 2)
        summary.append(entry)
    with (out_dir / "summary_by_system.csv").open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=summary_fields)
        writer.writeheader()
        writer.writerows(summary)
    print(f"[aggregate] {len(table)} papers -> {out_dir / 'scores_by_paper.csv'}")
    for entry in summary:
        print(f"  {entry['system']:6s} papers={entry['papers']:3d} manuscript={entry['manuscript_score']:.2f}/80 "
              f"traceability={entry['number_traceability']:.2f}/10 reproducibility={entry['reproducibility']:.2f}/10 total={entry['total_score']:.2f}/100")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pdf-dir", required=True, help="Folder that contains the PDFs (searched recursively by file name).")
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--id-map", default=str(HERE / "blind_ids.csv"))
    parser.add_argument("--audit-csv", default=str(HERE / "two_dimension_scores_115.csv"))
    parser.add_argument("--model-profile", required=True, help="Scoring model profile, for example kimi-k2.6-no-thinking.")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--limit", type=int, default=0, help="Score only the first N papers of the id map (0 = all).")
    parser.add_argument("--max-chars", type=int, default=70000)
    parser.add_argument("--max-tokens", type=int, default=12000)
    parser.add_argument("--aggregate-only", action="store_true")
    args = parser.parse_args()

    agent = load_agent()
    out_dir = Path(args.out_dir)
    runs_dir = out_dir / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)
    id_rows = read_csv(Path(args.id_map))
    if args.limit > 0:
        id_rows = id_rows[: args.limit]

    if not args.aggregate_only:
        pdfs = find_pdfs(Path(args.pdf_dir))
        missing = [row["pdf"] for row in id_rows if row["pdf"] not in pdfs]
        if missing:
            raise SystemExit(f"{len(missing)} PDFs of the id map were not found under {args.pdf_dir}, e.g. {missing[:3]}")
        llm = agent.create_review_llm_client(args.model_profile)
        todo = [(row, r) for r in range(1, args.repeats + 1) for row in id_rows if not run_is_complete(runs_dir / f"{row['paper_id']}_r{r}.json")]
        print(f"[score_all] model={args.model_profile} papers={len(id_rows)} repeats={args.repeats} runs to do={len(todo)}", flush=True)
        errors = 0
        for index, (row, r) in enumerate(todo, start=1):
            target = runs_dir / f"{row['paper_id']}_r{r}.json"
            started = time.time()
            try:
                audit_dims = agent.load_audit_dimensions(Path(args.audit_csv), row["pdf"])
                payload = agent.review_pdf(
                    pdfs[row["pdf"]],
                    paper_id=row["paper_id"],
                    llm=llm,
                    model_profile=args.model_profile,
                    max_chars=args.max_chars,
                    max_tokens=args.max_tokens,
                    prompt_out=None,
                    profiles=["research_validity"],
                )
                agent.attach_audit_dimensions(payload, audit_dims)
                payload["repeat"] = r
                target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
                print(f"[{index}/{len(todo)}] {row['paper_id']} r{r}: manuscript {payload['manuscript_score']}/80, total {payload['total_score']}/100 ({time.time() - started:.0f}s)", flush=True)
            except Exception as exc:  # keep going; the run can be repeated later
                errors += 1
                with (out_dir / "errors.log").open("a", encoding="utf-8") as handle:
                    handle.write(f"{row['paper_id']} r{r}: {type(exc).__name__}: {exc}\n")
                print(f"[{index}/{len(todo)}] {row['paper_id']} r{r}: FAILED ({type(exc).__name__}); see errors.log", flush=True)
        if errors:
            print(f"[score_all] {errors} runs failed; run the same command again to repeat them")

    aggregate(agent, id_rows, runs_dir, out_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
