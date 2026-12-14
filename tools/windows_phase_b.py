"""Fork a completed scientific run into a new, unreviewed Phase B run."""
from pathlib import Path
import shutil


def provision(source: Path) -> Path:
    import wiscientist as w

    source = source.resolve()
    required = ["ledger.json", "ANALYSIS.md", "results.json", "results.tex",
                "STATUS.md", "phase_a_figures.json", "PHASE_A_DONE", "sim/protocol.json"]
    for name in required:
        if not (source / name).is_file():
            raise w.WaraError(f"Cannot reuse Phase A: missing {name}")
    w.ensure_clean(source)
    old = w.load_ledger(source)
    from tools.evidence import gate_details
    evidence_errors = gate_details(source, old)
    if evidence_errors:
        raise w.WaraError("Cannot reuse unverified evidence: " + "; ".join(evidence_errors))
    if old.get("run_type") != "paper" or old.get("state") not in w.COMPLETED_STATES:
        raise w.WaraError("Evidence reuse requires a completed paper run")
    if not old.get("initial_phases", {}).get("phase_a"):
        raise w.WaraError("Missing original Phase A execution provenance")
    from tools.review import phase_a_figure_paths
    phase_a_figure_paths(source)
    source_head = w.git_head(source)
    evidence = ["results.json", "ANALYSIS.md", "phase_a_figures.json", "PHASE_A_DONE"]
    evidence += [p.relative_to(source).as_posix() for p in (source / "sim").rglob("*")
                 if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"]
    manifest = {name: w.file_hash(source / name) for name in sorted(evidence)}
    destination = w.unique_run_dir("paper", "phase_b_rewrite")
    w.run_process(["git", "-c", "core.autocrlf=false", "clone", "--no-hardlinks", str(source), str(destination)],
                  cwd=w.ROOT, check=True)
    w.init_run_git(destination)
    for name, digest in manifest.items():
        if not (destination / name).is_file() or w.file_hash(destination / name) != digest:
            raise w.WaraError(f"Source evidence must be committed: {name}")
    archive = destination / "review" / "prior_run"
    archive.mkdir(parents=True)
    for name in ("ledger.json", "AGENTS.md", "TASK.md", "STYLE.md", "main.pdf",
                 "REVIEW.md", "COLLEAGUE.md", "CODE_AUDIT.md", "LOOP_REFEREE.md",
                 "TERMINAL_REVIEW.md"):
        path = destination / name
        if path.exists():
            shutil.move(str(path), str(archive / name))
    mode = old["settings"].get("sionna_mode", "auto")
    paper_type = old["settings"].get("paper_type", "design")
    analysis_kind = old["settings"].get("analysis_kind")
    w.copy_contracts_to(destination, mode, paper_type, analysis_kind)
    (destination / "scratch").mkdir(exist_ok=True)
    settings = {**w.resolved_runtime_settings(w.load_config()), "executor": "codex",
                "reviewer": "disabled", "review_model": None, "smoke": False,
                "sionna_mode": mode, "max_rounds": 0,
                "paper_type": paper_type, "analysis_kind": analysis_kind}
    ledger = w.base_ledger(destination, "paper", settings)
    ledger.update(state="initial_executor_pending", initial_stage="phase_b_pending",
                  registrations=old["registrations"],
                  evidence_verification=old["evidence_verification"],
                  evidence_sampling=old.get("evidence_sampling"),
                  reused_evidence=manifest,
                  protected_artifacts={"exemplars": w.frozen_exemplar_manifest(destination)},
                  initial_phases={"phase_a": old["initial_phases"]["phase_a"],
                                  "colleague": {"performed": False, "reason": "disabled_by_user"}},
                  provenance={"source_run": str(source), "source_commit": source_head,
                              "source_ledger_sha256": w.file_hash(source / "ledger.json"),
                              "evidence_reused_not_reexecuted": True,
                              "prior_terminal": old.get("terminal"),
                              "source_contract_sha256": {n: w.file_hash(source / n)
                                  for n in ("AGENTS.md", "TASK.md", "STYLE.md")},
                              "new_contract_sha256": {n: w.file_hash(destination / n)
                                  for n in ("AGENTS.md", "TASK.md", "STYLE.md")}})
    # This is a writing fork, not a fresh registration or a fresh Phase A.
    ledger["provision"]["commit_hash"] = source_head
    w.atomic_json(destination / "ledger.json", ledger)
    errors = gate_details(destination, ledger)
    if errors:
        raise w.WaraError("Fork evidence verification failed: " + "; ".join(errors))
    w.log_stage(destination, "startup", "Phase B evidence-reuse fork; external review disabled")
    w.commit_all(destination, "new writing contract; reuse scientific evidence; disable review")
    return destination


def command(args) -> None:
    import wiscientist as w
    destination = provision(args.source)
    print(f"Prepared Phase B: {destination}", flush=True)
    if not args.prepare_only:
        w.loop_run(destination)
