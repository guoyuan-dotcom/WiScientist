#!/usr/bin/env python3
"""WiScientist controller: a thin executor/reviewer orchestration harness."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import math
import os
import re
import shlex
import signal
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import tokenize
import unicodedata
from contextlib import nullcontext
from dataclasses import replace
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

if __package__:
    from .config_loader import experiment_root
else:
    from config_loader import experiment_root

try:
    import tomllib  # type: ignore[import-not-found]
except ModuleNotFoundError:  # Python 3.9/3.10 compatibility.
    tomllib = None  # type: ignore[assignment]


ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.toml"
GIT_HOOKS_CONFIG = f"core.hooksPath={os.devnull}"
CONTRACTS_DIR = ROOT / "contracts"
SURVEY_DIR = ROOT / "survey"
LIBRARY_DIR = ROOT / "library"
RUNS_DIR = experiment_root() or ROOT / "runs"
TOOLS_DIR = ROOT / "tools"
PAPER_EXEMPLARS_DIR = CONTRACTS_DIR / "exemplars"
PRIVATE_RUN_ROOTS = frozenset({".env", "exemplars", ".executor"})
COMPLETED_STATES = frozenset({"complete", "errors_cleared", "max_revisions_unresolved", "complete_unreviewed"})

PHASE_B_NO_REVIEW_MESSAGE = (
    "Read AGENTS.md and TASK.md, then execute Phase B completely using STYLE.md. "
    "External review is disabled by the user: do not request reviewer APIs, "
    "invent colleague questions, or claim review approval. Phase A evidence is "
    "already available. Read ANALYSIS.md, results.json and STATUS.md, write "
    "STORY.md and all manuscript deliverables, and record three title candidates "
    "and the final choice in STATUS.md. Preserve the existing scientific findings "
    "and disclose unsupported claims rather than manufacture an advantage. "
    "If this is an evidence-reuse run, results.json, ANALYSIS.md and all original "
    "sim/ files are frozen. Do not rerun or alter experiments. New presentation-only "
    "scripts may regenerate figures and results.tex from those existing results, "
    "using vendor/ieee_figure.py. Scheme-comparison curves must use its "
    "plot_common_cohort entry with per-geometry rows and retain the returned "
    "plotting record outside the manuscript. Preserve frozen phase_a_figures.json; "
    "write the active PDF inventory as phase_b_figures.json. Follow the updated "
    "benchmark containment and adverse-outcome rules in STYLE.md. "
    "Reference records must retain publisher-exact diacritics. "
    "If new scientific evidence is necessary, stop "
    "and explain the missing evidence in STATUS.md. Detailed statistical records "
    "remain in results.json/STATUS.md; manuscript presentation follows STYLE.md. "
    "Do not modify control surfaces. Write temporary files only under scratch/."
)

INITIAL_PAPER_MESSAGE = (
    "Read AGENTS.md and TASK.md, then execute TASK.md completely. Do not open "
    "STYLE.md until TASK.md begins Phase B. The contract files prevail."
    " In Phase B, record the three title candidates and final selection in STATUS.md."
)
MAX_GATE_FIXES = 4   # executor repair attempts per gate round (2 until 30 Sep 2026; recorded per run in ledger rounds[].gates.fix_executions)
PHASE_A_MESSAGE = (
    "Read AGENTS.md, TASK.md and EVIDENCE.md. Execute Phase A only; do not open STYLE.md, "
    "write the manuscript, or enter Phase B. Complete ANALYSIS.md, results.json, "
    "script-generated results.tex, sim/, STATUS.md, and result figures. List the "
    "result figures in phase_a_figures.json, a JSON array of paths under figures/. "
    "Write PHASE_A_DONE containing exactly PHASE_A_DONE, then exit.\n\n"
    "Before any evaluation, finalize all sim/ prerequisites including evaluate_point.py, "
    "aggregate.py and sim/protocol.json. Name in sim/protocol.json under \"figure_schemes\" "
    "the at most three baselines that the gain figure will draw. Do not write .git or "
    "run git add/commit. The orchestrator commits prerequisites then makes the protocol-only registration commit: "
    "atomically write scratch/registration_request.json as {\"sha256\": \"<SHA256 of the "
    "exact sim/protocol.json bytes>\"}. Wait for scratch/registration_receipt.json, "
    "check status is registered and protocol_sha256 matches, and record its "
    "commit_hash in STATUS.md under exactly ## Falsification protocol. If the "
    "receipt reports an error with \"retry\": true, correct sim/protocol.json or the entry point as the error says and write a new registration request (new sha256); at most five requests are accepted. If the receipt reports an error without retry, stop. No evaluation or top-level results.json "
    "may exist before the successful receipt; development outputs belong in "
     "scratch/. Never change the registered file afterwards."
)
PHASE_B_MESSAGE = (
    "Phase A is complete. Read COLLEAGUE.md and respond to each of its three "
    "questions in STATUS.md under ## Colleague response, with ### Question 1, "
    "### Question 2, and ### Question 3. Give reasons for retaining the setting, "
    "or state what you would change and why; do not rerun Phase A inside this "
    "run: the verified results are sealed, and a changed setting is a new "
    "registration in a new run. Identify the development/evaluation families. "
    "Disclose new protocol decisions in STATUS.md under ## Falsification "
    "protocol only. results.json and sim/ are sealed by the evidence "
    "verification and must not be edited in Phase B; results.tex may gain "
    "macros but no verified macro may change; never edit sim/protocol.json. "
    "Then execute Phase B completely, including STORY.md and all paper "
    "deliverables; record three title candidates and the final choice in "
    "STATUS.md. COLLEAGUE.md is advisory guidance, not an editable artifact. "
    "Do not modify control surfaces; write all previews and temporary files "
    "under scratch/. The contract prevails."
)
GATE_FIX_MESSAGE = (
    "Fix the items listed in gate_report.md; the contract files prevail. "
    "For a Phase B evidence-reuse run, the incoming results.json, ANALYSIS.md, "
    "PHASE_A_DONE, phase_a_figures.json and all inherited sim/ files are frozen "
    "byte-for-byte during gate repair too. Never add derived values to frozen "
    "results.json to satisfy number tracing. Express results using existing "
    "stored values and supported macro precision/percent semantics, or omit "
    "an unsupported numeric expression while retaining the scientific finding. "
    "Do not weaken preservation checks or edit their saved hashes. New "
    "presentation scripts may be repaired; scientific data may not."
)
REVISION_MESSAGE = (
    "REVIEW.md contains ERRORS and THE ONE CHANGE. Fix every item under ERRORS\n"
    "with the smallest sufficient change. Adopt THE ONE CHANGE only if, by\n"
    "your own judgment, it serves the paper's spine in STORY.md; if you\n"
    "decline it, record one sentence of reasoning in STATUS.md. Then reread\n"
    "the whole paper once end to end and repair what the edits broke. The\n"
    "contract prevails over the review on any conflict.\n\n"
    "If THE ONE CHANGE of a previous round was declined and any ERROR in this\n"
    "round concerns the same issue, the decline is void: fix it now and record\n"
    "that you did so in STATUS.md.\n\n"
    "You may contest an ERROR only with executed evidence: add a reproducible check under sim/checks/ whose result is written to a JSON file under sim/checks/ (results.json is sealed and is never edited), cite it in STATUS.md, and leave every file that already exists under sim/ unchanged — sim/protocol.json included, since it is the registration record. A revision that changes any existing file under sim/ is a fix, not a contest, and is recorded as one. Anything learned about the protocol after the fact — its timing, how a margin was chosen, what the intervals mean — is disclosed in STATUS.md under ## Falsification protocol, never by editing sim/protocol.json or results.json.\n\n"
    "A contested ERROR goes back to the auditor with your check attached. Contesting without an executed\n"
    "check is not permitted.\n\n"
    "After narrowing any claim, re-derive the abstract, the contribution\n"
    "statement, and the conclusion from STORY.md so that no headline claim\n"
    "exceeds its body support.\n\n"
    "Rebuttal record format: results.json.rebuttal_checks is a list of objects\n"
    "with error (the exact ERROR text), check (sim/checks/... path), command,\n"
    "exit_code (0), and stdout (the executed result). Cite the check path in\n"
    "STATUS.md. Only new files under sim/checks/ are permitted for a contest;\n"
    "existing checks are invariant too. Do not claim a contest\n"
    "without this record.\n\n"
    "Record the improvement decision in STATUS.md as THE ONE CHANGE\n"
    "adopted: <reason> or THE ONE CHANGE declined: <reason>.\n\n"
    "When an ERROR concerns evidence — a missing comparator, an unmatched tuning budget, an unexplained or unattributed gain, a reused evaluation sample — the fix is the experiment, not the wording: run it, and narrow the claim only if the experiment cannot be executed within this run, recording in STATUS.md why it cannot."
)

SURVEY_INITIAL_MESSAGE = (
    "Read SURVEY_TASK.md and SKELETON_SPEC.md, compare every draft with the "
    "exemplars, and execute stages (1)--(4) completely. Stop after producing "
    "the provisional report; the orchestrator will supply the independent "
    "adversarial verdicts required for stage (5)."
)
SURVEY_REVISE_MESSAGE = (
    "Execute only the first part of SURVEY_TASK.md stage (5), using the "
    "verdict files under survey_review/adversarial/. Apply every WEAKEN "
    "finding with the smallest sufficient revision and delete both the TeX "
    "and PDF for every KILL candidate. Keep filenames and provisional ranks "
    "unchanged for all survivors. Recompile every revised skeleton. Do not "
    "perform pairwise ranking or rewrite the overall report yet."
)
SURVEY_REPORT_MESSAGE = (
    "Complete SURVEY_TASK.md stage (5). Read survey_review/final_ranking.md "
    "and the adversarial and pairwise records under survey_review/. Rename "
    "the surviving idea TeX/PDF pairs to contiguous final ranks in exactly "
    "that order, update and compile 00_overall_report so it contains the "
    "final order and per-candidate verdicts, and update STATUS.md. In the "
    "report's ranked list, print every final filename stem; in each reviewed "
    "candidate's dossier, print its original candidate identifier and exact "
    "KILL, WEAKEN, or SURVIVES verdict together. Include every pairwise record "
    "from survey_review/final_ranking.md with both original candidate "
    "identifiers and its winner or TIE. Do not restore any KILL candidate, and "
    "do not edit surviving skeleton content while renaming files."
)

PAIRWISE_QUESTION = (
    "solved well, which problem would this field care more about?"
)

NULL_USAGE = {
    "input_tokens": None,
    "output_tokens": None,
    "cached_input_tokens": None,
    "cache_write_input_tokens": None,
    "reasoning_tokens": None,
    "cost_usd": None,
}

MODEL_TOKEN_PRICES = {
    "gpt-5.6": (4.0, 0.4, 20.0),
    "gpt-5.6-sol": (4.0, 0.4, 20.0),
    "gpt-5.6-terra": (2.0, 0.2, 12.0),
    "gpt-5.6-luna": (0.2, 0.02, 1.2),
}
API_PREFLIGHT_TIMEOUT_SECONDS = 30.0
EXECUTOR_CAPACITY_BACKOFF_SECONDS = (120, 300, 600)
PROTOCOL_EDIT_MESSAGE = (
    'Your edit to sim/protocol.json was not accepted: sim/protocol.json is the registration record and is never edited after the first results are committed. Its registered content has been restored. The content of your edit is preserved at <path>. Re-express what it disclosed as disclosures in STATUS.md under ## Falsification protocol; results.json is sealed and is not edited. Change nothing else.'
)


class WaraError(RuntimeError):
    """Expected, user-actionable orchestration failure."""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def launch_log_path(run_dir: Path) -> Path:
    return run_dir / "launch.log"


def _append_launch_text(path: Path, value: str) -> None:
    """Append without following a caller-planted final-component symlink."""

    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags, 0o600)
    except OSError as exc:
        raise WaraError(f"Cannot safely append launch log {path}: {exc}") from exc
    metadata = os.fstat(descriptor)
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
        os.close(descriptor)
        raise WaraError(
            f"Cannot append launch log through a non-regular or linked file: {path}"
        )
    with os.fdopen(descriptor, "a", encoding="utf-8", buffering=1) as stream:
        stream.write(value)


def log_stage(run_dir: Path, stage: str, message: str) -> None:
    """Line-buffer one operator-facing stage event to stdout and launch.log."""

    line = f"{utc_now()} [{stage}] {message}"
    print(line, flush=True)
    _append_launch_text(launch_log_path(run_dir), line + "\n")


def _tee_subprocess(
    argv: list[str],
    *,
    cwd: Path,
    input_text: str | None,
    timeout_seconds: int | None,
    log_path: Path,
    env: dict[str, str] | None = None,
) -> tuple[subprocess.CompletedProcess[str], bool]:
    """Run a process while teeing complete stdout/stderr lines in real time."""

    is_windows = os.name == "nt"
    creationflags = (
        getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        if is_windows and timeout_seconds is not None
        else 0
    )
    process = subprocess.Popen(
        argv,
        cwd=cwd,
        env={
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            **{
            key: value
            for key, value in (os.environ if env is None else env).items()
            if key
            not in {
                "OPENAI_API_KEY",
                "OPENAI_ORG_ID",
                "OPENAI_ORGANIZATION",
                "OPENAI_PROJECT",
                "OPENAI_PROJECT_ID",
            }
            },
        },
        stdin=subprocess.PIPE if input_text is not None else None,
        text=True,
        encoding="utf-8-sig",
        errors="replace",
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        bufsize=1,
        start_new_session=not is_windows and timeout_seconds is not None,
        creationflags=creationflags,
    )
    if process.stdout is None or process.stderr is None:
        raise WaraError("Cannot capture executor output streams")
    stdout_lines: list[str] = []
    stderr_lines: list[str] = []
    pump_errors: list[str] = []
    write_lock = threading.Lock()

    def pump(stream: Any, captured: list[str], label: str, console: Any) -> None:
        for line in iter(stream.readline, ""):
            captured.append(line)
            console.write(line)
            console.flush()
            with write_lock:
                try:
                    _append_launch_text(log_path, f"[{label}] {line}")
                except WaraError as exc:
                    if not pump_errors:
                        pump_errors.append(str(exc))
        stream.close()

    stdout_thread = threading.Thread(
        target=pump,
        args=(process.stdout, stdout_lines, "stdout", sys.stdout),
        daemon=True,
    )
    stderr_thread = threading.Thread(
        target=pump,
        args=(process.stderr, stderr_lines, "stderr", sys.stderr),
        daemon=True,
    )
    stdout_thread.start()
    stderr_thread.start()
    if process.stdin is not None:
        try:
            process.stdin.write(input_text or "")
            process.stdin.close()
        except BrokenPipeError:
            pass

    timed_out = False
    try:
        process.wait(timeout=timeout_seconds)
    except subprocess.TimeoutExpired:
        timed_out = True
        if is_windows:
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        else:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    process.wait()
    stdout_thread.join()
    stderr_thread.join()
    if pump_errors:
        raise WaraError(
            "Executor output could not be safely written to launch.log: "
            + pump_errors[0]
        )
    return (
        subprocess.CompletedProcess(
            argv,
            process.returncode,
            "".join(stdout_lines),
            "".join(stderr_lines),
        ),
        timed_out,
    )


def load_config() -> dict[str, Any]:
    if tomllib is None:
        return _load_simple_toml(CONFIG_PATH)
    try:
        with CONFIG_PATH.open("rb") as stream:
            return tomllib.load(stream)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise WaraError(f"Cannot load {CONFIG_PATH}: {exc}") from exc


def _load_simple_toml(path: Path) -> dict[str, Any]:
    """Parse the small string/int/array subset used by config.toml.

    Python 3.11+ uses tomllib above. This strict fallback keeps the documented
    CLI usable with the system Python on older Macs without adding a runtime
    dependency or pretending to be a general TOML implementation.
    """

    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError as exc:
        raise WaraError(f"Cannot load {path}: {exc}") from exc
    result: dict[str, Any] = {}
    section: dict[str, Any] = result
    index = 0
    while index < len(lines):
        stripped = lines[index].strip()
        index += 1
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("[") and stripped.endswith("]"):
            names = [name.strip() for name in stripped[1:-1].split(".")]
            if not all(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", name) for name in names):
                raise WaraError(f"Unsupported TOML section in {path}: {stripped}")
            section = result
            for name in names:
                child = section.setdefault(name, {})
                if not isinstance(child, dict):
                    raise WaraError(f"Conflicting TOML section {stripped} in {path}")
                section = child
            continue
        if "=" not in stripped:
            raise WaraError(f"Unsupported TOML line in {path}: {stripped}")
        key, raw_value = (part.strip() for part in stripped.split("=", 1))
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", key):
            raise WaraError(f"Unsupported TOML key in {path}: {key}")
        if raw_value.startswith("["):
            balance = raw_value.count("[") - raw_value.count("]")
            while balance > 0 and index < len(lines):
                continuation = lines[index].strip()
                index += 1
                raw_value += "\n" + continuation
                balance += continuation.count("[") - continuation.count("]")
            if balance != 0:
                raise WaraError(f"Unterminated TOML array {key!r} in {path}")
        try:
            if raw_value in {"true", "false"}:
                value: Any = raw_value == "true"
            elif re.fullmatch(r"[-+]?\d+", raw_value):
                value = int(raw_value)
            elif re.fullmatch(r"[-+]?(?:\d+\.\d*|\.\d+)", raw_value):
                value = float(raw_value)
            else:
                value = ast.literal_eval(raw_value)
        except (SyntaxError, ValueError) as exc:
            raise WaraError(f"Unsupported TOML value for {key!r} in {path}") from exc
        if not isinstance(value, (str, int, float, bool, list)):
            raise WaraError(f"Unsupported TOML value type for {key!r} in {path}")
        section[key] = value
    return result


def slugify(value: str, fallback: str = "run") -> str:
    normalized = unicodedata.normalize("NFKD", value)
    ascii_value = normalized.encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "_", ascii_value).strip("_")
    return (slug[:64].rstrip("_") or fallback)


def unique_run_dir(prefix: str, slug: str) -> Path:
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    base = f"{prefix}_{slug}_{date.today().isoformat()}"
    candidate = RUNS_DIR / base
    suffix = 2
    for _ in range(20):
        # Skip existing historical names; only mkdir claims a new name.
        while os.path.lexists(candidate) or os.path.lexists(ROOT / "runs" / candidate.name):
            candidate = RUNS_DIR / f"{base}_{suffix}"
            suffix += 1
        try:
            candidate.mkdir(parents=False)
        except FileExistsError:
            candidate = RUNS_DIR / f"{base}_{suffix}"
            suffix += 1
            continue
        print(f"Provisioning directory: {candidate}", flush=True)
        return candidate.resolve()
    raise WaraError("Could not reserve a run directory after 20 atomic mkdir attempts")


def run_process(
    argv: list[str],
    *,
    cwd: Path,
    input_text: str | None = None,
    check: bool = False,
) -> subprocess.CompletedProcess[str]:
    completed = subprocess.run(
        argv,
        cwd=cwd,
        env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
        input=input_text,
        text=True,
        encoding="utf-8-sig",
        errors="replace",
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if check and completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip()
        raise WaraError(
            f"Command failed ({completed.returncode}): {' '.join(argv)}\n{detail}"
        )
    return completed


def git(run_dir: Path, *args: str, check: bool = True) -> str:
    completed = run_process(
        ["git", "-c", GIT_HOOKS_CONFIG, *args],
        cwd=run_dir,
        check=check,
    )
    return completed.stdout.strip()


def init_run_git(run_dir: Path) -> None:
    git(run_dir, "init", "-q")
    git(run_dir, "config", "user.name", "WARA 2.0")
    git(run_dir, "config", "user.email", "wara2@local")
    # The protocol registration commit must preserve the exact bytes hashed by
    # the executor.  A user's global Windows core.autocrlf setting would
    # otherwise normalize CRLF to LF while the blob is staged.
    git(run_dir, "config", "core.autocrlf", "false")
    git(run_dir, "config", "core.safecrlf", "true")


def commit_all(run_dir: Path, message: str) -> str:
    git(run_dir, "add", "-A")
    staged = git(run_dir, "diff", "--cached", "--name-only")
    if not staged:
        raise WaraError(f"Stage {message!r} produced no committable changes")
    git(run_dir, "commit", "-q", "-m", message)
    return git(run_dir, "rev-parse", "HEAD")


def git_head(run_dir: Path) -> str:
    return git(run_dir, "rev-parse", "HEAD")


def ensure_clean(run_dir: Path) -> None:
    dirty = git(run_dir, "status", "--porcelain")
    if dirty:
        raise WaraError(
            "Run worktree has uncommitted changes; refusing to absorb unrelated "
            f"edits:\n{dirty}"
        )


def atomic_json(path: Path, payload: dict[str, Any]) -> None:
    payload["updated_at"] = utc_now()
    fd, raw_temp = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temp_path = Path(raw_temp)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2, ensure_ascii=False, sort_keys=True)
            stream.write("\n")
        os.replace(temp_path, path)
    finally:
        if temp_path.exists():
            temp_path.unlink()


def load_ledger(run_dir: Path) -> dict[str, Any]:
    path = run_dir / "ledger.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise WaraError(f"Cannot read valid ledger {path}: {exc}") from exc
    if data.get("schema_version") != 1 or data.get("run_type") not in {
        "paper",
        "survey",
    }:
        raise WaraError(f"Unsupported ledger schema in {path}")
    return data


def normalized_usage(candidate: Any) -> dict[str, Any]:
    result = dict(NULL_USAGE)
    if not isinstance(candidate, dict):
        return result

    aliases = {
        "input_tokens": ("input_tokens", "input_token_count"),
        "output_tokens": ("output_tokens", "output_token_count"),
        "cached_input_tokens": ("cached_input_tokens", "cached_tokens"),
        "cost_usd": ("cost_usd", "total_cost_usd", "cost"),
    }
    for target, keys in aliases.items():
        for key in keys:
            if key in candidate and isinstance(candidate[key], (int, float)):
                result[target] = candidate[key]
                break
    # Preserve every tool-reported token/cost subfield in addition to the
    # stable cross-backend summary above.
    result["reported"] = candidate
    return result


def _usage_number(value: Any, name: str) -> int:
    if isinstance(value, dict):
        raw = value.get(name, 0)
    else:
        raw = getattr(value, name, 0)
    return int(raw) if isinstance(raw, (int, float)) else 0


def estimate_call_cost(record: dict[str, Any]) -> float | None:
    """Estimate text-token cost from the model-reported Responses usage."""

    model = str(record.get("model_requested") or record.get("model") or "")
    prices = MODEL_TOKEN_PRICES.get(model)
    if prices is None:
        return None
    usage = record.get("usage")
    if usage is None:
        return None
    input_tokens = _usage_number(usage, "input_tokens")
    output_tokens = _usage_number(usage, "output_tokens")
    if isinstance(usage, dict):
        input_details = usage.get("input_tokens_details") or {}
    else:
        input_details = getattr(usage, "input_tokens_details", None) or {}
    cached_tokens = _usage_number(input_details, "cached_tokens")
    cache_write_tokens = _usage_number(input_details, "cache_write_tokens")
    uncached_tokens = max(0, input_tokens - cached_tokens - cache_write_tokens)
    input_rate, cached_rate, output_rate = prices
    long_input_multiplier = 2.0 if input_tokens > 272_000 else 1.0
    long_output_multiplier = 1.5 if input_tokens > 272_000 else 1.0
    token_cost = (
        uncached_tokens * input_rate * long_input_multiplier
        + cache_write_tokens * input_rate * 1.25 * long_input_multiplier
        + cached_tokens * cached_rate * long_input_multiplier
        + output_tokens * output_rate * long_output_multiplier
    ) / 1_000_000
    web_search_calls = int(record.get("web_search_calls") or 0)
    return round(token_cost + 0.01 * web_search_calls, 8)


def unknown_call_reservation(call: dict[str, Any]) -> float:
    """A bounded text-only lost request may reserve budget, never invent usage.

    Only the explicit operator recovery helper installs this receipt. Generic
    unknown calls still block. Charge the worst cache-write/long-context rates,
    maximum output and every possible SDK attempt; never treat a lost reply as
    free or claim that this reservation is an actual/reconciled invoice.
    """
    bound = call.get("budget_reservation")
    if (call.get("cost_usd") is not None
            or call.get("cost_estimate_status") != "unknown_response_not_received"
            or not isinstance(bound, dict)
            or bound.get("method") != "text_utf8_upper_bound_v1"):
        return 0.0
    prices = MODEL_TOKEN_PRICES.get(str(call.get("model_requested")))
    keys = ("utf8_bytes", "text_blocks", "max_output_tokens", "sdk_attempts")
    if prices is None or any(type(bound.get(k)) is not int or bound[k] <= 0 for k in keys):
        return 0.0
    if bound["max_output_tokens"] > 128_000 or bound["sdk_attempts"] > 3:
        return 0.0
    if not re.fullmatch(r"[0-9a-f]{64}", str(bound.get("input_sha256", ""))):
        return 0.0
    # Byte-level text tokenization cannot use more ordinary tokens than input
    # bytes. Add a deliberately large envelope/special-token allowance per
    # block; do not use the usual bytes/4 estimate for a hard reservation.
    input_bound = bound["utf8_bytes"] + 4096 * (bound["text_blocks"] + 2)
    amount = math.ceil(bound["sdk_attempts"] * (
        input_bound * prices[0] * 1.25 * 2
        + bound["max_output_tokens"] * prices[2] * 1.5
    ) / 1_000_000)
    if bound.get("reserved_usd") != amount:
        return 0.0
    return float(amount)


def review_cost_total(ledger: dict[str, Any]) -> float:
    total = 0.0
    for call in ledger.get("model_calls", []):
        cost = call.get("cost_usd")
        if isinstance(cost, (int, float)):
            total += float(cost)
        else:
            total += unknown_call_reservation(call)
    return round(total, 8)


def unknown_review_cost_calls(ledger: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        call
        for call in ledger.get("model_calls", [])
        if call.get("cost_usd") is None
        and call.get("cost_estimate_status") == "unknown_response_not_received"
        and not unknown_call_reservation(call)
    ]


def append_model_call(run_dir: Path, record: dict[str, Any]) -> None:
    ledger = load_ledger(run_dir)
    stored = dict(record)
    if "cost_usd" not in stored:
        stored["cost_usd"] = estimate_call_cost(stored)
    ledger.setdefault("model_calls", []).append(stored)
    ledger["review_cost_usd"] = review_cost_total(ledger)
    ledger["review_reserved_usd"] = sum(unknown_call_reservation(c) for c in ledger["model_calls"])
    atomic_json(run_dir / "ledger.json", ledger)


def reserve_interrupted_code_audit(
    run_dir: Path, *, expected_head: str, measurement_id: int,
    reason: str, sdk_attempts: int,
) -> dict[str, Any]:
    """Explicit recovery of an identified lost first audit; no API/science edits.

    The operator first verifies interruption, absence of a response and the SDK
    retry count. Preserve the frozen input and reserve all possible charges.
    The normal loop may subsequently retry the same pending audit; no previous
    verdict is inferred, consumed or counted as a consistency confirmation.
    """
    from tools import review as review_tool
    run_dir = validate_run_path(run_dir)
    ensure_clean(run_dir)
    ledger = load_ledger(run_dir)
    if git_head(run_dir) != expected_head or ledger.get("state") != "review_pending" or not reason.strip():
        raise WaraError("Interrupted audit does not match its authorized review checkpoint")
    state = ledger["rounds"][-1].get("audit_consistency") or {}
    pending = ledger.get("pending_paid_responses", {}).get("code audit")
    if state.get("attempts") or pending:
        raise WaraError("A preserved audit verdict must be reused, not reserved/replaced")
    measurements = ledger.get("audit_input_measurements", [])
    if (type(measurement_id) is not int or not 1 <= measurement_id <= len(measurements)
            or measurement_id != len(measurements)):
        raise WaraError("Interrupted audit measurement is not the latest request")
    measurement = measurements[measurement_id - 1]
    if (measurement.get("input_measurement_id") != measurement_id
            or measurement.get("status") not in {"request_pending", "error"}
            or measurement.get("purpose") != "code audit"
            or measurement.get("output_retry_attempt") != 0):
        raise WaraError("Only an unreturned first audit request can be reserved")
    path = run_dir / state.get("input_path", "")
    require_contained_path(run_dir, path)
    if file_hash(path) != state.get("input_sha256"):
        raise WaraError("Interrupted audit input checkpoint changed")
    content = json.loads(path.read_text(encoding="utf-8-sig"))["content"]
    if not content or any(b.get("type") != "input_text" or not isinstance(b.get("text"), str) for b in content):
        raise WaraError("Lost-request reservation is restricted to text-only audits")
    settings = ledger["settings"]
    model = str(measurement["model_requested"])
    if model != settings["review_model"] or model not in MODEL_TOKEN_PRICES:
        raise WaraError("Interrupted audit model has no pinned price schedule")
    bound = {
        "method": "text_utf8_upper_bound_v1", "input_sha256": state["input_sha256"],
        "utf8_bytes": len(review_tool.CODE_AUDIT_SYSTEM_PROMPT.encode("utf-8"))
                      + sum(len(b["text"].encode("utf-8")) for b in content),
        "text_blocks": len(content),
        "max_output_tokens": review_tool.output_token_limits(settings)["in_loop_max_output_tokens"],
        "sdk_attempts": sdk_attempts,
        "billing_note": "Worst-case budget reservation, not actual usage or reconciled billing; no response/id available.",
    }
    if type(sdk_attempts) is not int or not 1 <= sdk_attempts <= 3:
        raise WaraError("Unsupported/unknown SDK attempt bound")
    prices = MODEL_TOKEN_PRICES[model]
    bound["reserved_usd"] = math.ceil(sdk_attempts * (
        (bound["utf8_bytes"] + 4096 * (len(content) + 2)) * prices[0] * 1.25 * 2
        + bound["max_output_tokens"] * prices[2] * 1.5
    ) / 1_000_000)
    failure = {
        **measurement, "timestamp_utc": utc_now(), "status": "interrupted_result_unknown",
        "preflight": False, "error_type": "KeyboardInterrupt", "error": reason,
        "evidence_surface": "sim_sources_system_model_compact_results_json",
        "cost_usd": None, "estimated_cost_usd": None, "usage": {},
        "cost_estimate_status": "unknown_response_not_received", "budget_reservation": bound,
    }
    matches = [c for c in ledger.get("model_calls", []) if c.get("input_measurement_id") == measurement_id]
    if matches:
        if len(matches) != 1 or matches[0].get("cost_estimate_status") != "unknown_response_not_received":
            raise WaraError("Audit usage already recorded; cannot replace it by a reservation")
        matches[0].update(failure)
    else:
        ledger.setdefault("model_calls", []).append(failure)
    measurements[measurement_id - 1].update(failure)
    ledger["review_cost_usd"] = review_cost_total(ledger)
    ledger["review_reserved_usd"] = sum(unknown_call_reservation(c) for c in ledger["model_calls"])
    atomic_json(run_dir / "ledger.json", ledger)
    commit = commit_all(run_dir, "interrupted audit recorded with conservative budget reservation")
    enforce_review_budget(run_dir, "retry of interrupted audit")
    return {"commit_hash": commit, "budget_reservation": bound, "review_cost_usd": ledger["review_cost_usd"]}


def validated_review_cap(value: Any, label: str = "max_review_usd_per_run") -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(float(value))
        or float(value) <= 0
    ):
        raise WaraError(f"{label} must be a positive finite number")
    return float(value)


def enforce_review_budget(run_dir: Path, purpose: str) -> None:
    ledger = load_ledger(run_dir)
    unknown = unknown_review_cost_calls(ledger)
    if unknown:
        raise WaraError(
            f"Cannot continue before {purpose}: {len(unknown)} API call(s) have "
            "unknown billing after a lost/error response. Reconcile the amount "
            "with --reconcile-unknown-review-usd before resuming."
        )
    cap = validated_review_cap(
        ledger.get("settings", {}).get("max_review_usd_per_run")
    )
    spent = review_cost_total(ledger)
    if spent >= cap:
        ledger["review_budget_stop"] = {
            "purpose": purpose,
            "spent_usd": spent,
            "cap_usd": cap,
            "detected_at": utc_now(),
        }
        atomic_json(run_dir / "ledger.json", ledger)
        log_stage(
            run_dir,
            "budget",
            f"stopped before {purpose}: estimated ${spent:.4f} reached ${cap:.2f}",
        )
        commit_all(run_dir, "review budget stop")
        raise WaraError(
            f"Review budget exhausted before {purpose}: estimated ${spent:.4f} "
            f"of ${cap:.2f}. The run is preserved for inspection/resume."
        )


def note_review_budget_after_call(run_dir: Path) -> bool:
    ledger = load_ledger(run_dir)
    cap = validated_review_cap(ledger["settings"]["max_review_usd_per_run"])
    spent = review_cost_total(ledger)
    if spent <= cap:
        return False
    ledger["review_budget_exceeded"] = {
        "spent_usd": spent,
        "cap_usd": cap,
        "detected_at": utc_now(),
    }
    atomic_json(run_dir / "ledger.json", ledger)
    log_stage(
        run_dir,
        "budget",
        f"estimated review cost ${spent:.4f} exceeded ${cap:.2f}; no further review calls",
    )
    return True


def preserve_paid_response(
    run_dir: Path,
    purpose: str,
    text: str,
    record: dict[str, Any],
    *,
    over_budget: bool,
) -> Path:
    """Checkpoint every completed paid response before downstream parsing."""

    ledger = load_ledger(run_dir)
    root = "survey_review" if ledger.get("run_type") == "survey" else "review"
    path = run_dir / root / "paid_responses" / f"{slugify(purpose)}.md"
    parent = path.parent
    try:
        parent.resolve(strict=True).relative_to(run_dir.resolve())
    except (OSError, ValueError) as exc:
        raise WaraError(f"Unsafe over-budget response directory: {parent}") from exc
    if parent.is_symlink() or path.is_symlink():
        raise WaraError(f"Unsafe over-budget response path: {path}")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags, 0o600)
    except OSError as exc:
        raise WaraError(f"Cannot safely preserve paid response {path}: {exc}") from exc
    metadata = os.fstat(descriptor)
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
        os.close(descriptor)
        raise WaraError(
            f"Cannot preserve paid response through a non-regular or linked file: {path}"
        )
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        stream.write(text.rstrip() + "\n")
    ledger = load_ledger(run_dir)
    ledger.setdefault("pending_paid_responses", {})[purpose] = {
        "path": path.relative_to(run_dir).as_posix(),
        "record": record,
        "preserved_at": utc_now(),
        "consumed_at": None,
        "over_budget": over_budget,
    }
    atomic_json(run_dir / "ledger.json", ledger)
    suffix = "over budget" if over_budget else "response checkpoint"
    commit_all(run_dir, f"{slugify(purpose)} {suffix}")
    return path


def consume_preserved_paid_response(
    run_dir: Path, purpose: str
) -> tuple[str, dict[str, Any]] | None:
    """Reuse an already paid response after an explicit budget-cap increase."""

    ledger = load_ledger(run_dir)
    item = ledger.get("pending_paid_responses", {}).get(purpose)
    if not isinstance(item, dict) or item.get("consumed_at") is not None:
        return None
    relative = Path(str(item.get("path") or ""))
    path = run_dir / relative
    require_contained_path(run_dir, path)
    text = path.read_text(encoding="utf-8-sig").strip()
    if not text:
        raise WaraError(f"Preserved paid response is empty: {relative}")
    record = dict(item.get("record") or {})
    record["reused_preserved_response"] = True
    record["preserved_response_over_budget"] = bool(item.get("over_budget"))
    return text, record


def mark_preserved_response_consumed(
    ledger: dict[str, Any], purpose: str
) -> None:
    """Mark a replay only in the same ledger write as its downstream checkpoint."""

    item = ledger.get("pending_paid_responses", {}).get(purpose)
    if isinstance(item, dict) and item.get("consumed_at") is None:
        item["consumed_at"] = utc_now()
    ledger.get("format_retry_failures", {}).pop(purpose, None)


def mark_preserved_response_invalid(
    ledger: dict[str, Any], purpose: str, error: Exception
) -> int:
    """Consume malformed text and permit at most one fresh format retry."""

    item = ledger.get("pending_paid_responses", {}).get(purpose)
    if isinstance(item, dict) and item.get("consumed_at") is None:
        item["consumed_at"] = utc_now()
        item["invalid_format"] = str(error)
    failures = ledger.setdefault("format_retry_failures", {}).setdefault(
        purpose, []
    )
    failures.append({"timestamp_utc": utc_now(), "error": str(error)})
    return len(failures)


def enforce_format_retry_limit(run_dir: Path, purpose: str) -> None:
    ledger = load_ledger(run_dir)
    failures = ledger.get("format_retry_failures", {}).get(purpose, [])
    if len(failures) >= 2:
        raise WaraError(
            f"Reviewer format retry exhausted for {purpose}: two completed paid "
            "responses were unparsable. Raw responses and errors are preserved; "
            "no third paid call will be made automatically."
        )


def resolved_runtime_settings(config: dict[str, Any]) -> dict[str, Any]:
    from tools import review as review_tool

    defaults = config.get("defaults", {})
    from tools import evidence
    settings = {
        "reasoning_effort_in_loop": str(
            defaults.get("reasoning_effort_in_loop", "medium")
        ),
        "reasoning_effort_terminal": str(
            defaults.get("reasoning_effort_terminal", "max")
        ),
        "reasoning_effort_audit": str(
            defaults.get("reasoning_effort_audit", "medium")
        ),
        "render_dpi": int(defaults.get("render_dpi", 150)),
        "max_review_usd_per_run": defaults.get("max_review_usd_per_run", 50),
    }
    valid_efforts = {"none", "minimal", "low", "medium", "high", "xhigh", "max"}
    for key in (
        "reasoning_effort_in_loop",
        "reasoning_effort_terminal",
        "reasoning_effort_audit",
    ):
        if settings[key] not in valid_efforts:
            raise WaraError(f"{key} has unsupported value {settings[key]!r}")
    if settings["render_dpi"] <= 0:
        raise WaraError("render_dpi must be positive")
    settings["max_review_usd_per_run"] = validated_review_cap(
        settings["max_review_usd_per_run"]
    )
    try:
        settings.update(review_tool.output_token_limits(defaults))
        settings.update(evidence.settings(defaults))
        settings["evidence_required"] = True
    except (ValueError, evidence.EvidenceError) as exc:
        raise WaraError(str(exc)) from exc
    return settings


def _review_runtime() -> tuple[Any, str]:
    if load_config().get("defaults", {}).get("review_enabled", True) is False:
        raise WaraError("External review APIs are disabled in config.toml")
    try:
        from tools import review as review_tool
    except (ImportError, OSError) as exc:
        raise WaraError(f"Cannot import tools/review.py: {exc}") from exc
    loader = getattr(review_tool, "load_review_settings", None) or getattr(
        review_tool, "_load_review_settings", None
    )
    client_factory = getattr(review_tool, "openai_client", None) or getattr(
        review_tool, "_openai_client", None
    )
    if loader is None or client_factory is None:
        raise WaraError("tools/review.py does not expose its API settings/client helpers")
    try:
        api_key, model = loader()
        client = client_factory(api_key)
    except SystemExit as exc:
        raise WaraError(str(exc)) from exc
    return client, str(model)


def _jsonable(value: Any) -> Any:
    if value is None:
        return None
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _count_response_web_searches(response: Any) -> int:
    count = 0
    for item in getattr(response, "output", None) or []:
        item_type = getattr(item, "type", None)
        if item_type == "web_search_call":
            count += 1
    return count


def _api_record(
    response: Any,
    *,
    model: str,
    purpose: str,
    evidence_surface: str,
    elapsed_seconds: float,
    preflight: bool,
) -> dict[str, Any]:
    usage = _jsonable(getattr(response, "usage", None)) or {}
    input_details = usage.get("input_tokens_details", {}) if isinstance(usage, dict) else {}
    output_details = usage.get("output_tokens_details", {}) if isinstance(usage, dict) else {}
    record = {
        "timestamp_utc": utc_now(),
        "purpose": purpose,
        "evidence_surface": evidence_surface,
        "preflight": preflight,
        "model_requested": model,
        "model_returned": getattr(response, "model", None),
        "response_id": getattr(response, "id", None),
        "status": getattr(response, "status", None),
        "incomplete_details": _jsonable(
            getattr(response, "incomplete_details", None)
        ),
        "elapsed_seconds": round(elapsed_seconds, 3),
        "usage": usage,
        "input_tokens": _usage_number(usage, "input_tokens"),
        "cached_input_tokens": _usage_number(input_details, "cached_tokens"),
        "cache_write_input_tokens": _usage_number(
            input_details, "cache_write_tokens"
        ),
        "output_tokens": _usage_number(usage, "output_tokens"),
        "reasoning_tokens": _usage_number(output_details, "reasoning_tokens"),
        "web_search_calls": _count_response_web_searches(response),
    }
    record["cost_usd"] = estimate_call_cost(record)
    return record


def _friendly_api_failure(exc: Exception, purpose: str) -> WaraError:
    code = str(getattr(exc, "code", "") or "")
    body = str(getattr(exc, "body", "") or "")
    message = str(exc)
    combined = " ".join((code, body, message)).lower()
    if "insufficient_quota" in combined or "billing" in combined:
        detail = "API quota or credit balance is insufficient"
    elif "rate_limit" in combined or "rate limit" in combined:
        detail = "API rate/quota limit rejected the probe"
    elif "authentication" in combined or "api key" in combined:
        detail = "API authentication failed"
    else:
        detail = f"API preflight/call failed ({type(exc).__name__})"
    return WaraError(
        f"{detail} before/during {purpose}; no further model call was made. "
        f"Check wara2/.env and the OpenAI project billing/limits. Detail: {message}"
    )


def api_quota_preflight(
    purpose: str,
    *,
    expected_model: str | None = None,
    run_dir: Path | None = None,
) -> dict[str, Any]:
    """Use a tiny live response as the ordinary-key quota/balance probe."""

    client, model = _review_runtime()
    if expected_model is not None and model != expected_model:
        raise WaraError(
            f"OPENAI_MODEL changed during the run ({expected_model!r} -> {model!r}); "
            "refusing to mix reviewer models."
        )
    started = time.perf_counter()
    try:
        response = client.responses.create(
            model=model,
            instructions="Return exactly OK.",
            input="OK",
            reasoning={"effort": "none"},
            max_output_tokens=16,
            truncation="disabled",
            store=False,
            timeout=API_PREFLIGHT_TIMEOUT_SECONDS,
        )
    except Exception as exc:
        if run_dir is not None:
            failure = {
                "timestamp_utc": utc_now(),
                "purpose": purpose,
                "evidence_surface": "quota_preflight",
                "preflight": True,
                "model_requested": model,
                "status": "error",
                "error_type": type(exc).__name__,
                "error": str(exc),
                "usage": {},
                "cost_usd": None,
                "cost_estimate_status": "unknown_response_not_received",
            }
            append_model_call(run_dir, failure)
            commit_all(run_dir, f"{slugify(purpose)} preflight failed")
        raise _friendly_api_failure(exc, purpose) from exc
    record = _api_record(
        response,
        model=model,
        purpose=purpose,
        evidence_surface="quota_preflight",
        elapsed_seconds=time.perf_counter() - started,
        preflight=True,
    )
    reply = str(getattr(response, "output_text", "") or "").strip()
    if getattr(response, "status", None) != "completed" or reply.upper() != "OK":
        if run_dir is not None:
            append_model_call(run_dir, record)
            commit_all(run_dir, f"{slugify(purpose)} preflight incomplete")
        raise WaraError(
            f"API quota preflight for {purpose} returned status "
            f"{getattr(response, 'status', None)!r} and no exact OK; no review "
            "call or downstream stage was started."
        )
    return record


def validate_startup_preflight_budget(
    record: dict[str, Any], runtime_settings: dict[str, Any]
) -> None:
    cost = record.get("cost_usd")
    cap = validated_review_cap(runtime_settings["max_review_usd_per_run"])
    if not isinstance(cost, (int, float)):
        raise WaraError(
            f"No token-price table is configured for {record.get('model_requested')!r}; "
            "cannot enforce max_review_usd_per_run, so no run directory was created."
        )
    if float(cost) > cap:
        raise WaraError(
            f"Startup quota probe cost ${float(cost):.4f} exceeds the configured "
            f"review budget ${cap:.2f}; no run directory was created."
        )


def invoke_text_reviewer(
    run_dir: Path,
    *,
    purpose: str,
    instructions: str,
    user_text: str,
    reasoning_effort: str,
    max_output_tokens: int = 32_000,
    web_search: bool = False,
    evidence_surface: str = "plain_text",
    _output_retry_attempt: int = 0,
    _retry_of_response_id: str | None = None,
) -> tuple[str, dict[str, Any]]:
    """Run one budgeted review call, with a fresh live preflight immediately before it."""

    preserved = consume_preserved_paid_response(run_dir, purpose)
    if preserved is not None:
        if preserved[1].get("preserved_response_over_budget"):
            enforce_review_budget(run_dir, purpose)
        log_stage(run_dir, "review", f"reused preserved paid response for {purpose}")
        return preserved
    enforce_format_retry_limit(run_dir, purpose)
    enforce_review_budget(run_dir, purpose)
    log_stage(run_dir, "preflight", f"quota probe before {purpose}")
    expected_model = str(load_ledger(run_dir)["settings"]["review_model"])
    preflight = api_quota_preflight(
        purpose, expected_model=expected_model, run_dir=run_dir
    )
    append_model_call(run_dir, preflight)
    commit_all(run_dir, f"{slugify(purpose)} preflight")
    enforce_review_budget(run_dir, purpose)

    client, model = _review_runtime()
    if model != expected_model:
        raise WaraError("OPENAI_MODEL changed between preflight and review call")
    kwargs: dict[str, Any] = {
        "model": model,
        "instructions": instructions,
        "input": user_text,
        "reasoning": {"effort": reasoning_effort},
        "max_output_tokens": max_output_tokens,
        "truncation": "disabled",
        "store": False,
    }
    if web_search:
        kwargs["tools"] = [{"type": "web_search"}]
    log_stage(run_dir, "review", f"{purpose} started")
    started = time.perf_counter()
    try:
        response = client.responses.create(**kwargs)
    except Exception as exc:
        failure = {
            "timestamp_utc": utc_now(),
            "purpose": purpose,
            "evidence_surface": evidence_surface,
            "preflight": False,
            "model_requested": model,
            "status": "error",
            "error_type": type(exc).__name__,
            "error": str(exc),
            "usage": {},
            "cost_usd": None,
            "cost_estimate_status": "unknown_response_not_received",
        }
        append_model_call(run_dir, failure)
        commit_all(run_dir, f"{slugify(purpose)} failed")
        raise _friendly_api_failure(exc, purpose) from exc
    record = _api_record(
        response,
        model=model,
        purpose=purpose,
        evidence_surface=evidence_surface,
        elapsed_seconds=time.perf_counter() - started,
        preflight=False,
    )
    record["max_output_tokens"] = max_output_tokens
    record["reasoning_effort"] = reasoning_effort
    record["output_retry_attempt"] = _output_retry_attempt
    if _retry_of_response_id is not None:
        record["retry_of_response_id"] = _retry_of_response_id
    append_model_call(run_dir, record)
    exceeded = note_review_budget_after_call(run_dir)
    reply = str(getattr(response, "output_text", "") or "").strip()
    if getattr(response, "status", None) != "completed" or not reply:
        log_stage(run_dir, "review", f"{purpose} incomplete; usage preserved")
        commit_all(run_dir, f"{slugify(purpose)} incomplete")
        from tools import review as review_tool

        if _output_retry_attempt == 0 and review_tool.output_limit_incomplete(record):
            enforce_review_budget(run_dir, purpose)
            log_stage(run_dir, "review", f"{purpose} output-limit retry 1/1 at 128000 tokens")
            return invoke_text_reviewer(
                run_dir, purpose=purpose, instructions=instructions, user_text=user_text,
                reasoning_effort=reasoning_effort,
                max_output_tokens=review_tool.MAX_REVIEW_OUTPUT_TOKENS,
                web_search=web_search, evidence_surface=evidence_surface,
                _output_retry_attempt=1, _retry_of_response_id=record.get("response_id"),
            )
        raise WaraError(f"{purpose} returned an incomplete or empty response")
    output_path = preserve_paid_response(
        run_dir,
        purpose,
        reply,
        record,
        over_budget=exceeded,
    )
    if exceeded:
        raise WaraError(
            f"Review budget exceeded during {purpose}; the paid response was "
            f"preserved at {output_path.relative_to(run_dir)} and the workflow "
            "remains pending. Raise the cap explicitly before resuming."
        )
    log_stage(
        run_dir,
        "review",
        f"{purpose} completed; estimated cost ${float(record.get('cost_usd') or 0):.4f}",
    )
    return reply, record


def _review_pricing(review_tool: Any, model: str) -> Any:
    values = MODEL_TOKEN_PRICES.get(model, (0.0, 0.0, 0.0))
    return review_tool.ReviewPricing(
        input_per_million=values[0],
        cached_input_per_million=values[1],
        output_per_million=values[2],
    )


def invoke_paper_review(
    run_dir: Path, kind: str, *, purpose_override: str | None = None,
    audit_content: list[dict[str, str]] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Call one production paper reviewer on its contract-defined evidence surface."""

    if kind not in {"loop", "code_audit", "terminal", "colleague"}:
        raise WaraError(f"Unknown paper review kind: {kind}")
    purpose = purpose_override or kind.replace("_", " ")
    preserved = consume_preserved_paid_response(run_dir, purpose)
    if preserved is not None:
        if preserved[1].get("preserved_response_over_budget"):
            enforce_review_budget(run_dir, purpose)
        log_stage(run_dir, "review", f"reused preserved paid response for {purpose}")
        return preserved
    enforce_format_retry_limit(run_dir, purpose)
    from tools import review as review_tool

    # New runs freeze these settings at provision time. Legacy pending runs
    # adopt only the new output-limit keys, never other changed config values.
    ledger = load_ledger(run_dir)
    defaults = load_config().get("defaults", {})
    limit_values = {**defaults, **ledger["settings"]}
    try:
        limits = review_tool.output_token_limits(limit_values)
    except ValueError as exc:
        raise WaraError(str(exc)) from exc
    missing_limits = {key: value for key, value in limits.items() if key not in ledger["settings"]}
    if missing_limits:
        ledger["settings"].update(missing_limits)
        atomic_json(run_dir / "ledger.json", ledger)
        commit_all(run_dir, "review output limits configured")
    enforce_review_budget(run_dir, purpose)
    log_stage(run_dir, "preflight", f"quota probe before {purpose}")
    expected_model = str(load_ledger(run_dir)["settings"]["review_model"])
    preflight = api_quota_preflight(
        purpose, expected_model=expected_model, run_dir=run_dir
    )
    append_model_call(run_dir, preflight)
    commit_all(run_dir, f"{kind} preflight")
    enforce_review_budget(run_dir, purpose)

    client, model = _review_runtime()
    if model != expected_model:
        raise WaraError("OPENAI_MODEL changed between preflight and review call")
    ledger = load_ledger(run_dir)
    settings = ledger["settings"]
    common = {
        "model": model,
        "max_output_tokens": limits[
            "terminal_max_output_tokens" if kind == "terminal" else "in_loop_max_output_tokens"
        ],
        "pricing": _review_pricing(review_tool, model),
    }
    audit_measurement: dict[str, Any] = {}
    if kind == "loop":
        effort = str(settings["reasoning_effort_in_loop"])
        runner = review_tool.run_loop_referee
        common["render_dpi"] = int(settings["render_dpi"])
        evidence_surface = "flattened_tex_plus_result_figures"
    elif kind == "terminal":
        effort = str(settings["reasoning_effort_terminal"])
        runner = review_tool.run_terminal_review
        common["render_dpi"] = int(settings["render_dpi"])
        evidence_surface = "flattened_tex_plus_result_figures"
    elif kind == "colleague":
        effort = "medium"
        runner = review_tool.run_colleague_check
        common["render_dpi"] = int(settings["render_dpi"])
        evidence_surface = "phase_a_analysis_result_figures_compact_results_skeleton"
    else:
        effort = str(settings["reasoning_effort_audit"])
        runner = review_tool.run_code_audit
        evidence_surface = "sim_sources_system_model_compact_results_json"
        # Build once; confirmation/output retries measure the exact same frozen
        # blocks. No new trimming, guard, or prompt is introduced here.
        def before_audit_request(attempt: int) -> None:
            fresh = load_ledger(run_dir)
            calls = fresh.setdefault("audit_input_measurements", [])
            audit_measurement.update(
                input_measurement_id=len(calls) + 1,
                input_measurements=review_tool.audit_input_measurements(common["user_content"]),
            )
            calls.append({**audit_measurement, "timestamp_utc": utc_now(), "purpose": purpose,
                          "model_requested": model, "reasoning_effort": effort,
                          "output_retry_attempt": attempt, "status": "request_pending"})
            atomic_json(run_dir / "ledger.json", fresh)
            commit_all(run_dir, "code audit input measurement")
        common["on_request"] = before_audit_request

    def attach_audit_measurement(record: dict[str, Any]) -> None:
        if audit_measurement:
            record.update(audit_measurement)
            fresh = load_ledger(run_dir)
            fresh["audit_input_measurements"][audit_measurement["input_measurement_id"] - 1].update(record)
            atomic_json(run_dir / "ledger.json", fresh)

    def record_response_error(record: dict[str, Any], retry: bool) -> None:
        record = {**record, "purpose": purpose, "evidence_surface": evidence_surface, "preflight": False}
        record["cost_usd"] = estimate_call_cost(record)
        attach_audit_measurement(record)
        append_model_call(run_dir, record)
        note_review_budget_after_call(run_dir)
        commit_all(run_dir, f"{kind} incomplete")
        if retry:
            enforce_review_budget(run_dir, purpose)
            log_stage(run_dir, "review", f"{purpose} output-limit retry 1/1 at 128000 tokens")
            preflight = api_quota_preflight(purpose, expected_model=model, run_dir=run_dir)
            append_model_call(run_dir, preflight)
            commit_all(run_dir, f"{kind} retry preflight")
            enforce_review_budget(run_dir, purpose)

    log_stage(run_dir, "review", f"{purpose} started")
    try:
        if kind == "code_audit":
            common["user_content"] = (audit_content if audit_content is not None
                                      else review_tool.build_code_audit_request(run_dir))
        outcome = runner(
            client,
            run_dir,
            reasoning_effort=effort,
            on_response_error=record_response_error,
            **common,
        )
    except review_tool.ReviewResponseError as exc:
        if not exc.accounting_recorded:
            for record in exc.attempt_records:
                record_response_error(record, False)
        raise WaraError(f"{purpose} returned no usable text; usage was recorded") from exc
    except SystemExit as exc:
        failure = {
            "timestamp_utc": utc_now(),
            "purpose": purpose,
            "evidence_surface": evidence_surface,
            "preflight": False,
            "model_requested": model,
            "status": "evidence_error",
            "error_type": "SystemExit",
            "error": str(exc),
            "usage": {},
            "cost_usd": 0.0,
        }
        append_model_call(run_dir, failure)
        commit_all(run_dir, f"{kind} evidence failed")
        raise WaraError(f"Cannot build the {purpose} evidence surface: {exc}") from exc
    except review_tool.ReviewPackageError as exc:
        failure = {
            "timestamp_utc": utc_now(),
            "purpose": purpose,
            "evidence_surface": evidence_surface,
            "preflight": False,
            "model_requested": model,
            "status": "evidence_error",
            "error_type": type(exc).__name__,
            "error": str(exc),
            "usage": {},
            "cost_usd": 0.0,
            "cost_estimate_status": "no_review_call_started",
        }
        append_model_call(run_dir, failure)
        commit_all(run_dir, f"{kind} evidence failed")
        raise WaraError(f"Cannot build the {purpose} evidence surface: {exc}") from exc
    except WaraError:
        # A retry callback may stop at the budget/preflight checkpoint. It has
        # already recorded what happened; do not invent an unknown paid call.
        raise
    except (Exception, KeyboardInterrupt) as exc:
        failure = {
            "timestamp_utc": utc_now(),
            "purpose": purpose,
            "evidence_surface": evidence_surface,
            "preflight": False,
            "model_requested": model,
            "status": "error",
            "error_type": type(exc).__name__,
            "error": str(exc),
            "usage": {},
            "cost_usd": None,
            "cost_estimate_status": "unknown_response_not_received",
        }
        attach_audit_measurement(failure)
        append_model_call(run_dir, failure)
        commit_all(run_dir, f"{kind} failed")
        raise _friendly_api_failure(exc, purpose) from exc
    record = dict(outcome.usage_record)
    record.update(
        {
            "purpose": purpose,
            "evidence_surface": evidence_surface,
            "preflight": False,
        }
    )
    record["cost_usd"] = estimate_call_cost(record)
    attach_audit_measurement(record)
    append_model_call(run_dir, record)
    exceeded = note_review_budget_after_call(run_dir)
    output_path = preserve_paid_response(
        run_dir,
        purpose,
        outcome.text,
        record,
        over_budget=exceeded,
    )
    if exceeded:
        raise WaraError(
            f"Review budget exceeded during {purpose}; the paid response was "
            f"preserved at {output_path.relative_to(run_dir)} and the workflow "
            "remains pending. Raise the cap explicitly before resuming."
        )
    log_stage(
        run_dir,
        "review",
        f"{purpose} completed; estimated cost ${float(record.get('cost_usd') or 0):.4f}",
    )
    return outcome.text, record


def usage_from_jsonl(output: str) -> dict[str, Any]:
    best: dict[str, Any] = {}

    def visit(value: Any) -> None:
        nonlocal best
        if isinstance(value, dict):
            if any(
                key in value
                for key in (
                    "input_tokens",
                    "output_tokens",
                    "input_token_count",
                    "output_token_count",
                    "cost_usd",
                )
            ):
                best = value
            for nested in value.values():
                visit(nested)
        elif isinstance(value, list):
            for nested in value:
                visit(nested)

    for line in output.splitlines():
        try:
            visit(json.loads(line))
        except json.JSONDecodeError:
            continue
    return normalized_usage(best)


def _path_fingerprint(path: Path) -> str | None:
    if path.is_symlink():
        return "symlink:" + os.readlink(path)
    if not path.exists():
        return None
    stat = path.stat()
    if path.is_dir():
        return f"directory:{stat.st_mode}:{stat.st_ino}:{stat.st_nlink}"
    return (
        f"file:{stat.st_mode}:{stat.st_ino}:{stat.st_nlink}:"
        f"{file_hash(path)}"
    )


def _launch_log_identity(path: Path) -> dict[str, Any]:
    """Capture immutable identity and prefix data while allowing appends."""

    metadata = path.lstat()
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
        raise WaraError(f"launch.log is not a single-link regular file: {path}")
    size = metadata.st_size
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        remaining = size
        while remaining:
            chunk = stream.read(min(1024 * 1024, remaining))
            if not chunk:
                break
            digest.update(chunk)
            remaining -= len(chunk)
    return {
        "device": metadata.st_dev,
        "inode": metadata.st_ino,
        "size": size,
        "prefix_sha256": digest.hexdigest(),
    }


def _launch_log_identity_matches(path: Path, expected: dict[str, Any]) -> bool:
    try:
        metadata = path.lstat()
    except OSError:
        return False
    if (
        not stat.S_ISREG(metadata.st_mode)
        or metadata.st_nlink != 1
        or metadata.st_dev != expected["device"]
        or metadata.st_ino != expected["inode"]
        or metadata.st_size < expected["size"]
    ):
        return False
    digest = hashlib.sha256()
    try:
        with path.open("rb") as stream:
            remaining = int(expected["size"])
            while remaining:
                chunk = stream.read(min(1024 * 1024, remaining))
                if not chunk:
                    return False
                digest.update(chunk)
                remaining -= len(chunk)
    except OSError:
        return False
    return digest.hexdigest() == expected["prefix_sha256"]


def executor_guard_snapshot(
    run_dir: Path, ledger: dict[str, Any]
) -> dict[str, Any]:
    """Snapshot executor-inaccessible control-plane and frozen artifacts."""

    verify_frozen_exemplars(run_dir, ledger)
    relative_paths = {
        Path(".env"),
        Path(".gitignore"),
        Path("ledger.json"),
    }
    protected_trees: list[Path] = [Path(".git"), Path("evaluation")]
    evaluation_root = run_dir / "evaluation"
    if evaluation_root.is_dir():
        relative_paths.update(path.relative_to(run_dir) for path in evaluation_root.rglob("*"))
    if ledger.get("run_type") == "paper":
        for name, digest in ledger.get("reused_evidence", {}).items():
            evidence_path = run_dir / name
            if not evidence_path.is_file() or file_hash(evidence_path) != digest:
                raise WaraError(f"Reused scientific evidence changed: {name}")
        relative_paths.update(Path(name) for name in ledger.get("reused_evidence", {}))
        relative_paths.update(
            {
                Path("AGENTS.md"),
                Path("STYLE.md"),
                Path("TASK.md"),
                Path("skeleton.pdf"),
                Path("REVIEW.md"),
                Path("LOOP_REFEREE.md"),
                Path("CODE_AUDIT.md"),
                Path("TERMINAL_REVIEW.md"),
                Path("gate_report.md"),
                Path("COLLEAGUE.md"),
                Path("EVIDENCE.md"),
                Path("verdict.json"),
                Path("evidence_report.md"),
                Path("evidence_gate_report.md"),
            }
        )
        from tools.review import first_results_commit
        if first_results_commit(run_dir) is not None:
            relative_paths.add(Path("sim/protocol.json"))
        exemplar_root = run_dir / "exemplars"
        if exemplar_root.is_dir():
            protected_trees.append(Path("exemplars"))
            relative_paths.update(
                path.relative_to(run_dir) for path in exemplar_root.rglob("*")
            )
        review_root = run_dir / "review"
        if review_root.is_dir():
            protected_trees.append(Path("review"))
            relative_paths.update(
                path.relative_to(run_dir) for path in review_root.rglob("*")
            )
    else:
        relative_paths.update(
            {
                Path("SURVEY_TASK.md"),
                Path("SKELETON_SPEC.md"),
                Path("SKELETON_REVIEW.md"),
                Path("SHARED_LIBRARY.md"),
                Path("library/baseline.jsonl"),
                Path("exemplars"),
            }
        )
        exemplar_root = run_dir / "exemplars"
        protected_trees.append(Path("exemplars"))
        if exemplar_root.is_dir():
            relative_paths.update(
                path.relative_to(run_dir) for path in exemplar_root.rglob("*")
            )
        survey_review_root = run_dir / "survey_review"
        if survey_review_root.is_dir():
            protected_trees.append(Path("survey_review"))
            relative_paths.update(
                path.relative_to(run_dir) for path in survey_review_root.rglob("*")
            )

    git_dir = run_dir / ".git"
    if git_dir.is_dir():
        relative_paths.add(Path(".git"))
        relative_paths.update(
            path.relative_to(run_dir) for path in git_dir.rglob("*")
        )
        # `git status` may refresh unstaged stat data in the index. Membership
        # is still protected by the tree manifest, while staged content is
        # checked explicitly with `git diff --cached --quiet` below.
        relative_paths.discard(Path(".git/index"))
    fingerprints = {
        path.as_posix(): _path_fingerprint(run_dir / path)
        for path in sorted(relative_paths, key=lambda item: item.as_posix())
    }
    return {
        "paths": fingerprints,
        "gitignore_required_lines": provisioned_gitignore_lines(run_dir),
        "head": git_head(run_dir),
        "launch_log": _launch_log_identity(launch_log_path(run_dir)),
        "trees": {
            tree.as_posix(): sorted(
                [tree.as_posix()]
                + [
                    path.relative_to(run_dir).as_posix()
                    for path in (run_dir / tree).rglob("*")
                ]
            )
            for tree in protected_trees
        },
    }


def provisioned_gitignore_lines(run_dir: Path) -> list[str]:
    """Use this run's frozen rules, not defaults added for future runs."""

    roots = git(run_dir, "rev-list", "--max-parents=0", "HEAD").splitlines()
    if len(roots) != 1:
        raise WaraError("Cannot identify the run's unique provisioning commit")
    return git(run_dir, "show", f"{roots[0]}:.gitignore").splitlines()


def _gitignore_has_required_lines(
    path: Path, required_lines: list[str] | None = None
) -> bool:
    """Keep every provisioning ignore rule; allow executor scratch additions."""

    try:
        metadata = path.lstat()
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            return False
        actual_lines = set(path.read_text(encoding="utf-8-sig").splitlines())
    except (OSError, UnicodeError):
        return False
    if required_lines is None:
        required_lines = provisioned_gitignore_lines(path.parent)
    return set(required_lines).issubset(actual_lines)


def verify_executor_guard(run_dir: Path, snapshot: dict[str, Any]) -> None:
    changed = [
        relative
        for relative, expected in snapshot["paths"].items()
        if (
            not _gitignore_has_required_lines(
                run_dir / relative, snapshot.get("gitignore_required_lines")
            )
            if relative == ".gitignore"
            else _path_fingerprint(run_dir / relative) != expected
        )
    ]
    for tree, expected_paths in snapshot.get("trees", {}).items():
        tree_path = run_dir / tree
        actual_paths = sorted(
            [tree]
            + [path.relative_to(run_dir).as_posix() for path in tree_path.rglob("*")]
        )
        if actual_paths != expected_paths:
            changed.append(f"{tree}/ (path set changed)")
    if not _launch_log_identity_matches(
        launch_log_path(run_dir), snapshot["launch_log"]
    ):
        changed.append("launch.log (identity or pre-executor prefix changed)")
    # Only invoke Git after confirming its config, refs, hooks, and index match.
    if changed:
        raise WaraError(
            "Executor modified protected control/contract paths; changes were "
            "not committed:\n" + "\n".join(changed)
        )
    if git_head(run_dir) != snapshot["head"]:
        raise WaraError("Executor changed the run Git HEAD; refusing the result")
    # `git diff --quiet` intentionally prints nothing, so inspect its exit code
    # directly; a staged executor change must not be silently absorbed.
    cached_check = run_process(
        ["git", "-c", GIT_HOOKS_CONFIG, "diff", "--cached", "--quiet"],
        cwd=run_dir,
    )
    if cached_check.returncode != 0:
        raise WaraError("Executor staged Git changes; refusing the result")
    fsck = run_process(
        ["git", "-c", GIT_HOOKS_CONFIG, "fsck", "--no-dangling"],
        cwd=run_dir,
    )
    if fsck.returncode != 0:
        raise WaraError("Executor left the run Git repository inconsistent")


def _format_executor_command(
    template: list[str],
    run_dir: Path,
    message: str,
    network: bool,
    add_shared_library: bool,
) -> list[str]:
    replacements = {
        "run_dir": str(run_dir),
        "shared_library": str(LIBRARY_DIR.resolve()),
        "network": "true" if network else "false",
        "search_flag": "--search" if network else "",
        "add_dir_flag": "--add-dir" if add_shared_library else "",
        "shared_library_arg": str(LIBRARY_DIR.resolve()) if add_shared_library else "",
        "message": message,
    }
    command: list[str] = []
    for raw_arg in template:
        arg = str(raw_arg).format(**replacements)
        if arg:
            command.append(arg)
    return command


def executor_read_sandbox_command(command: list[str], run_dir: Path) -> list[str]:
    """Deny executor reads from the WARA repository except its own run."""

    if os.name == "nt":
        if (run_dir / "evaluation").exists() or load_ledger(run_dir).get("evaluation"):
            raise WaraError("Executor evaluation-read isolation requires macOS Seatbelt; refusing on this host")
        # Codex CLI applies its native Windows sandbox from the explicit
        # ``-s workspace-write`` option in config.toml.  There is no
        # sandbox-exec wrapper on Windows, so reject non-Codex executors here
        # instead of silently launching them without an OS boundary.
        executable = Path(command[0]).name.lower()
        if not executable.startswith("codex") or "exec" not in command:
            raise WaraError(
                "The Windows runtime supports real execution through Codex CLI only"
            )
        if "-s" not in command and "--sandbox" not in command:
            raise WaraError("Codex CLI must be launched with an explicit sandbox")
        return command

    sandbox = shutil.which("sandbox-exec")
    if sys.platform != "darwin" or sandbox is None:
        raise WaraError(
            "A macOS sandbox-exec read boundary is required before launching "
            "an executor; refusing to expose repository credentials."
        )
    root_literal = json.dumps(str(ROOT.resolve()))
    run_literal = json.dumps(str(run_dir.resolve()))
    ledger_temporary_pattern = json.dumps(re.escape(str(run_dir.resolve())) + r"/\.?ledger\.json\..*$")
    profile = (
        "(version 1)\n"
        "(allow default)\n"
        f"(deny file-read-data (subpath {root_literal}))\n"
        f"(allow file-read-data (subpath {run_literal}))\n"
        f"(deny file-write* (subpath {root_literal}))\n"
        f"(allow file-write* (subpath {run_literal}))\n"
        # Evaluation never feeds back, including through ledger or Git objects.
        f"(deny file-read-data (literal {json.dumps(str(run_dir.resolve() / 'ledger.json'))}))\n"
        f"(deny file-read-data (regex {ledger_temporary_pattern}))\n"
        f"(deny file-read-data (subpath {json.dumps(str(run_dir.resolve() / 'evaluation'))}))\n"
        f"(deny file-read-data (subpath {json.dumps(str(run_dir.resolve() / '.git'))}))\n"
        f"(deny file-write* (subpath {json.dumps(str(run_dir.resolve() / 'evaluation'))}))\n"
    )
    return [sandbox, "-p", profile, *command]


def _stub_paper_source() -> str:
    return r"""\documentclass[conference]{IEEEtran}
\input{results.tex}
\title{Offline Orchestrator Validation}
\author{\IEEEauthorblockN{WARA Smoke Executor}}
\begin{document}
\maketitle
\begin{abstract}
This manuscript is a deterministic fixture used to validate the local orchestration path. It contains no scientific claim and makes no external request. The compiled artifact supports mechanical inspection of the build and result provenance stages.
\end{abstract}
\section{Introduction}
This fixture exercises paper provisioning, compilation, review control, and revision tracking. Its deliberately plain construction keeps the validation outcome independent of a research topic.
\clearpage
\section{System Model}
The fixture consists of a static source file and a generated result macro. The generator reads the structured result record before producing the macro file.
\clearpage
\section{Problem Formulation}
The validation objective is successful traversal of the orchestrator state machine. All evidence is local to the smoke run.
\clearpage
\section{Proposed Solution}
The harness provisions an isolated repository and delegates content creation to the stub executor. Subsequent stages consume the resulting artifacts without inventing paper content.
\clearpage
\section{Simulation Results}
The setup uses a deterministic local fixture. The recorded validation metric is \SmokeMetric, and the generated macro traces it to the structured result file.
\clearpage
\section{Conclusion}
The offline fixture completed the requested mechanical path. Its artifacts permit direct inspection of build, review, revision, and repository state.
The document is prepared using the standard \LaTeX{} document model~\cite{lamport1994latex}.
\bibliographystyle{IEEEtran}
\bibliography{refs}
\end{document}
"""


def _stub_executor(run_dir: Path, message: str) -> dict[str, Any]:
    started_at = utc_now()
    started = time.perf_counter()
    if not (run_dir / "main.tex").exists():
        (run_dir / "sim").mkdir(exist_ok=True)
        (run_dir / "main.tex").write_text(_stub_paper_source(), encoding="utf-8")
        (run_dir / "refs.bib").write_text(
            """@book{lamport1994latex,
  author = {Leslie Lamport},
  title = {LaTeX: A Document Preparation System},
  edition = {2},
  publisher = {Addison-Wesley},
  year = {1994}
}
""",
            encoding="utf-8",
        )
        if not (run_dir / "results.json").exists():
            from tools.smoke_evidence import results
            record = load_ledger(run_dir)["registrations"][-1]
            atomic_json(run_dir / "results.json", results(run_dir, record["commit_hash"]))
        generator = r'''#!/usr/bin/env python3
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1]
values = json.loads((root / "results.json").read_text(encoding="utf-8-sig"))
rendered = (
    "% Generated by sim/generate.py from results.json; do not edit.\n"
    "\\newcommand{\\SmokeMetric}{"
    + format(values["smoke_metric"], ".3f")
    + "}\n"
)
(root / "results.tex").write_text(rendered, encoding="utf-8")
'''
        script_path = run_dir / "sim" / "generate.py"
        if not script_path.exists():
            script_path.write_text(generator, encoding="utf-8")
        if sys.platform == "linux":
            from tools.evidence import EvidenceError
            from tools.smoke_evidence import render_linux
            try:
                render_linux(run_dir, plot=message == PHASE_A_MESSAGE)
            except EvidenceError as exc:
                raise WaraError(f"Smoke result generator failed: {exc}") from exc
        else:
            completed = run_process([sys.executable, str(script_path)], cwd=run_dir)
            if completed.returncode != 0:
                raise WaraError(f"Smoke result generator failed: {completed.stderr}")
        (run_dir / "STATUS.md").write_text(
            "# STATUS\n\nOffline smoke artifacts generated.\n",
            encoding="utf-8",
        )
        if message == PHASE_A_MESSAGE:
            import base64
            (run_dir / "main.tex").unlink()
            (run_dir / "refs.bib").unlink()
            (run_dir / "ANALYSIS.md").write_text(
                "# Analysis\nOffline pipeline validation.\n", encoding="utf-8"
            )
            (run_dir / "figures").mkdir(exist_ok=True)
            if sys.platform == "linux":
                figure = "figures/stub.pdf"
            else:
                figure = "figures/stub.png"
                (run_dir / figure).write_bytes(base64.b64decode(
                    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jA1sAAAAASUVORK5CYII="))
            (run_dir / "phase_a_figures.json").write_text(
                json.dumps([figure]) + "\n", encoding="utf-8"
            )
            (run_dir / "PHASE_A_DONE").write_text(
                "PHASE_A_DONE\n", encoding="utf-8"
            )
        if message in {PHASE_A_MESSAGE, PHASE_B_MESSAGE}:
            with (run_dir / "STATUS.md").open("a", encoding="utf-8") as stream:
                stream.write("\n## Falsification protocol\nOffline stub protocol.\n")
                if message == PHASE_B_MESSAGE:
                    stream.write("\n## Colleague response\n")
                    for number in (1, 2, 3):
                        stream.write(f"\n### Question {number}\nRetained the offline fixture; no new Phase A cycle.\n")
    else:
        if message not in {REVISION_MESSAGE, GATE_FIX_MESSAGE}:
            raise WaraError(f"Stub executor received an unexpected message: {message!r}")
        label = "review revision" if message == REVISION_MESSAGE else "gate repair"
        with (run_dir / "STATUS.md").open("a", encoding="utf-8") as stream:
            stream.write(f"\nStub executor completed {label}.\n")

    return {
        "started_at": started_at,
        "finished_at": utc_now(),
        "wall_time_seconds": round(time.perf_counter() - started, 3),
        "usage": dict(NULL_USAGE),
        "backend": "stub",
    }


def executor_identity(executor: str | None, command: list[str]) -> dict[str, Any]:
    """Record explicit CLI choices, not guessed defaults or reviewer settings."""
    model = effort = None
    # Codex global options precede `exec`; do not parse prompt text as flags.
    options = command[:command.index("exec")] if "exec" in command else command
    for index, arg in enumerate(options):
        if arg in {"-m", "--model"} and index + 1 < len(options):
            model = options[index + 1]
        elif arg.startswith("--model="):
            model = arg.split("=", 1)[1]
        if executor == "codex":
            value = None
            if arg in {"-c", "--config"} and index + 1 < len(options):
                value = options[index + 1]
            elif arg.startswith("--config="):
                value = arg.split("=", 1)[1]
            if value is not None:
                key, _, raw = value.partition("=")
                if key.strip() == "model_reasoning_effort":
                    effort = raw.strip().strip('\"\'')
    return {"executor_model": model, "executor_reasoning_effort": effort}


def configured_executor_identity(executor: str | None) -> dict[str, Any]:
    if executor in {None, "stub"}:
        return executor_identity(executor, [])
    if executor == "codex" and sys.platform == "linux":
        from config_loader import load_codex_config, load_sandbox_config
        return executor_identity(executor, load_codex_config().build_command(load_sandbox_config().guest_workspace))
    config = load_config()
    return executor_identity(executor, config["executors"][executor]["command"])


def configured_executor_phase_efforts(executor: str | None) -> dict[str, str]:
    """Freeze explicit phase settings only for newly provisioned paper runs."""
    if executor != "codex":
        return {}
    if sys.platform == "linux":
        from config_loader import load_codex_config
        effort = load_codex_config().reasoning_effort
        if effort is not None:
            return {"phase_a": effort, "phase_b": effort}
    adapter = load_config()["executors"][executor]
    efforts = {}
    for phase in ("phase_a", "phase_b"):
        key = f"reasoning_effort_{phase}"
        if key not in adapter:
            continue
        value = adapter[key]
        if not isinstance(value, str) or value not in {"low", "medium", "high", "xhigh", "max"}:
            raise WaraError(f"Executor {key} must be a supported reasoning effort")
        efforts[phase] = value
    return efforts


def executor_phase_command(command: list[str], ledger: dict[str, Any]) -> list[str]:
    """Apply the frozen initial-phase override; never reinterpret a legacy run."""
    phase = {"phase_a_pending": "phase_a", "phase_b_pending": "phase_b"}.get(
        ledger.get("initial_stage"))
    effort = ledger.get("executor_reasoning_effort_by_phase", {}).get(phase)
    if effort is None:
        return command
    if ledger["settings"]["executor"] != "codex" or "exec" not in command:
        raise WaraError("Phase reasoning overrides require a Codex exec command")
    if effort not in {"low", "medium", "high", "xhigh", "max"}:
        raise WaraError("Invalid frozen executor phase reasoning effort")
    split = command.index("exec")
    options, index = [], 0
    # Replace only the global effort setting, preserving every unrelated flag
    # and every exec argument (including prompt text that looks like a flag).
    while index < split:
        arg = command[index]
        if arg in {"-c", "--config"} and index + 1 < split:
            if command[index + 1].partition("=")[0].strip() == "model_reasoning_effort":
                index += 2
                continue
        elif arg.startswith("--config="):
            if arg.split("=", 1)[1].partition("=")[0].strip() == "model_reasoning_effort":
                index += 1
                continue
        options.append(arg)
        index += 1
    return options + ["-c", f"model_reasoning_effort={json.dumps(effort)}"] + command[split:]


def executor_failure(completed: subprocess.CompletedProcess[str]) -> tuple[str, str]:
    """Classify CLI errors, never nested tool output or generated paper text."""
    messages: list[str] = []
    plain: list[str] = []
    for output in (completed.stdout, completed.stderr):
        for line in (output or "").splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                plain.append(line)
                continue
            if not isinstance(event, dict):
                continue
            if event.get("type") == "error":
                messages.append(str(event.get("message", "")))
            elif event.get("type") == "turn.failed":
                error = event.get("error", {})
                messages.append(str(error.get("message", "")) if isinstance(error, dict) else str(error))
    detail = "\n".join(messages or plain)[-4000:].strip()
    lowered = detail.lower()
    categories = (
        ("sandbox", ("sandbox_apply", "sandbox-exec", "seatbelt", "sandbox initialization")),
        ("authentication", ("unauthorized", "authentication", "invalid api key", "not logged in", "401")),
        ("quota", ("insufficient_quota", "usage limit", "quota exceeded", "credit balance")),
        ("capacity", ("at capacity", "capacity_exceeded", "model capacity", "overloaded")),
        ("rate_limit", ("rate limit", "rate_limit", "429")),
        ("network", ("connection reset", "connection refused", "connection error", "network error", "timed out", "failed to connect", "dns")),
    )
    for category, markers in categories:
        if any(marker in lowered for marker in markers):
            return category, detail
    return "unknown", detail or "No top-level CLI error detail was returned; inspect launch.log."


def executor_failure_hint(executor: str, category: str) -> str:
    if category == "authentication":
        if executor == "codex" and sys.platform == "linux":
            return "Check sbx authentication for OpenAI and the model service network policy."
        return (
            "Run `codex login status` and then `codex login` if needed."
            if executor == "codex"
            else "Check Claude Code authentication."
        )
    return {
        "capacity": "The selected model is at capacity; bounded retries are exhausted. Wait for capacity before resuming; no model was switched automatically.",
        "quota": "Check the executor account's usage/credit limit before resuming; reviewer API balance is separate.",
        "rate_limit": "The executor was rate-limited; wait for the indicated reset before resuming.",
        "network": "Check executor network connectivity before resuming.",
        "sandbox": "Sandbox initialization failed; inspect the sandbox error before resuming. No sandbox bypass was attempted.",
        "unknown": "Inspect the executor error in launch.log before resuming; authentication failure has not been established.",
    }.get(category, "Inspect the executor error in launch.log before resuming.")


def verify_executor_return(run_dir: Path, guard: dict[str, Any]) -> bool:
    """Defer only protocol edits to the controller's bounded disclosure repair."""
    name = "sim/protocol.json"
    changed = name in guard["paths"] and _path_fingerprint(run_dir / name) != guard["paths"][name]
    if changed:
        guard = {**guard, "paths": {k: v for k, v in guard["paths"].items() if k != name}}
    verify_executor_guard(run_dir, guard)
    return changed


def reject_protocol_edit(run_dir: Path, execution: dict[str, Any]) -> dict[str, Any]:
    """Restore only HEAD's registration, without staging any executor artifacts."""
    ledger = load_ledger(run_dir)
    number = int(ledger.get("next_round", 0))
    events = ledger.setdefault("protocol_edit_rejected", [])
    repeated = any(e["round"] == number for e in events)
    path = run_dir / "sim/protocol.json"
    require_contained_path(run_dir, path.parent, directory=True)
    if path.exists() or path.is_symlink():
        require_contained_path(run_dir, path)
    if path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
        raise WaraError("Framework problem: registration record is not a single-link regular file")
    root = run_dir / "review/protocol_edits"
    root.mkdir(parents=True, exist_ok=True)
    diff_path = root / f"round_{number}{'_second' if repeated else ''}.diff"
    if diff_path.exists():
        raise WaraError("Framework problem: refusing to overwrite a preserved protocol edit")
    diff = run_process(["git", "--no-optional-locks", "--no-replace-objects", "-c",
                        GIT_HOOKS_CONFIG, "diff", "--no-ext-diff", "--no-textconv",
                        "--binary", "HEAD", "--", "sim/protocol.json"], cwd=run_dir, check=True).stdout
    tree = git(run_dir, "ls-tree", "HEAD", "--", "sim/protocol.json")
    if tree:
        mode, kind, oid = tree.split("\t", 1)[0].split()
        if mode not in {"100644", "100755"} or kind != "blob":
            raise WaraError("Framework problem: HEAD registration is not a regular file")
        blob = subprocess.run(["git", "--no-replace-objects", "cat-file", "blob", oid],
                              cwd=run_dir, check=True, capture_output=True).stdout
    else:
        blob = None
        # An untracked, post-results registration is also a rejected edit.
        if path.exists():
            diff = "New post-results sim/protocol.json (rejected):\n" + path.read_text(encoding="utf-8-sig")
    diff_path.write_text(diff or "File identity/mode changed; content diff is empty.\n", encoding="utf-8")
    if blob is None:
        if path.exists():
            path.unlink()
    else:
        path.write_bytes(blob)
        path.chmod(int(mode, 8) & 0o777)
    event = {"round": number, "event": "protocol_edit_rejected", "timestamp_utc": utc_now(),
             "restored_from": git_head(run_dir), "diff_path": diff_path.relative_to(run_dir).as_posix(),
             "diff_sha256": file_hash(diff_path), "execution": execution,
             "supplemental_call_started": not repeated, "repeated": repeated}
    events.append(event)
    atomic_json(run_dir / "ledger.json", ledger)
    log_stage(run_dir, "protocol_edit_rejected", json.dumps(event))
    if repeated:
        raise WaraError("Framework problem: sim/protocol.json edited a second time in the same round; no further executor call")
    return event


def run_executor(run_dir: Path, message: str, network: bool) -> dict[str, Any]:
    started = time.perf_counter()
    execution = _run_executor_invocation(run_dir, message, network)
    if not execution.pop("protocol_edit_detected", False):
        return execution
    event = reject_protocol_edit(run_dir, execution)
    reminder = PROTOCOL_EDIT_MESSAGE.replace("<path>", str(run_dir / event["diff_path"]))
    if sys.platform == "linux" and load_ledger(run_dir)["settings"]["executor"] == "codex":
        # The private review directory is never mounted. Supply just this diff.
        reminder = PROTOCOL_EDIT_MESSAGE.replace("<path>", "the end of this message")
        reminder += "\n\n" + (run_dir / event["diff_path"]).read_text(errors="replace")
    supplemental = _run_executor_invocation(run_dir, reminder, network)
    if supplemental.pop("protocol_edit_detected", False):
        reject_protocol_edit(run_dir, supplemental)  # durable second violation; always stops
    ledger = load_ledger(run_dir)
    ledger["protocol_edit_rejected"][-1]["supplemental_execution"] = supplemental
    atomic_json(run_dir / "ledger.json", ledger)
    if execution.get("protocol_interrupted_failure"):
        raise WaraError("Executor failed before protocol disclosure repair; registration restored, partial work remains uncommitted")
    return {**execution, "finished_at": supplemental["finished_at"],
            "wall_time_seconds": round(time.perf_counter() - started, 3),
            "protocol_repair": event, "supplemental_execution": supplemental,
            "usage": {k: (execution["usage"][k] + supplemental["usage"][k]
                          if execution["usage"][k] is not None and supplemental["usage"][k] is not None else None)
                      for k in NULL_USAGE}}


def evidence_python(run_dir: Path, ledger: dict[str, Any]) -> str:
    if sys.platform == "linux" and ledger["settings"].get("executor") in ("stub", "codex"):
        from runtime.linux import PYTHON, runtime_record
        if ledger.get("executor_runtime") is not None and ledger["executor_runtime"] != runtime_record():
            raise WaraError("Sandbox runtime differs from provision-time record")
        return PYTHON
    if ledger["settings"].get("executor") == "stub":
        return sys.executable
    from tools.executor_runtime import runtime_record, RuntimePreflightError
    try:
        current = runtime_record(ROOT, load_config())
    except RuntimePreflightError as exc:
        raise WaraError(str(exc)) from exc
    recorded = ledger.get("executor_runtime")
    if recorded is not None and recorded != current:
        raise WaraError("Evidence Python runtime differs from provision-time record")
    return current["interpreter"]


class RegistrationRejected(WaraError):
    """A registration request the executor can correct and resubmit (validation or preflight failure before any commit)."""


class ProtocolRegistrationBroker:
    """Controller-owned prerequisite/protocol commits and deterministic preflight.

    Revalidate the executor guard before each mutation, then refresh only our
    Git, ledger and protocol fingerprints. The same broker services redesigns.
    """

    MAX_REJECTIONS = 5

    def __init__(self, run_dir: Path, guard: dict[str, Any], workspace=None):
        self.run_dir, self.guard = run_dir, guard
        self.workspace = workspace
        self.stop = threading.Event()
        self.thread: threading.Thread | None = None
        self.record: dict[str, Any] | None = None
        self.error: Exception | None = None
        self.rejections = 0

    def register(self, staged_request: bytes | None = None) -> None:
        from tools import evidence
        run_dir = self.run_dir
        request = run_dir / "scratch/registration_request.json"
        receipt = run_dir / "scratch/registration_receipt.json"
        try:
            if self.workspace is not None:
                self.workspace.stage_registration(staged_request, first=not load_ledger(run_dir).get("registrations"))
            require_contained_path(run_dir, request)
            require_contained_path(run_dir, receipt.parent, directory=True)
            if receipt.exists() or receipt.is_symlink():
                require_contained_path(run_dir, receipt)
            protocol = run_dir / "sim/protocol.json"
            require_contained_path(run_dir, protocol)
            requested = json.loads(request.read_text(encoding="utf-8-sig"))
            raw = protocol.read_bytes()
            parsed = evidence.loads(raw)
            digest = hashlib.sha256(raw).hexdigest()
            if requested != {"sha256": digest}:
                raise WaraError("Registration request does not match the protocol bytes")
            ledger = load_ledger(run_dir)
            records = ledger.get("registrations", [])
            # Only this explicit request may supersede the protocol fingerprint.
            guarded = {**self.guard, "paths": {k: v for k, v in self.guard["paths"].items()
                                              if not (records and k == "sim/protocol.json")}}
            verify_executor_guard(run_dir, guarded)
            if records and records[-1]["protocol_sha256"] == digest:
                if evidence.sim_hashes(run_dir) != records[-1]["sim_sha256"]:
                    raise WaraError("Registered sim/ changed before Phase A restart")
                self.record = records[-1]
                atomic_json(receipt, self.record)
                return
            evidence.require_protocol_version(run_dir, parsed, legacy_smoke=bool(ledger["settings"].get("smoke")))
            if not records and ((run_dir / "results.json").exists() or
                    git(run_dir, "log", "--format=%H", "--", "results.json")):
                raise WaraError("Registration request arrived after results; no commit made")
            if records:
                if self.workspace is not None:
                    self.workspace.stage_previous_results()
                prior = evidence.read_json(run_dir, "results.json")
                if prior.get("registration_commit") != records[-1]["commit_hash"]:
                    raise WaraError("Redesign must preserve the preceding results.json until registration")
                evidence.completeness(records[-1]["protocol"], prior.get("evaluation_units"))
            python = evidence_python(run_dir, ledger)
            preflight = evidence.preflight(run_dir, parsed, records, python,
                                           evidence.settings(ledger.get("settings", {})),
                                           ledger["settings"].get("paper_type", "design"))
            # Recheck after the sandbox call, before making any commit.
            if self.workspace is not None:
                self.workspace.verify_registration(preflight["sim_sha256"], first=not records)
            verify_executor_guard(run_dir, guarded)
            if evidence.sim_hashes(run_dir) != preflight["sim_sha256"]:
                raise WaraError("sim/ changed after registration preflight")
            if records:
                git(run_dir, "add", "--", "results.json")
                if git(run_dir, "diff", "--cached", "--name-only"):
                    git(run_dir, "commit", "-q", "-m", "checkpoint preceding evaluation before redesign")
            git(run_dir, "add", "-A", "-f", "--", "sim")
            git(run_dir, "restore", "--staged", "--", "sim/protocol.json")
            staged = git(run_dir, "diff", "--cached", "--name-only").splitlines()
            if any(not p.startswith("sim/") for p in staged):
                raise WaraError("Registration staging contains a non-sim path")
            if staged:
                git(run_dir, "commit", "-q", "-m", "register evaluation prerequisites")
            git(run_dir, "add", "-f", "--", "sim/protocol.json")
            if git(run_dir, "diff", "--cached", "--name-only") != "sim/protocol.json":
                raise WaraError("Registration must have a protocol-only commit")
            git(run_dir, "commit", "-q", "-m", "register falsification protocol")
            commit = git_head(run_dir)
            manifest = evidence.tree_sim_hashes(run_dir, commit)
            if manifest != preflight["sim_sha256"] or evidence.sim_hashes(run_dir) != manifest:
                raise WaraError("sim/ changed during registration; no successful receipt issued")
            self.record = {"status": "registered", "commit_hash": commit, "protocol_sha256": digest,
                           "commit_timestamp": git(run_dir, "show", "-s", "--format=%cI", commit),
                           "protocol": parsed, "sim_sha256": manifest, "preflight": preflight}
            ledger.setdefault("registrations", []).append(self.record)
            atomic_json(run_dir / "ledger.json", ledger)
            fresh = executor_guard_snapshot(run_dir, ledger)
            self.guard["paths"] = {
                **{k: v for k, v in self.guard["paths"].items() if k != ".git" and not k.startswith(".git/")},
                **{k: v for k, v in fresh["paths"].items() if k == ".git" or k.startswith(".git/")},
            }
            self.guard["trees"][".git"] = fresh["trees"][".git"]
            self.guard["head"] = fresh["head"]
            for name in ("ledger.json", "sim/protocol.json"):
                self.guard["paths"][name] = _path_fingerprint(run_dir / name)
            atomic_json(receipt, self.record)
            log_stage(run_dir, "registration", json.dumps(self.record))
        except (evidence.EvidenceError, OSError, ValueError, WaraError) as exc:
            retryable = (isinstance(exc, (evidence.EvidenceError, ValueError))
                         and not load_ledger(run_dir).get("registrations")
                         and not (run_dir / "results.json").exists())
            try:
                require_contained_path(run_dir, receipt.parent, directory=True)
                if receipt.exists() or receipt.is_symlink():
                    require_contained_path(run_dir, receipt)
                atomic_json(receipt, {"status": "error", "error": str(exc), "retry": retryable})
            except (OSError, WaraError):
                pass
            if retryable:
                raise RegistrationRejected(str(exc)) from exc
            raise WaraError(str(exc)) from exc

    def __enter__(self) -> "ProtocolRegistrationBroker":
        def watch() -> None:
            handled = None
            while not self.stop.wait(0.2):
                request = self.run_dir / "scratch/registration_request.json"
                try:
                    staged = None
                    if self.workspace is not None:
                        staged = self.workspace.request()
                        if staged is None:
                            continue
                        digest = hashlib.sha256(staged).hexdigest()
                    else:
                        if not request.exists():
                            continue
                        require_contained_path(self.run_dir, request)
                        digest = file_hash(request)
                    if digest == handled:
                        continue
                    try:
                        self.register(staged)
                    finally:
                        if self.workspace is not None and (self.run_dir / "scratch/registration_receipt.json").is_file():
                            self.workspace.receipt()
                    handled = digest
                except RegistrationRejected as exc:
                    handled = digest          # a corrected request carries a new digest
                    self.rejections += 1
                    # Controller-owned audit history; refresh only the ledger guard.
                    try:
                        verify_executor_guard(self.run_dir, self.guard)
                        ledger = load_ledger(self.run_dir)
                        ledger.setdefault("registration_rejections", []).append({
                            "attempt": self.rejections, "limit": self.MAX_REJECTIONS,
                            "request_sha256": digest, "error": str(exc)})
                        atomic_json(self.run_dir / "ledger.json", ledger)
                        self.guard["paths"]["ledger.json"] = _path_fingerprint(self.run_dir / "ledger.json")
                    except Exception as audit_error:
                        self.error = audit_error
                        return
                    log_stage(self.run_dir, "registration",
                              f"request rejected (retry {self.rejections} of {self.MAX_REJECTIONS} allowed): {exc}")
                    if self.rejections >= self.MAX_REJECTIONS:
                        self.error = exc
                        return
                except Exception as exc:
                    self.error = exc
                    log_stage(self.run_dir, "registration", f"request rejected: {exc}")
                    return
        self.thread = threading.Thread(target=watch, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, kind: Any, value: Any, traceback: Any) -> None:
        self.stop.set()
        assert self.thread is not None
        self.thread.join()
        if self.error is not None and kind is None:
            raise WaraError(f"Protocol registration failed: {self.error}") from self.error


def _invoke_sbx(run_dir, message, ledger, guard, runner_config, sandbox_config, runtime):
    """Keep the VM outside the run's Git repository and the controller's HOME."""
    from runtime.codex_runner import CodexRunError, run_codex
    from runtime.linux import check_runtime
    from runtime.workspace import PaperWorkspace
    from sandbox import SandboxError, SbxSession

    message += (
        f"\n\nUse the fixed Python environment at {runtime['interpreter']}. "
        "Do not install or upgrade packages or create another environment. "
        "Record missing dependencies in STATUS.md. Use only the run-local contracts."
    )
    with tempfile.TemporaryDirectory(prefix="wi-paper-") as td:
        stage = Path(td).resolve()
        workspace = PaperWorkspace(run_dir, stage, guard)
        spec = sandbox_config.build_spec(workspace_id=ledger["run_id"], primary_workspace=stage)
        broker = (ProtocolRegistrationBroker(run_dir, guard, workspace)
                  if ledger.get("initial_stage") == "phase_a_pending" else None)
        failure = None
        try:
            with SbxSession(spec) as session:
                check_runtime(session, runtime)
                with broker or nullcontext():
                    try:
                        result = run_codex(
                            message, cwd=stage, config=runner_config, session=session,
                            env={"WARA_EXECUTOR_VENV": "/opt/wiscientist/venv"},
                            log_path=launch_log_path(run_dir),
                            cancelled=(lambda: broker.error is not None) if broker else None,
                        )
                    except CodexRunError as exc:
                        if exc.result is None:
                            raise
                        result, failure = exc.result, exc
        except (SandboxError, CodexRunError) as exc:
            raise WaraError(f"Codex sandbox {exc.kind}: {exc}") from exc
        # Even partial results are useful on timeout. Never import outputs
        # from an unconfirmed or still-running VM.
        workspace.publish(spec)
        return result, failure, broker.record if broker else None


def _run_executor_invocation(run_dir: Path, message: str, network: bool) -> dict[str, Any]:
    """Run the configured headless executor; never fall back to interaction."""

    ledger = load_ledger(run_dir)
    executor = ledger["settings"]["executor"]
    guard = executor_guard_snapshot(run_dir, ledger)
    if executor == "stub":
        log_stage(run_dir, "executor", "stub invocation started")
        registration = None
        if message == PHASE_A_MESSAGE:
            from tools.smoke_evidence import prepare
            prepare(run_dir)
            # A request is intentionally only a digest, not a ledger document.
            (run_dir / "scratch/registration_request.json").write_text(
                json.dumps({"sha256": file_hash(run_dir / "sim/protocol.json")}),
                encoding="utf-8",
            )
            broker = ProtocolRegistrationBroker(run_dir, guard)
            broker.register()
            registration = broker.record
        result = _stub_executor(run_dir, message)
        if registration is not None:
            result["registration"] = registration
        result["protocol_edit_detected"] = verify_executor_return(run_dir, guard)
        log_stage(run_dir, "executor", "stub invocation completed")
        return result

    config = load_config()
    backoff = config.get("defaults", {}).get("executor_capacity_backoff_s", list(EXECUTOR_CAPACITY_BACKOFF_SECONDS))
    if not isinstance(backoff, list) or any(type(s) not in {int, float} or not math.isfinite(s) or s < 0 for s in backoff):
        raise WaraError("executor_capacity_backoff_s must be an array of finite nonnegative seconds")
    sandboxed = sys.platform == "linux" and executor == "codex" and ledger["run_type"] == "paper"
    if sandboxed:
        from config_loader import load_codex_config, load_sandbox_config
        from runtime.linux import runtime_record
        sandbox_config = load_sandbox_config()
        runner_config = load_codex_config()
        runner_config = replace(runner_config, network=network and runner_config.network)
        command = runner_config.build_command(sandbox_config.guest_workspace)
        timeout_seconds = runner_config.timeout_seconds
        runtime = runtime_record()
        if ledger.get("executor_runtime") is not None and ledger["executor_runtime"] != runtime:
            raise WaraError("Sandbox runtime differs from provision-time record")
    else:
        try:
            adapter = config["executors"][executor]
            template = adapter["command"]
        except (KeyError, TypeError) as exc:
            raise WaraError(f"Executor {executor!r} is not configured") from exc
        if not isinstance(adapter, dict):
            raise WaraError(f"Executor {executor!r} adapter must be a TOML table")
        if not isinstance(template, list) or not all(isinstance(x, str) for x in template):
            raise WaraError(f"Executor {executor!r} command must be a TOML string array")
        timeout_seconds: int | None = None
        if "timeout_seconds" in adapter:
            configured_timeout = adapter["timeout_seconds"]
            if (
                isinstance(configured_timeout, bool)
                or not isinstance(configured_timeout, int)
                or configured_timeout <= 0
            ):
                raise WaraError(
                    f"Executor {executor!r} timeout_seconds must be a positive integer"
                )
            timeout_seconds = configured_timeout

        command = _format_executor_command(
            template,
            run_dir,
            message,
            network,
            add_shared_library=False,
        )
        executable = shutil.which(command[0])
        if executable is None:
            if executor == "claude":
                raise WaraError(
                    "Claude Code CLI is unavailable. Install the headless `claude` CLI "
                    "and authenticate it; the Claude Desktop application is not a CLI. "
                    "No interactive fallback was attempted."
                )
            raise WaraError(
                "Codex CLI is unavailable. Install/configure the headless `codex` CLI "
                "and authenticate with `codex login`. No interactive fallback was attempted."
            )
        command[0] = executable
    identity = executor_identity(executor, command)
    for key, actual in identity.items():
        if ledger.get(key) is not None and ledger[key] != actual:
            raise WaraError(f"Executor identity drift: ledger {key}={ledger[key]!r}, configured {actual!r}")
    command = executor_phase_command(command, ledger)
    identity = executor_identity(executor, command)
    executor_env = None
    if sandboxed:
        runner_config = replace(runner_config, reasoning_effort=identity["executor_reasoning_effort"])
    elif executor == "codex" and "exec" in command:
        from tools.executor_runtime import RuntimePreflightError, isolated_codex, runtime_record
        try:
            runtime = runtime_record(ROOT, config)
            if ledger.get("executor_runtime") is not None and ledger["executor_runtime"] != runtime:
                raise WaraError("Executor Python runtime differs from provision-time record")
            command, executor_env = isolated_codex(run_dir, command, runtime)
        except RuntimePreflightError as exc:
            raise WaraError(str(exc)) from exc

    started_at = utc_now()
    started = time.perf_counter()
    attempts: list[dict[str, Any]] = []
    guard_failure: str | None = None
    protocol_changed = False
    for attempt in range(len(backoff) + 1):
        attempt_started = time.perf_counter()
        log_stage(run_dir, "executor", f"{executor} invocation started; attempt {attempt + 1}; {json.dumps(identity)}; argv={json.dumps(command)}")
        runner_error = None
        runner_usage = None
        if sandboxed:
            result, runner_error, registration = _invoke_sbx(
                run_dir, message, ledger, guard, runner_config, sandbox_config, runtime)
            runner_usage = result.usage
            timed_out = runner_error is not None and runner_error.kind == "timeout"
            completed = subprocess.CompletedProcess(
                result.argv, result.returncode or (1 if runner_error else 0), result.stdout, result.stderr)
        else:
            broker = ProtocolRegistrationBroker(run_dir, guard) if ledger.get("initial_stage") == "phase_a_pending" else None
            with broker or nullcontext():
                completed, timed_out = _tee_subprocess(
                    command, cwd=run_dir,
                    input_text=message if adapter.get("stdin_message", False) else None,
                    timeout_seconds=timeout_seconds, log_path=launch_log_path(run_dir),
                    **({"env": executor_env} if executor_env is not None else {}),
                )
            registration = broker.record if broker else None
        # A capacity response never excuses control-plane changes.
        try:
            protocol_changed = verify_executor_return(run_dir, guard)
        except (OSError, WaraError) as exc:
            if not timed_out:
                raise
            guard_failure = str(exc)
        if runner_error:
            category, detail = runner_error.kind, str(runner_error)
        else:
            category, detail = executor_failure(completed) if completed.returncode else (None, "")
        record = {
            "attempt": attempt + 1,
            "wall_time_seconds": round(time.perf_counter() - attempt_started, 3),
            "return_code": completed.returncode,
            "error_type": "timeout" if timed_out else category,
            "error": detail,
            "usage": runner_usage if runner_usage is not None else usage_from_jsonl(completed.stdout),
            **identity,
        }
        attempts.append(record)
        # Also durable on final failure, when no executor result can be committed.
        log_stage(run_dir, "executor attempt", json.dumps(record))
        if protocol_changed or timed_out or completed.returncode == 0:
            break
        if category == "capacity" and attempt < len(backoff):
            delay = backoff[attempt]
            record["backoff_seconds"] = delay
            log_stage(run_dir, "executor", f"capacity backoff {delay}s; retry {attempt + 1}/{len(backoff)} with the same argv")
            time.sleep(delay)
            continue
        raise WaraError(
            f"Headless {executor} invocation failed with exit code "
            f"{completed.returncode} (error_type={category}). "
            f"{executor_failure_hint(executor, category)} No interactive fallback "
            f"was attempted. Partial outputs remain uncommitted.\n{detail}"
        )
    wall = round(time.perf_counter() - started, 3)
    if timed_out and not protocol_changed:
        resume_dir = shlex.quote(str(run_dir.resolve()))
        detail = (
            f"Headless {executor} executor time cap of {timeout_seconds} seconds "
            "was hit; its entire process group was terminated. Partial executor "
            "outputs were deliberately left uncommitted for inspection. Commit "
            "the intended partial work inside the run or remove it, then run "
            f"`uv run python wiscientist.py loop --run {resume_dir}` to resume with a fresh "
            "executor invocation; resume refuses a dirty worktree."
        )
        if guard_failure is not None:
            detail += f"\nTamper-guard verification also failed: {guard_failure}"
        raise WaraError(detail)
    log_stage(run_dir, "executor", f"{executor} invocation completed")
    usage = {
        key: (sum(item["usage"][key] for item in attempts)
              if all(item["usage"][key] is not None for item in attempts) else None)
        for key in NULL_USAGE
    }
    return {
        "started_at": started_at,
        "finished_at": utc_now(),
        "wall_time_seconds": wall,
        "usage": usage,
        "backend": executor,
        "attempts": attempts,
        "protocol_edit_detected": protocol_changed,
        "protocol_interrupted_failure": protocol_changed and (timed_out or completed.returncode != 0),
        **identity,
        **({"registration": registration} if registration is not None else {}),
    }


def run_gitignore_text() -> str:
    return """.env
*.aux
*.bbl
*.blg
*.fdb_latexmk
*.fls
*.log
*.out
*.synctex.gz
__pycache__/
*.py[cod]
review/rendered_pages/
review/rendered_figures/
exemplars/
.DS_Store
scratch/
.executor/
"""


def base_ledger(run_dir: Path, run_type: str, settings: dict[str, Any]) -> dict[str, Any]:
    created = utc_now()
    return {
        "schema_version": 1,
        "run_id": run_dir.name,
        "run_type": run_type,
        "created_at": created,
        "updated_at": created,
        "state": "provisioned",
        "settings": settings,
        **configured_executor_identity(settings.get("executor")),
        **({"executor_reasoning_effort_by_phase": configured_executor_phase_efforts(settings.get("executor"))}
           if run_type == "paper" else {}),
        "provision": {"commit_hash": None},
        "initial_execution": None,
        "model_calls": [],
        "review_cost_usd": 0.0,
        "rounds": [],
        "next_round": 1,
        "terminal": None,
        **({"revision_count": 0, "unresolved_errors": [], "audit_events": [],
            "one_change_repeat_count": 0, "unresolved_improvements": []}
           if run_type == "paper" else {}),
    }


def copy_contracts_to(run_dir: Path, sionna_mode: str, paper_type: str = "design",
                      analysis_kind: str | None = None) -> None:
    from tools.paper_types import compose_contract, validate_paper_type
    try:
        validate_paper_type(paper_type, analysis_kind)
    except ValueError as exc:
        raise WaraError(str(exc)) from exc
    for name in ("AGENTS.md", "STYLE.md", "TASK.md"):
        source = CONTRACTS_DIR / name
        if not source.is_file():
            raise WaraError(f"Missing source contract: {source}")
        (run_dir / name).write_text(
            compose_contract(source.read_text(encoding="utf-8"), paper_type), encoding="utf-8")
    shutil.copy2(CONTRACTS_DIR / "EVIDENCE.md", run_dir / "EVIDENCE.md")

    task_path = run_dir / "TASK.md"
    task = task_path.read_text(encoding="utf-8-sig")
    matches = re.findall(r"(?m)^EXTRA_INSTRUCTIONS\s*$", task)
    if len(matches) != 1:
        raise WaraError(
            f"Expected exactly one EXTRA_INSTRUCTIONS line in {task_path}; "
            f"found {len(matches)}"
        )
    replacement = (f"SIONNA_MODE={sionna_mode}\nPAPER_TYPE={paper_type}\n"
                   f"ANALYSIS_KIND={analysis_kind or 'none'}")
    task_path.write_text(
        re.sub(r"(?m)^EXTRA_INSTRUCTIONS\s*$", replacement, task, count=1),
        encoding="utf-8",
    )

    if PAPER_EXEMPLARS_DIR.is_dir():
        destination = run_dir / "exemplars"
        shutil.copytree(PAPER_EXEMPLARS_DIR, destination)

    # STYLE.md (v0.6 writing program) produces result figures through vendor/ieee_figure.py.
    figure_helper = TOOLS_DIR / "ieee_figure.py"
    if paper_type == "analysis":
        figure_helper = ROOT / "vendor" / "ieee_figure.py"
    if figure_helper.is_file():
        (run_dir / "vendor").mkdir(exist_ok=True)
        shutil.copy2(figure_helper, run_dir / "vendor" / "ieee_figure.py")


def frozen_exemplar_manifest(run_dir: Path) -> dict[str, str]:
    root = run_dir / "exemplars"
    if not root.exists():
        return {}
    if root.is_symlink() or not root.is_dir():
        raise WaraError(f"Run exemplars path is unsafe: {root}")
    manifest: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise WaraError(f"Run exemplar is a symlink: {path}")
        if path.is_file():
            if path.stat().st_nlink != 1:
                raise WaraError(f"Run exemplar is hard-linked: {path}")
            manifest[path.relative_to(root).as_posix()] = file_hash(path)
    return manifest


def verify_frozen_exemplars(run_dir: Path, ledger: dict[str, Any]) -> None:
    expected = ledger.get("protected_artifacts", {}).get("exemplars")
    if expected is None:
        return
    actual = frozen_exemplar_manifest(run_dir)
    if actual != expected:
        raise WaraError(
            "Run-local exemplars no longer match their provision-time manifest; "
            "refusing to accept the ignored tree as a new baseline."
        )


def is_private_run_path(relative_path: Path) -> bool:
    """Return whether a run path must never enter review/export packages."""

    if not relative_path.parts:
        return False
    if relative_path.parts[0] in PRIVATE_RUN_ROOTS:
        return True
    return relative_path.parts[:2] in {
        ("review", "rendered_pages"),
        ("review", "rendered_figures"),
    }


def publishable_run_files(run_dir: Path) -> list[Path]:
    """Build the safe manifest used by any future export/publish adapter."""

    files: list[Path] = []
    for path in run_dir.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        relative = path.relative_to(run_dir)
        if relative.parts[0] == ".git" or is_private_run_path(relative):
            continue
        files.append(path)
    return sorted(files, key=lambda item: item.relative_to(run_dir).as_posix())


def provision_paper(
    skeleton: Path,
    *,
    sionna_mode: str,
    executor: str,
    max_rounds: int,
    smoke: bool,
    runtime_settings: dict[str, Any],
    startup_preflight: dict[str, Any] | None,
    executor_runtime: dict[str, Any] | None = None,
    paper_type: str = "design",
    analysis_kind: str | None = None,
) -> tuple[Path, str]:
    from tools.paper_types import validate_paper_type
    try:
        validate_paper_type(paper_type, analysis_kind)
    except ValueError as exc:
        raise WaraError(str(exc)) from exc
    if not skeleton.is_file():
        raise WaraError(f"Skeleton PDF does not exist: {skeleton}")
    if skeleton.suffix.lower() != ".pdf":
        raise WaraError(f"Skeleton must be a PDF: {skeleton}")
    run_dir = unique_run_dir(
        "paper", "smoke" if smoke else slugify(skeleton.stem, "paper")
    )
    try:
        copy_contracts_to(run_dir, sionna_mode, paper_type, analysis_kind)
        shutil.copy2(skeleton, run_dir / "skeleton.pdf")
        (run_dir / ".gitignore").write_text(run_gitignore_text(), encoding="utf-8")
        (run_dir / "scratch").mkdir()
        control_dir = run_dir / "review" / "paid_responses"
        control_dir.mkdir(parents=True)
        (control_dir / ".orchestrator_control").write_text(
            "WARA 2.0 control directory.\n", encoding="utf-8"
        )
        startup_detail = (
            f"review API preflight passed with {startup_preflight['model_requested']}"
            if startup_preflight is not None
            else "offline smoke mode"
        )
        log_stage(run_dir, "startup", f"paper run provisioned; {startup_detail}")
        settings = {
            "executor": executor,
            "reviewer": "stub" if smoke else "openai",
            "sionna_mode": sionna_mode,
            "max_rounds": max_rounds,
            "smoke": smoke,
            "review_model": (
                str(startup_preflight["model_requested"])
                if startup_preflight is not None
                else "stub"
            ),
            **runtime_settings,
            "paper_type": paper_type,
            "analysis_kind": analysis_kind,
        }
        ledger = base_ledger(run_dir, "paper", settings)
        if executor_runtime is not None:
            ledger["executor_runtime"] = executor_runtime
        ledger["protected_artifacts"] = {
            "exemplars": frozen_exemplar_manifest(run_dir)
        }
        if startup_preflight is not None:
            ledger["model_calls"].append(startup_preflight)
            ledger["review_cost_usd"] = review_cost_total(ledger)
        ledger["state"] = "initial_executor_pending"
        ledger["initial_stage"] = "phase_a_pending"
        atomic_json(run_dir / "ledger.json", ledger)
        init_run_git(run_dir)
        provision_commit = commit_all(run_dir, "provision")
        return run_dir, provision_commit
    except Exception:
        # Preserve a partially provisioned directory for diagnosis.
        raise


def run_initial_executor(run_dir: Path, provision_commit: str) -> str:
    ensure_clean(run_dir)
    ledger = load_ledger(run_dir)
    if ledger["state"] != "initial_executor_pending":
        raise WaraError(f"Initial executor is not pending in {run_dir}")
    if ledger.get("initial_stage") is not None:
        return run_initial_phases(run_dir)
    network = not bool(ledger["settings"].get("smoke"))
    message = INITIAL_PAPER_MESSAGE
    if (run_dir / "scratch" / "aborted_attempt_1").is_dir():
        message += (
            " This is a fresh round 0. Do not read or reuse anything under "
            "scratch/aborted_attempt_1/; it is an archived failed attempt. "
            "Rebuild all scientific deliverables from the frozen task and skeleton."
        )
    execution = run_executor(run_dir, message, network)
    ledger = load_ledger(run_dir)
    ledger["provision"]["commit_hash"] = provision_commit
    ledger["initial_execution"] = execution
    ledger["state"] = "gates_pending"
    atomic_json(run_dir / "ledger.json", ledger)
    return commit_all(run_dir, "round 0")


def colleague_responses(source: str) -> dict[str, str]:
    section = re.search(r"(?ms)^## Colleague response[ \t]*\n(.*?)(?=^## |\Z)", source)
    if section is None:
        raise WaraError("STATUS.md is missing ## Colleague response")
    replies = {}
    for number in (1, 2, 3):
        match = re.search(rf"(?ms)^### Question {number}[ \t]*\n(.*?)(?=^### |\Z)", section[1])
        if match is None or not match[1].strip():
            raise WaraError(f"STATUS.md is missing the response to colleague question {number}")
        replies[str(number)] = match[1].strip()
    return replies


def run_initial_phases(run_dir: Path) -> str:
    """Native initial-stage checkpoints; old frozen runs keep the legacy path."""
    from tools import review as review_tool
    while True:
        ensure_clean(run_dir)
        ledger = load_ledger(run_dir)
        stage = ledger["initial_stage"]
        network = not bool(ledger["settings"].get("smoke"))
        if not ledger.get("executor_reasoning_effort_by_phase") and ledger.get("executor_reasoning_effort") not in {"medium", None}:
            raise WaraError("v5.3 initial executor phases require medium reasoning")
        if stage == "phase_a_pending":
            execution = run_executor(run_dir, PHASE_A_MESSAGE, network)
            log_stage(run_dir, "phase A returned", json.dumps(execution))
            _accept_phase_a_result(run_dir, execution)
            continue
        if stage == "evidence_pending":
            run_evidence_stage(run_dir)
            continue
        if stage == "colleague_pending":
            if ledger["settings"].get("reviewer") == "disabled":
                ledger["initial_phases"]["colleague"] = {
                    "performed": False, "reason": "disabled_by_user"
                }
                ledger["initial_stage"] = "phase_b_pending"
                atomic_json(run_dir / "ledger.json", ledger)
                commit_all(run_dir, "skip colleague review by user request")
                continue
            started = time.perf_counter()
            if ledger["settings"].get("smoke"):
                text = "1. Stub mechanism binds.\n2. Stub gain is a pipeline check.\n3. Stub result tests orchestration.\n"
                record = {"model_requested": "stub", "reasoning_effort": "medium", "cost_usd": 0.0}
            else:
                text, record = invoke_paper_review(run_dir, "colleague")
            # The paid response is already checkpointed. Accept it once, with
            # its own guidance artifact and the next-stage state in one commit.
            (run_dir / "COLLEAGUE.md").write_text(text.rstrip() + "\n", encoding="utf-8")
            ledger = load_ledger(run_dir)
            ledger["initial_phases"]["colleague"] = {
                "path": "COLLEAGUE.md", "sha256": file_hash(run_dir / "COLLEAGUE.md"),
                "wall_time_seconds": round(max(time.perf_counter() - started,
                                               float(record.get("elapsed_seconds") or 0)), 3),
                "call": record, "advisory_only": True,
            }
            mark_preserved_response_consumed(ledger, "colleague")
            ledger["initial_stage"] = "phase_b_pending"
            atomic_json(run_dir / "ledger.json", ledger)
            commit_all(run_dir, "colleague check")
            continue
        if stage == "phase_b_pending":
            disabled = ledger["settings"].get("reviewer") == "disabled"
            message = PHASE_B_NO_REVIEW_MESSAGE if disabled else PHASE_B_MESSAGE
            if ledger["settings"].get("paper_type") == "analysis" and disabled:
                message = message.replace(
                    "Scheme-comparison curves must use its plot_common_cohort entry with per-geometry rows and retain the returned plotting record outside the manuscript.",
                    "Analytical validation figures use its plot_analysis_validation helper: analytical lines, Monte Carlo markers and optional dashed asymptotes; retain the validation record outside the manuscript.")
            execution = run_executor(run_dir, message, network)
            responses = {} if disabled else colleague_responses((run_dir / "STATUS.md").read_text(encoding="utf-8-sig"))
            if not review_tool.status_protocol_sections((run_dir / "STATUS.md").read_text(encoding="utf-8-sig")):
                raise WaraError("Phase B removed ## Falsification protocol")
            ledger = load_ledger(run_dir)
            ledger["initial_phases"]["phase_b"] = {**execution, "colleague_responses": responses}
            first = ledger["initial_phases"]["phase_a"]
            ledger["initial_execution"] = {
                "started_at": first.get("started_at"), "finished_at": execution.get("finished_at"),
                "backend": execution.get("backend"),
                "wall_time_seconds": round(first["wall_time_seconds"] + execution["wall_time_seconds"], 3),
                "usage": {key: (first["usage"][key] + execution["usage"][key]
                                  if first["usage"].get(key) is not None and execution["usage"].get(key) is not None
                                  else None) for key in NULL_USAGE},
                "phases": ["phase_a", "phase_b"],
            }
            if ledger.get("reused_evidence"):
                ledger["initial_execution"] = {
                    **execution, "phases": ["phase_b"], "phase_a_reused": True
                }
            ledger["initial_stage"] = "complete"
            ledger["state"] = "gates_pending"
            atomic_json(run_dir / "ledger.json", ledger)
            return commit_all(run_dir, "round 0")
        raise WaraError(f"Unknown initial phase: {stage}")


def _accept_phase_a_result(run_dir: Path, execution: dict[str, Any]) -> str:
    """The same artifact/registration checks for fresh and controlled returns."""
    from tools import review as review_tool
    ledger = load_ledger(run_dir)
    if ledger["state"] != "initial_executor_pending" or ledger.get("initial_stage") != "phase_a_pending":
        raise WaraError("No pending Phase A result to accept")
    if not (run_dir / "PHASE_A_DONE").exists():
        # The executor stopped before completing Phase A (missing dependency, self-reported blocker, budget).
        # Keep its work, record why, and stop cleanly; the operator decides whether to provision a new run.
        reason = "no STATUS.md"
        status_md = run_dir / "STATUS.md"
        if status_md.is_file():
            lines = [l.strip() for l in status_md.read_text(encoding="utf-8", errors="replace").splitlines() if l.strip()]
            reason = " | ".join(lines[-6:])[:600]
        ledger.setdefault("initial_phases", {}).setdefault("phase_a_blocked", []).append({
            "at": utc_now(), "wall_time_seconds": execution.get("wall_time_seconds"),
            "return_code": (execution.get("attempts") or [{}])[-1].get("return_code"),
            "registered": bool(ledger.get("registrations")), "reason": reason})
        atomic_json(run_dir / "ledger.json", ledger)
        commit_all(run_dir, "phase A returned without PHASE_A_DONE (executor blocked)")
        raise WaraError("Executor returned without completing Phase A (no PHASE_A_DONE); its STATUS.md ends: " + reason)
    review_tool.phase_a_figure_paths(run_dir)
    if (run_dir / "main.tex").exists() or (run_dir / "main.pdf").exists():
        raise WaraError("Phase A wrote a manuscript before the colleague check")
    registration = execution.get("registration")
    if not registration or registration.get("status") != "registered":
        raise WaraError("Phase A ended without its orchestrator registration receipt")
    if registration.get("protocol_sha256") != file_hash(run_dir / "sim/protocol.json"):
        raise WaraError("Phase A registration differs from its successful receipt")
    commit = str(registration.get("commit_hash", ""))
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise WaraError("Phase A registration commit is invalid")
    expected_history = [r["commit_hash"] for r in reversed(ledger.get("registrations", []))]
    if git(run_dir, "log", "--format=%H", "--", "sim/protocol.json").splitlines() != expected_history:
        raise WaraError("Phase A registration history is not immutable")
    committed = subprocess.run(["git", "--no-replace-objects", "show", f"{commit}:sim/protocol.json"],
                               cwd=run_dir, check=True, capture_output=True).stdout
    if committed != (run_dir / "sim/protocol.json").read_bytes():
        raise WaraError("Phase A registration differs from committed content")
    ledger["provision"]["commit_hash"] = git(run_dir, "rev-list", "--max-parents=0", "HEAD")
    ledger["initial_phases"] = {"phase_a": execution}
    ledger["initial_stage"] = "evidence_pending"
    atomic_json(run_dir / "ledger.json", ledger)
    commit_all(run_dir, "phase A results")
    return run_evidence_stage(run_dir)


def run_evidence_stage(run_dir: Path) -> str:
    from tools import evidence
    ledger = load_ledger(run_dir)
    if ledger.get("state") == "evidence_failed":
        raise WaraError("Evidence failed; operator decision required, no automatic repair or retry")
    if ledger.get("initial_stage") != "evidence_pending":
        raise WaraError("Evidence verification is not pending")
    if not ledger.get("evidence_sampling"):
        ledger["evidence_sampling"] = {"seed_hex": os.urandom(32).hex(), "results_commit": git_head(run_dir)}
        atomic_json(run_dir / "ledger.json", ledger)
        commit_all(run_dir, "record post-results evidence sampling seed")
    try:
        record = evidence.verify(run_dir, ledger, evidence_python(run_dir, ledger),
                                 ledger["evidence_sampling"]["seed_hex"])
    except Exception as exc:
        record = {"version": 1, "passed": False, "checks": {},
                  "failures": [f"EVIDENCE: {type(exc).__name__}: {str(exc).replace(chr(10), ' ')}"]}
    return finish_evidence_stage(run_dir, record)


def finish_evidence_stage(run_dir: Path, record: dict[str, Any]) -> str:
    ledger = load_ledger(run_dir)
    if ("evidence_verification" in ledger or (run_dir / "verdict.json").exists()
            or (run_dir / "evidence_report.md").exists()):
        raise WaraError("Phase A evidence verification is write-once; refusing to overwrite its record")
    atomic_json(run_dir / "verdict.json", record.get("verdict", {"available": False, "reason": "verification did not produce aggregates"}))
    record["verdict_sha256"] = file_hash(run_dir / "verdict.json")
    ledger["evidence_verification"] = record
    lines = ["# Evidence verification", "", "PASS" if record["passed"] else "FAIL", ""]
    lines += [f"- {name}: {'PASS' if value else 'FAIL'}" for name, value in record.get("checks", {}).items()]
    lines += ["", *record.get("failures", []), "", "```json", json.dumps(record, ensure_ascii=False, indent=2), "```", ""]
    (run_dir / "evidence_report.md").write_text("\n".join(lines), encoding="utf-8")
    if record["passed"]:
        ledger["initial_stage"] = "colleague_pending"
    else:
        ledger["state"] = "evidence_failed"
    atomic_json(run_dir / "ledger.json", ledger)
    commit = commit_all(run_dir, "evidence verification passed" if record["passed"] else "evidence verification failed")
    if not record["passed"]:
        raise WaraError("\n".join(record.get("failures", ["Evidence verification failed"])) +
                        "\nOperator decision required; no executor repair attempted.")
    return commit


def record_evidence_gate(run_dir: Path, ledger: dict[str, Any], number: int,
                         attempt: int, result: dict[str, Any]) -> None:
    """Append a gate observation without changing the immutable Phase A record."""
    record = {"round": number, "attempt": attempt, "timestamp_utc": utc_now(),
              "passed": bool(result.get("ok")), "summary": result.get("summary", ""),
              "details": result.get("details", [])}
    ledger.setdefault("evidence_gate", []).append(record)
    path = run_dir / "evidence_gate_report.md"
    previous = path.read_text(encoding="utf-8") if path.exists() else "# Evidence gate history\n"
    section = (f"\n## Round {number}, attempt {attempt}: {'PASS' if record['passed'] else 'FAIL'}\n\n"
               + "```json\n" + json.dumps(record, ensure_ascii=False, indent=2) + "\n```\n")
    path.write_text(previous + section, encoding="utf-8")
    atomic_json(run_dir / "ledger.json", ledger)


def accept_returned_phase_a(
    run_dir: Path, execution: dict[str, Any], *, expected_head: str,
    guard_snapshot: dict[str, Any],
) -> str:
    """Operator-authorized analogue of accept_returned_revision, not auto-absorption.

    Historical successful return and committed controls must first be verified
    by the operator. Recheck that fresh guard and the unmodified normal Phase A
    acceptance path. No executor, experiment or paid API call is repeated.
    """
    run_dir = validate_run_path(run_dir)
    if guard_snapshot.get("head") != expected_head or git_head(run_dir) != expected_head:
        raise WaraError("Returned Phase A does not match its expected checkpoint")
    verify_executor_guard(run_dir, guard_snapshot)
    attempts = execution.get("attempts") or []
    if not execution.get("recovery") or not attempts or attempts[-1].get("return_code") != 0:
        raise WaraError("Returned Phase A requires successful return and operator recovery provenance")
    return _accept_phase_a_result(run_dir, execution)


def run_gates(run_dir: Path) -> dict[str, Any]:
    command = [sys.executable, str(TOOLS_DIR / "gates.py"), str(run_dir), "--json"]
    started = time.perf_counter()
    completed = run_process(command, cwd=ROOT)
    wall = round(time.perf_counter() - started, 3)
    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise WaraError(
            f"gates.py returned invalid JSON (exit {completed.returncode}):\n"
            f"{completed.stdout}\n{completed.stderr}"
        ) from exc
    if not isinstance(payload.get("gates"), list) or "ok" not in payload:
        raise WaraError("gates.py JSON is missing `ok` or `gates`")
    payload["wall_time_seconds"] = wall
    payload["return_code"] = completed.returncode
    if bool(payload["ok"]) != (completed.returncode == 0):
        raise WaraError("gates.py exit code disagrees with its JSON result")
    return payload


def gate_report(payload: dict[str, Any]) -> str:
    lines = ["# Gate report", ""]
    for gate_result in payload["gates"]:
        if gate_result.get("ok"):
            continue
        details = gate_result.get("details") or ["mechanical check failed"]
        if isinstance(details, str):
            details = [details]
        for detail in details:
            lines.append(f"- {gate_result.get('name', 'gate')}: {detail}")
    return "\n".join(lines).rstrip() + "\n"


REVIEW_HEADINGS = ("Summary", "Scores", "MUST-FIX", "SHOULD-FIX", "MINOR")


def _review_sections(text: str) -> dict[str, str]:
    positions: list[tuple[int, int, str]] = []
    for heading in REVIEW_HEADINGS:
        match = re.search(rf"(?m)^##\s+{re.escape(heading)}\s*$", text)
        if match is None:
            raise WaraError(f"REVIEW.md is missing required heading: ## {heading}")
        positions.append((match.start(), match.end(), heading))
    if [item[0] for item in positions] != sorted(item[0] for item in positions):
        raise WaraError("REVIEW.md headings are not in the required order")
    sections: dict[str, str] = {}
    for index, (_, end, heading) in enumerate(positions):
        next_start = positions[index + 1][0] if index + 1 < len(positions) else len(text)
        sections[heading] = text[end:next_start].strip()
    return sections


def _count_review_items(section_name: str, body: str) -> int:
    normalized = re.sub(r"\s+", " ", body).strip()
    if not normalized:
        return 0
    normalized_without_bullet = re.sub(r"^[-*]\s*", "", normalized)
    if re.fullmatch(
        r"(?i)(?:none|no(?:\s+(?:items?|issues?|findings?))?|n/?a)[.!]?",
        normalized_without_bullet,
    ):
        return 0
    items = re.findall(
        r"(?m)^\s*(?:\d+[.)][ \t]+|[-*][ \t]+|\*\*\d+[.)]\*\*[ \t]+)\S",
        body,
    )
    if items:
        return len(items)
    raise WaraError(
        f"REVIEW.md {section_name} section is nonempty but has no numbered items"
    )


def parse_review(path: Path) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise WaraError(f"Reviewer did not produce readable {path}: {exc}") from exc
    sections = _review_sections(text)
    counts = {
        "must_fix": _count_review_items("MUST-FIX", sections["MUST-FIX"]),
        "should_fix": _count_review_items("SHOULD-FIX", sections["SHOULD-FIX"]),
        "minor": _count_review_items("MINOR", sections["MINOR"]),
    }
    scores: dict[str, float] = {}
    score_names = {
        "soundness": "Soundness",
        "novelty": "Novelty",
        "simulation_rigor": "Simulation rigor",
        "clarity_and_style": "Clarity and style",
        "readability_as_a_paper": "Readability as a paper",
        "overall": "Overall",
    }
    for key, label in score_names.items():
        match = re.search(
            rf"(?mi)^\s*{re.escape(label)}:\s*([0-9]+(?:\.[0-9]+)?)/10\b",
            sections["Scores"],
        )
        if match is None:
            raise WaraError(f"REVIEW.md is missing parseable {label} score")
        score = float(match.group(1))
        if not 0 <= score <= 10:
            raise WaraError(f"REVIEW.md {label} score is outside 0..10")
        scores[key] = score
    recommendation_match = re.search(
        r"(?mi)Recommendation:\s*(accept|minor revision|major revision|reject)\b",
        sections["Scores"],
    )
    if recommendation_match is None:
        raise WaraError("REVIEW.md is missing its fixed Recommendation value")
    return {
        **counts,
        "scores": scores,
        "recommendation": recommendation_match.group(1).lower(),
    }


def _split_named_section(text: str, first: str, second: str | None) -> str:
    from tools.review import split_review_section
    try:
        return split_review_section(text, first, second)
    except ValueError as exc:
        raise WaraError(str(exc)) from exc


def _count_error_items(body: str) -> int:
    return len(original_error_items(body))


def parse_loop_review(path: Path) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise WaraError(f"Reviewer did not produce readable {path}: {exc}") from exc
    from tools.review import review_parse
    try:
        return review_parse(text)
    except ValueError as exc:
        raise WaraError(str(exc)) from exc


def original_error_items(body: str) -> list[str]:
    """Keep each error's original wording, markers, and internal line breaks."""
    from tools.review import error_items
    return error_items(body)


def parse_code_audit(path: Path) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise WaraError(f"Code auditor did not produce readable {path}: {exc}") from exc
    errors = _split_named_section(text, "ERRORS", None)
    parts = re.split(r"(?mi)^[ \t]*(?:##[ \t]*)?REBUTTAL(?: DISPOSITION)?:", errors, maxsplit=1)
    errors = parts[0].strip()
    return {"errors": _count_error_items(errors), "errors_text": errors,
            "error_items": original_error_items(errors),
            "rebuttal_disposition": parts[1].strip() if len(parts) > 1 else None}


def merge_loop_and_audit_reviews(
    referee_text: str, audit_text: str | None
) -> str:
    referee_errors = _split_named_section(referee_text, "ERRORS", "THE ONE CHANGE")
    one_change = _split_named_section(referee_text, "THE ONE CHANGE", None)
    bodies: list[str] = []
    if _count_error_items(referee_errors):
        bodies.append("Referee:\n" + referee_errors)
    if audit_text is not None:
        audit_errors = _split_named_section(audit_text, "ERRORS", None)
        if _count_error_items(audit_errors):
            bodies.append("Code audit:\n" + audit_errors)
    error_body = "\n\n".join(bodies) if bodies else "none found."
    return f"## ERRORS\n{error_body}\n\n## THE ONE CHANGE\n{one_change}\n"


def stub_review_text(round_number: int) -> str:
    errors = (
        "1. [STATUS.md] Record the offline revision so the loop transition is tested."
        if round_number == 1
        else "none found."
    )
    return (
        f"## ERRORS\n{errors}\n\n"
        "## THE ONE CHANGE\nKeep the fixture concise.\n"
    )


def stub_terminal_review_text() -> str:
    return """## Summary
This deterministic terminal review validates the offline loop.

## Scores
Soundness: 8/10 — the fixture is internally consistent
Novelty: 8/10 — novelty is outside the smoke scope
Simulation rigor: 8/10 — provenance is mechanically checked
Clarity and style: 8/10 — the fixture is deliberately plain
Readability as a paper: 8/10 — the fixture has a direct argument
Overall: 8/10; Recommendation: minor revision

## MUST-FIX
None.

## SHOULD-FIX
None.

## MINOR
None.
"""


def _stub_call_record(kind: str, started_at: str, started: float) -> dict[str, Any]:
    return {
        "started_at": started_at,
        "finished_at": utc_now(),
        "wall_time_seconds": round(time.perf_counter() - started, 3),
        "usage": dict(NULL_USAGE),
        "cost_usd": 0.0,
        "backend": "stub",
        "purpose": kind,
    }


def run_loop_referee_call(run_dir: Path, round_number: int) -> dict[str, Any]:
    ledger = load_ledger(run_dir)
    started_at = utc_now()
    started = time.perf_counter()
    if ledger["settings"].get("reviewer") == "stub":
        text = stub_review_text(round_number)
        record = _stub_call_record("loop referee", started_at, started)
    else:
        text, record = invoke_paper_review(run_dir, "loop")
        record = {"backend": "openai", **record}
    path = run_dir / "LOOP_REFEREE.md"
    path.write_text(text.rstrip() + "\n", encoding="utf-8")
    return {**record, "path": path.name, "text": text}


def run_code_audit_call(
    run_dir: Path, round_number: int, *, confirmation: bool = False,
) -> dict[str, Any]:
    ledger = load_ledger(run_dir)
    started_at = utc_now()
    started = time.perf_counter()
    if ledger["settings"].get("reviewer") == "stub":
        text = "ERRORS: none found.\n"
        record = _stub_call_record("code audit", started_at, started)
    else:
        pending = ledger["rounds"][-1].get("audit_consistency", {}) if ledger["rounds"] else {}
        input_path = pending.get("input_path")
        content = None
        if input_path:
            path = run_dir / input_path
            require_contained_path(run_dir, path)
            if file_hash(path) != pending["input_sha256"]:
                raise WaraError("Frozen audit input changed before its consistency check")
            content = json.loads(path.read_text(encoding="utf-8-sig"))["content"]
        text, record = invoke_paper_review(
            run_dir, "code_audit", audit_content=content,
            purpose_override="code audit confirmation" if confirmation else None,
        )
        record = {"backend": "openai", **record}
        record["wall_time_seconds"] = record["elapsed_seconds"]
    suffix = "_confirmation" if confirmation else ""
    path = run_dir / "review" / f"code_audit_round_{round_number}{suffix}.md"
    path.parent.mkdir(exist_ok=True)
    path.write_text(text.rstrip() + "\n", encoding="utf-8")
    (run_dir / "CODE_AUDIT.md").write_text(text.rstrip() + "\n", encoding="utf-8")
    try:
        parsed = parse_code_audit(path)
        rebuttals = next(((r.get("revision") or {}).get("rebuttals", [])
                         for r in reversed(ledger["rounds"]) if (r.get("revision") or {}).get("performed")), [])
        if rebuttals and not re.search(r"(?i)\b(?:confirm(?:ed)?|withdraw(?:n)?)\b", parsed.get("rebuttal_disposition") or ""):
            raise WaraError("Auditor must explicitly confirm or withdraw the rebutted ERROR")
    except Exception as exc:
        ledger = load_ledger(run_dir)
        failures = mark_preserved_response_invalid(
            ledger, "code audit confirmation" if confirmation else "code audit", exc)
        atomic_json(run_dir / "ledger.json", ledger)
        commit_all(run_dir, f"round {round_number} code audit (unparsed)")
        raise WaraError(
            f"Code-audit output was unparsable (format failure {failures}/2); "
            "one fresh automatic retry is allowed after the first failure."
        ) from exc
    return {**record, **parsed, "path": path.relative_to(run_dir).as_posix(), "text": text}


def run_terminal_review_call(run_dir: Path) -> dict[str, Any]:
    ledger = load_ledger(run_dir)
    started_at = utc_now()
    started = time.perf_counter()
    if ledger["settings"].get("reviewer") == "stub":
        text = stub_terminal_review_text()
        record = _stub_call_record("terminal review", started_at, started)
    else:
        text, record = invoke_paper_review(run_dir, "terminal")
        record = {"backend": "openai", **record}
    path = run_dir / "TERMINAL_REVIEW.md"
    path.write_text(text.rstrip() + "\n", encoding="utf-8")
    try:
        parsed = parse_review(path)
    except Exception as exc:
        ledger = load_ledger(run_dir)
        failures = mark_preserved_response_invalid(ledger, "terminal", exc)
        atomic_json(run_dir / "ledger.json", ledger)
        commit_all(run_dir, "terminal review (unparsed)")
        raise WaraError(
            f"Terminal review was unparsable (format failure {failures}/2); one "
            "fresh automatic retry is allowed after the first failure."
        ) from exc
    return {**record, **parsed, "path": path.name}


def code_audit_required(
    run_dir: Path, round_number: int, previous_commit: str, paper_commit: str
) -> bool:
    if round_number == 1:
        return True
    return sim_semantic_hash(run_dir, previous_commit) != sim_semantic_hash(run_dir, paper_commit)


def sim_sources_at(run_dir: Path, commit: str) -> dict[str, str]:
    from tools.review import _SIM_BINARY_SUFFIXES
    sources = {}
    for name in git(run_dir, "ls-tree", "-r", "--name-only", commit, "--", "sim").splitlines():
        if Path(name).suffix.lower() in _SIM_BINARY_SUFFIXES or "__pycache__" in Path(name).parts:
            continue
        try:
            sources[name] = git(run_dir, "show", f"{commit}:{name}")
        except UnicodeDecodeError:
            continue
    return sources


def sim_semantic_hash(run_dir: Path, commit: str) -> str:
    from tools.review import semantic_hash
    return semantic_hash(sim_sources_at(run_dir, commit))


def audit_error_files(item: str, known_paths: set[str] | None = None) -> set[str]:
    names = set(re.findall(r"(?<![\w/])(?:[\w.-]+/)*[\w.-]+\.(?:py|json|tex|m|jl|r|c|h|cpp|sh)\b", item, re.I))
    resolved = set()
    for name in names:
        matches = [p for p in known_paths or () if p == name or p.endswith("/" + name)]
        resolved.add(matches[0] if len(matches) == 1 else name)
    return resolved


def effective_audit_text(audit: dict[str, Any], run_dir: Path) -> str:
    if "accepted_items" in audit:
        return "ERRORS:\n" + ("\n\n".join(audit["accepted_items"]) or "none found.") + "\n"
    path = run_dir / audit["path"]
    require_contained_path(run_dir, path)
    return path.read_text(encoding="utf-8-sig")


def consistent_code_audit(run_dir: Path, number: int) -> dict[str, Any]:
    """Checkpoint both calls; an interruption never buys the first verdict twice."""
    from tools import review as review_tool
    ledger = load_ledger(run_dir)
    entry = ledger["rounds"][-1]
    state = entry.get("audit_consistency")
    if state is None:
        digest = sim_semantic_hash(run_dir, entry["paper_commit_hash"])
        clean = next((r["code_audit"] for r in reversed(ledger["rounds"][:-1])
                      if (r.get("code_audit") or {}).get("raw_none_found")), None)
        state = {"semantic_hash": digest, "last_clean_hash": (clean or {}).get("semantic_hash"),
                 "attempts": [], "contested": False}
        if ledger["settings"].get("reviewer") != "stub":
            content = review_tool.build_code_audit_request(run_dir)
            path = run_dir / "review" / f"code_audit_round_{number}.input.json"
            atomic_json(path, {"content": content})
            state.update(input_path=path.relative_to(run_dir).as_posix(), input_sha256=file_hash(path))
        entry["audit_consistency"] = state
        atomic_json(run_dir / "ledger.json", ledger)
        commit_all(run_dir, f"round {number} audit input checkpoint")
    if not state["attempts"]:
        first = run_code_audit_call(run_dir, number)
        ledger = load_ledger(run_dir)
        state = ledger["rounds"][-1]["audit_consistency"]
        state["attempts"].append({k: v for k, v in first.items() if k != "text"})
        state["contested"] = bool(first["errors"] and state["semantic_hash"] == state["last_clean_hash"])
        mark_preserved_response_consumed(ledger, "code audit")
        atomic_json(run_dir / "ledger.json", ledger)
        commit_all(run_dir, f"round {number} audit first verdict")
    first = state["attempts"][0]
    first_items = first.get("error_items")
    if first_items is None:
        first_items = parse_code_audit(run_dir / first["path"])["error_items"]
    if state["contested"] and len(state["attempts"]) == 1:
        second = run_code_audit_call(run_dir, number, confirmation=True)
        ledger = load_ledger(run_dir)
        state = ledger["rounds"][-1]["audit_consistency"]
        state["attempts"].append({k: v for k, v in second.items() if k != "text"})
        mark_preserved_response_consumed(ledger, "code audit confirmation")
        atomic_json(run_dir / "ledger.json", ledger)
        commit_all(run_dir, f"round {number} audit confirmation verdict")
    accepted = first_items
    if state["contested"]:
        second = state["attempts"][1]
        second_items = second.get("error_items")
        if second_items is None:
            second_items = parse_code_audit(run_dir / second["path"])["error_items"]
        known_paths = set(sim_sources_at(run_dir, entry["paper_commit_hash"])) | {"main.tex", "results.json"}
        confirmed_files = set().union(*(audit_error_files(item, known_paths) for item in second_items))
        accepted = [item for item in first_items if audit_error_files(item, known_paths) & confirmed_files]
    rejected = [item for item in first_items if item not in accepted]
    result = {**first, "semantic_hash": state["semantic_hash"], "contested": state["contested"],
              "raw_none_found": state["attempts"][-1]["errors"] == 0, "attempts": state["attempts"],
              "accepted_items": accepted, "disputed_items": rejected,
              "errors": len(accepted), "errors_text": "\n\n".join(accepted) or "none found.",
              "disposition": "audit disagreement" if rejected else ("confirmed" if accepted else "none found")}
    result["text"] = effective_audit_text(result, run_dir)
    result["elapsed_seconds"] = round(sum(
        float(a.get("elapsed_seconds", a.get("wall_time_seconds", 0)))
        for a in state["attempts"]), 3)
    result["wall_time_seconds"] = result["elapsed_seconds"]
    result["audit_attempt_cost_usd"] = sum(float(a.get("cost_usd") or 0) for a in state["attempts"])
    if state["contested"]:
        ledger = load_ledger(run_dir)
        events = ledger.setdefault("audit_events", [])
        if not any(e["round"] == number for e in events):
            events.append({"round": number, "event": result["disposition"],
                           "contested": True, "disputed_items": rejected,
                           "paths": [a["path"] for a in state["attempts"]]})
            atomic_json(run_dir / "ledger.json", ledger)
            commit_all(run_dir, f"round {number} audit consistency resolved")
    return result


def previous_paper_commit(ledger: dict[str, Any]) -> str:
    reviewed = [item for item in ledger["rounds"] if item.get("paper_commit_hash")]
    if reviewed:
        return reviewed[-1]["paper_commit_hash"]
    provision = ledger.get("provision", {}).get("commit_hash")
    if not provision:
        raise WaraError("Ledger does not contain the provision commit hash")
    return provision


def active_round(ledger: dict[str, Any], number: int) -> dict[str, Any]:
    if ledger["rounds"] and ledger["rounds"][-1].get("number") == number:
        entry = ledger["rounds"][-1]
        if entry.get("review") is not None:
            raise WaraError(f"Round {number} is already reviewed")
        return entry
    entry = {
        "number": number,
        "started_at": utc_now(),
        "finished_at": None,
        "wall_time_seconds": None,
        "paper_commit_hash": None,
        "gates": {"attempts": [], "fixes_used": 0, "final_passed": None},
        "code_audit": None,
        "review": None,
        "decision": None,
        "revision": None,
    }
    ledger["rounds"].append(entry)
    return entry


def round_elapsed_seconds(entry: dict[str, Any], until: str) -> float:
    """Durable end-to-end wall time, including API calls and any resume gap."""
    return round(max(0.0, (datetime.fromisoformat(until)
                          - datetime.fromisoformat(entry["started_at"])).total_seconds()), 3)


def print_gate_failures(payload: dict[str, Any]) -> None:
    for item in payload["gates"]:
        status = "PASS" if item.get("ok") else "FAIL"
        details = item.get("details") or []
        summary = details[0] if isinstance(details, list) and details else ""
        print(f"{status} {item.get('name')}: {summary}".rstrip())


def completed_revisions(ledger: dict[str, Any]) -> int:
    # Derive from durable executor records, including when resuming an older
    # ledger. Gate repairs and referee calls never consume revision slots.
    return sum(
        bool((entry.get("revision") or {}).get("performed"))
        for entry in ledger["rounds"]
    )


def normalize_error_identity(text: str) -> str:
    """Ignore list decoration and whitespace, never wording, case, or punctuation."""
    text = re.sub(r"^(?:[-*]|\d+\.)[ \t]+", "", text.strip(), count=1)
    return re.sub(r"\s+", " ", text).strip()


def _existing_results_unchanged(before: Any, after: Any) -> bool:
    if type(before) is not type(after):
        return False
    if isinstance(before, dict):
        return all(k in after and _existing_results_unchanged(v, after[k]) for k, v in before.items())
    if isinstance(before, list):
        return len(after) >= len(before) and all(
            _existing_results_unchanged(v, after[i]) for i, v in enumerate(before))
    return before == after


def rebuttal_invariant_changes(run_dir: Path, previous_commit: str, previous: Any, results: Any) -> list[str]:
    """All committed sim files participate, including old checks and binary data."""
    from tools.review import semantic_hash
    tree = git(run_dir, "ls-tree", "-rz", previous_commit, "--", "sim")
    baseline = {}
    for item in tree.split("\0"):
        if item:
            info, name = item.split("\t", 1)
            baseline[name] = info.split()
    changed = []
    for name, (mode, kind, oid) in baseline.items():
        path = run_dir / name
        if path.is_symlink() or not path.is_file() or kind != "blob" or mode not in {"100644", "100755"}:
            changed.append(name)
            continue
        require_contained_path(run_dir, path)
        old = subprocess.run(["git", "--no-replace-objects", "cat-file", "blob", oid],
                             cwd=run_dir, check=True, capture_output=True).stdout
        current = path.read_bytes()
        if path.suffix.casefold() == ".py":
            try:
                equal = semantic_hash({name: old.decode("utf-8")}) == semantic_hash({name: current.decode("utf-8")})
            except (UnicodeError, SyntaxError, ValueError, tokenize.TokenError):
                equal = old == current
        else:
            equal = old == current
        if not equal:
            changed.append(name)
    sim = run_dir / "sim"
    if sim.is_symlink():
        changed.append("sim/")
    else:
        for path in sim.rglob("*"):
            name = path.relative_to(run_dir).as_posix()
            if name not in baseline and (path.is_file() or path.is_symlink()):
                if path.is_symlink() or not name.startswith("sim/checks/"):
                    changed.append(name)
    if not _existing_results_unchanged(previous, results):
        changed.append("results.json")
    return sorted(set(changed))


def collect_rebuttals(
    run_dir: Path, previous_commit: str, review: dict[str, Any], *,
    classification: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Validate recorded execution evidence; never run untrusted checks in the controller."""
    classification = classification if classification is not None else {}
    classification.update(classification="not_contested", changed_files=[], errors=[])
    path = run_dir / "results.json"
    results = {}
    if path.exists():
        require_contained_path(run_dir, path)
        results = json.loads(path.read_text(encoding="utf-8-sig"))
    records = results.get("rebuttal_checks", []) if isinstance(results, dict) else []
    previous_raw = git(run_dir, "show", f"{previous_commit}:results.json", check=False)
    previous = json.loads(previous_raw) if previous_raw else {}
    old_records = previous.get("rebuttal_checks", []) if isinstance(previous, dict) else []
    if not isinstance(records, list):
        raise WaraError("rebuttal_checks must be a list of executed checks")
    new = [item for item in records if item not in old_records]
    status_path = run_dir / "STATUS.md"
    status = status_path.read_text(encoding="utf-8-sig") if status_path.exists() else ""
    old_status = git(run_dir, "show", f"{previous_commit}:STATUS.md", check=False)
    added_status = "\n".join(line for line in status.splitlines() if line not in old_status.splitlines())
    added_status = "\n".join(line for line in added_status.splitlines() if not re.search(
        r"(?i)\b(?:no|not|never|without)\b.*\b(?:contest(?:ed|ing)?|rebuttal)\b", line))
    contest_claimed = bool(re.search(r"(?i)\b(?:contest(?:ed|ing)?|rebut(?:tal|ted)?)\b.{0,100}\bERROR\b|\bERROR\b.{0,100}\b(?:contest(?:ed)?|rebuttal)\b", added_status))
    if not new and not contest_claimed:
        return []
    changed = rebuttal_invariant_changes(run_dir, previous_commit, previous, results)
    if changed:
        classification.update(classification="contest_not_accepted", reason="computation changed",
                              changed_files=changed, revision_kind="fix", errors=[
            {"error_raw": item.get("error"),
             "error_normalized": normalize_error_identity(item["error"]) if isinstance(item.get("error"), str) else None,
             "classification": "contest_not_accepted", "reason": "computation changed"}
            for item in new if isinstance(item, dict)])
        return []
    if not new:
        raise WaraError("Contesting an ERROR without a new executed rebuttal check is not permitted")
    errors = review.get("error_items") or original_error_items(review.get("errors_text", ""))
    validated = []
    for item in new:
        if not isinstance(item, dict) or not {"error", "check", "command", "exit_code", "stdout"} <= item.keys():
            raise WaraError("Rebuttal requires error, check, command, exit_code, and stdout")
        if not isinstance(item["error"], str):
            raise WaraError("Rebuttal ERROR identity must be text")
        normalized = normalize_error_identity(item["error"])
        matches = [error for error in errors if normalize_error_identity(error) == normalized]
        if not normalized or not matches:
            raise WaraError("Rebuttal must equal a normalized ERROR from the preceding review")
        relative = Path(str(item["check"]))
        if relative.is_absolute() or ".." in relative.parts or relative.parts[:2] != ("sim", "checks"):
            raise WaraError("Rebuttal check must be under sim/checks/")
        check_path = run_dir / relative
        require_contained_path(run_dir, check_path)
        if not check_path.is_file() or check_path.is_symlink() or relative.as_posix() not in status:
            raise WaraError("Rebuttal requires a real check file cited in STATUS.md")
        command = item["command"]
        command_text = command if isinstance(command, str) else (
            " ".join(command) if isinstance(command, list) and all(isinstance(c, str) for c in command) else ""
        )
        if (type(item["exit_code"]) is not int or item["exit_code"] != 0
                or relative.as_posix() not in command_text
                or not isinstance(item["stdout"], str) or not item["stdout"].strip()):
            raise WaraError("Rebuttal requires a successful executed command and its output")
        digest = file_hash(check_path)
        if item.get("source_sha256", digest) != digest:
            raise WaraError("Rebuttal check differs from its recorded executed source")
        validated.append({**item, "error_raw": item["error"], "error_normalized": normalized,
                          "review_error_raw": matches[0],
                          "review_error_normalized": normalize_error_identity(matches[0]),
                          "source_sha256": digest,
                          "evidence_provenance": "executor_reported_execution",
                          "computation_unchanged": True})
    classification.update(classification="contest_accepted", revision_kind="contest",
                          errors=[{"error_raw": item["error_raw"], "error_normalized": item["error_normalized"],
                                   "review_error_raw": item["review_error_raw"]} for item in validated])
    return validated


def improvement_state(ledger: dict[str, Any]) -> None:
    """REPEAT identifies a chain; N counts actual executor declines, not repeats."""
    chains: dict[int, dict[str, Any]] = {}
    previous_id = None
    repeats = 0
    for entry in ledger["rounds"]:
        review = entry.get("review")
        if not review:
            continue
        repeat = bool(review.get("repeat"))
        repeats += int(repeat)
        chain_id = previous_id if repeat and previous_id is not None else entry["number"]
        review["improvement_id"] = chain_id
        chain = chains.setdefault(chain_id, {"improvement_id": chain_id, "declined_rounds": 0})
        chain["text"] = review.get("one_change_raw", review.get("one_change", ""))
        revision = entry.get("revision") or {}
        disposition = revision.get("one_change_disposition")
        if disposition == "declined":
            chain["declined_rounds"] += 1
            chain["unresolved"] = True
        elif disposition == "adopted":
            chain["unresolved"] = False
        previous_id = chain_id
    ledger["one_change_repeat_count"] = repeats
    ledger["unresolved_improvements"] = [c for c in chains.values() if c.get("unresolved")]


def revision_disposition(before: str, after: str) -> dict[str, Any]:
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", after) if p.strip()]
    old_paragraphs = [p.strip() for p in re.split(r"\n\s*\n", before) if p.strip()]
    for old in old_paragraphs:
        if old in paragraphs:
            paragraphs.remove(old)
    for paragraph in reversed(paragraphs):
        if re.search(r"(?i)THE ONE CHANGE[ \t]*(?:was[ \t]+)?declined\b|declined[ \t]+THE ONE CHANGE\b", paragraph):
            return {"one_change_disposition": "declined", "one_change_reason": paragraph}
        if re.search(r"(?i)THE ONE CHANGE[ \t]*(?:was[ \t]+)?adopted\b|adopted[ \t]+THE ONE CHANGE\b", paragraph):
            return {"one_change_disposition": "adopted", "one_change_reason": paragraph}
    return {"one_change_disposition": "not_recorded"}


def perform_pending_revision(run_dir: Path, smoke_output: bool) -> None:
    ledger = load_ledger(run_dir)
    if ledger["state"] != "revision_pending":
        return
    if not ledger["rounds"]:
        raise WaraError("revision_pending ledger has no reviewed round")
    if completed_revisions(ledger) >= int(ledger["settings"]["max_rounds"]):
        raise WaraError("revision_pending ledger has exhausted its revision limit")
    previous_commit = git_head(run_dir)
    status_path = run_dir / "STATUS.md"
    status_before = status_path.read_text(encoding="utf-8-sig") if status_path.exists() else ""
    execution = run_executor(
        run_dir, REVISION_MESSAGE, not bool(ledger["settings"].get("smoke"))
    )
    _accept_revision_result(run_dir, execution, previous_commit, status_before, smoke_output)


def accept_returned_revision(
    run_dir: Path, execution: dict[str, Any], *, expected_head: str,
    guard_snapshot: dict[str, Any],
) -> None:
    """Operator-authorized recovery after a successful, guard-checked executor return.

    The operator verifies historical return evidence and committed controls,
    then captures a fresh guard snapshot. This entry point rechecks that
    snapshot and the normal acceptance rules; it never invokes an executor.
    """
    run_dir = validate_run_path(run_dir)
    if guard_snapshot.get("head") != expected_head or git_head(run_dir) != expected_head:
        raise WaraError("Returned revision does not match its expected review checkpoint")
    verify_executor_guard(run_dir, guard_snapshot)
    if not execution.get("recovery"):
        raise WaraError("Returned revision requires operator recovery provenance")
    status_before = git(run_dir, "show", f"{expected_head}:STATUS.md", check=False)
    _accept_revision_result(run_dir, execution, expected_head, status_before, False)


def _accept_revision_result(
    run_dir: Path, execution: dict[str, Any], previous_commit: str,
    status_before: str, smoke_output: bool,
) -> None:
    """Shared acceptance/checkpoint path for fresh and authorized returned results."""
    ledger = load_ledger(run_dir)
    if ledger["state"] != "revision_pending" or not ledger["rounds"]:
        raise WaraError("No pending reviewed revision to accept")
    if completed_revisions(ledger) >= int(ledger["settings"]["max_rounds"]):
        raise WaraError("revision_pending ledger has exhausted its revision limit")
    if git_head(run_dir) != previous_commit:
        raise WaraError("Revision checkpoint changed before acceptance")
    entry = ledger["rounds"][-1]
    round_number = entry["number"]
    status_path = run_dir / "STATUS.md"
    classification: dict[str, Any] = {}
    rebuttals = collect_rebuttals(run_dir, previous_commit, entry["review"], classification=classification)
    disposition = revision_disposition(status_before, status_path.read_text(encoding="utf-8-sig") if status_path.exists() else "")
    entry["revision"] = {
        "performed": True,
        "message_sha256": hashlib.sha256(REVISION_MESSAGE.encode()).hexdigest(),
        **execution,
        **disposition,
        "rebuttals": rebuttals,
        "rebuttal_classification": classification,
    }
    improvement_state(ledger)
    entry["finished_at"] = utc_now()
    entry["wall_time_seconds"] = round_elapsed_seconds(entry, entry["finished_at"])
    ledger["state"] = "gates_pending"
    ledger["revision_count"] = completed_revisions(ledger)
    ledger["next_round"] = round_number + 1
    atomic_json(run_dir / "ledger.json", ledger)
    commit_all(run_dir, f"round {round_number}")
    if smoke_output:
        print(f"SMOKE revise round={round_number} PASS")


def perform_review_round(run_dir: Path, smoke_output: bool) -> bool:
    ledger = load_ledger(run_dir)
    check_only = ledger["state"] == "gates_failed"
    if check_only:
        # Called only by an explicit operator resume. Never purchase a repair.
        ensure_clean(run_dir)
    number = int(ledger["next_round"])
    max_revisions = int(ledger["settings"]["max_rounds"])
    entry = active_round(ledger, number)
    prior_commit = previous_paper_commit(ledger)
    if check_only:
        ledger.setdefault("audit_events", []).append({
            "type": "operator_gate_recheck", "reason": "gate check corrected (spec 5 B)",
            "at": utc_now(), "round": number, "manuscript_commit": git_head(run_dir),
            "fixes_used": int(entry["gates"]["fixes_used"]),
        })
    if ledger["state"] == "review_pending":
        if entry["gates"].get("final_passed") is None:
            raise WaraError("review_pending round has no completed gate outcome")
        paper_commit = git_head(run_dir)
    else:
        current_content_commit = git_head(run_dir)
        if ledger.get("initial_execution") and not ledger["initial_execution"].get(
            "commit_hash"
        ):
            ledger["initial_execution"]["commit_hash"] = current_content_commit
        if number > 1 and ledger["rounds"][-2].get("revision", {}).get("performed"):
            ledger["rounds"][-2]["revision"].setdefault(
                "commit_hash", current_content_commit
            )

        while True:
            log_stage(run_dir, "gates", f"round {number} gate attempt started")
            gate_result = run_gates(run_dir)
            log_stage(
                run_dir,
                "gates",
                f"round {number} gate attempt {'passed' if gate_result['ok'] else 'failed'}",
            )
            entry["gates"]["attempts"].append(
                {
                    "attempt": len(entry["gates"]["attempts"]),
                    "passed": bool(gate_result["ok"]),
                    "wall_time_seconds": gate_result["wall_time_seconds"],
                    "checks": gate_result["gates"],
                }
            )
            evidence_checks = [g for g in gate_result["gates"] if g.get("name") == "evidence"]
            for check in evidence_checks:
                record_evidence_gate(run_dir, ledger, number, len(entry["gates"]["attempts"]) - 1, check)
            failed_evidence = [g for g in evidence_checks if not g.get("ok")]
            if failed_evidence:
                ledger["state"] = "evidence_failed"
                atomic_json(run_dir / "ledger.json", ledger)
                commit_all(run_dir, f"round {number} evidence gate failed")
                raise WaraError("\n".join("EVIDENCE: " + str(detail) for g in failed_evidence
                    for detail in (g.get("details") or [g.get("summary", "evidence gate failed")])) +
                    "\nOperator decision required; Phase A verification record preserved; no executor repair attempted.")
            if gate_result["ok"]:
                entry["gates"]["final_passed"] = True
                report_path = run_dir / "gate_report.md"
                if report_path.exists():
                    report_path.unlink()
                break

            entry["gates"]["final_passed"] = False
            (run_dir / "gate_report.md").write_text(
                gate_report(gate_result), encoding="utf-8"
            )
            fixes_used = int(entry["gates"]["fixes_used"])
            if check_only or fixes_used >= MAX_GATE_FIXES:
                break
            execution = run_executor(
                run_dir,
                GATE_FIX_MESSAGE,
                not bool(ledger["settings"].get("smoke")),
            )
            # Protocol repair checkpoints are written by the controller while
            # the round's gate bookkeeping is still in this local ledger.
            if "protocol_edit_rejected" in load_ledger(run_dir):
                ledger["protocol_edit_rejected"] = load_ledger(run_dir)["protocol_edit_rejected"]
            fixes_used += 1
            entry["gates"]["fixes_used"] = fixes_used
            entry["gates"].setdefault("fix_executions", []).append(execution)
            atomic_json(run_dir / "ledger.json", ledger)
            fix_commit = commit_all(run_dir, f"round {number} gate-fix {fixes_used}")
            entry["gates"]["fix_executions"][-1]["commit_hash"] = fix_commit

        if smoke_output:
            gate_label = "PASS" if entry["gates"]["final_passed"] else "FAIL"
            print(f"SMOKE gates round={number} {gate_label}")
        else:
            print_gate_failures(gate_result)

        if entry["gates"]["final_passed"] is not True:
            ledger["state"] = "gates_failed"
            ledger["terminal"] = None
            atomic_json(run_dir / "ledger.json", ledger)
            commit_all(run_dir, f"round {number} gates failed")
            if check_only:
                raise WaraError("Operator gate recheck failed; no executor called and repair budget unchanged. "
                                "Inspect gate_report.md; no reviewer or terminal review was called.")
            raise WaraError(
                f"Round {number} mechanical gates still fail after {MAX_GATE_FIXES} executor "
                "repair attempts. No reviewer or terminal review was called. "
                "Inspect gate_report.md, make and commit an operator-approved "
                "repair inside the run, then resume the same run."
            )

        # The gate stage always changes ledger.json and can also rebuild
        # main.pdf or gate_report.md. Commit it as a resumable checkpoint.
        ledger["state"] = "review_pending"
        atomic_json(run_dir / "ledger.json", ledger)
        paper_commit = commit_all(run_dir, f"round {number} gates")
    entry["gates"]["commit_hash"] = paper_commit
    entry["paper_commit_hash"] = paper_commit
    atomic_json(run_dir / "ledger.json", ledger)

    if ledger["settings"].get("reviewer") == "disabled":
        entry["review"] = None
        entry["code_audit"] = {"performed": False, "reason": "disabled_by_user"}
        entry["decision"] = {"stop": True, "reason": "review_disabled"}
        entry["finished_at"] = utc_now()
        ledger["state"] = "complete_unreviewed"
        ledger["terminal"] = {
            "round": number, "reason": "review_disabled",
            "paper_commit_hash": paper_commit, "terminal_review": None,
            "scientific_review_performed": False,
        }
        atomic_json(run_dir / "ledger.json", ledger)
        commit_all(run_dir, "mechanical gates passed; external review not performed")
        return True

    audit_run: dict[str, Any] | None = None
    existing_audit = entry.get("code_audit")
    if isinstance(existing_audit, dict):
        if existing_audit.get("path") or "accepted_items" in existing_audit:
            audit_run = {
                **existing_audit,
                "text": effective_audit_text(existing_audit, run_dir),
            }
    elif (entry.get("audit_consistency") or code_audit_required(run_dir, number, prior_commit, paper_commit)
          or (number > 1 and (ledger["rounds"][-2].get("revision") or {}).get("rebuttals"))):
        audit_run = consistent_code_audit(run_dir, number)
        ledger = load_ledger(run_dir)
        entry = ledger["rounds"][-1]
        entry["code_audit"] = {
            key: value for key, value in audit_run.items() if key != "text"
        }
        mark_preserved_response_consumed(ledger, "code audit")
        atomic_json(run_dir / "ledger.json", ledger)
        commit_all(run_dir, f"round {number} code audit")
    else:
        previous_audit = next((r["code_audit"] for r in reversed(ledger["rounds"][:-1]) if r.get("code_audit")), {})
        carried = previous_audit.get("accepted_items", [])
        audit_run = {"performed": False, "reason": "sim_semantic_hash_unchanged",
                     "semantic_hash": sim_semantic_hash(run_dir, paper_commit),
                     "accepted_items": carried, "errors": len(carried)}
        audit_run["text"] = effective_audit_text(audit_run, run_dir)

    referee_run = run_loop_referee_call(run_dir, number)
    audit_text = audit_run.get("text") if audit_run is not None else None
    merged = merge_loop_and_audit_reviews(referee_run["text"], audit_text)
    (run_dir / "REVIEW.md").write_text(merged, encoding="utf-8")
    try:
        parsed = parse_loop_review(run_dir / "REVIEW.md")
    except Exception as exc:
        ledger = load_ledger(run_dir)
        failures = mark_preserved_response_invalid(ledger, "loop", exc)
        atomic_json(run_dir / "ledger.json", ledger)
        commit_all(run_dir, f"round {number} review (unparsed)")
        raise WaraError(
            f"Loop referee output was unparsable (format failure {failures}/2); "
            "one fresh automatic retry is allowed after the first failure."
        ) from exc
    error_items = original_error_items(
        _split_named_section(referee_run["text"], "ERRORS", "THE ONE CHANGE")
    )
    if audit_text is not None:
        error_items.extend(original_error_items(_split_named_section(audit_text, "ERRORS", None)))
    parsed["errors"] = len(error_items)
    parsed["error_items"] = error_items

    ledger = load_ledger(run_dir)
    entry = ledger["rounds"][-1]
    referee_ledger = {
        key: value for key, value in referee_run.items() if key != "text"
    }
    entry["review"] = {**referee_ledger, **parsed}
    improvement_state(ledger)
    mark_preserved_response_consumed(ledger, "loop")
    if audit_run is None:
        entry["code_audit"] = {
            "performed": False,
            "reason": "sim_semantic_hash_unchanged",
        }
    else:
        entry["code_audit"] = {
            key: value for key, value in audit_run.items() if key != "text"
        }

    ledger["revision_count"] = completed_revisions(ledger)
    if parsed["errors"] == 0:
        reason = "zero_errors"
        stop = True
    elif ledger["revision_count"] >= max_revisions:
        reason = "max_revisions_unresolved"
        stop = True
    else:
        reason = "errors_remaining"
        stop = False
    entry["decision"] = {"stop": stop, "reason": reason}
    # The last post-revision referee is the closing check, not an additional
    # paid call on the same manuscript. It can never trigger another revision.
    entry["review"]["closing_check"] = stop
    entry["review"]["revisions_completed"] = ledger["revision_count"]
    review_finished_at = utc_now()
    entry["finished_at"] = review_finished_at if stop else None
    entry["wall_time_seconds"] = round_elapsed_seconds(entry, review_finished_at)
    if stop:
        entry["revision"] = {"performed": False}
        ledger["unresolved_errors"] = error_items
        if error_items:
            (run_dir / "review" / "UNRESOLVED.md").write_text(
                "# Unresolved errors\n\n" + "\n\n".join(error_items) + "\n",
                encoding="utf-8",
            )
        ledger["state"] = "terminal_review_pending"
        ledger["terminal"] = {
            "round": number,
            "reason": reason,
            "paper_commit_hash": paper_commit,
            "loop_errors_remaining": parsed["errors"],
            "one_change": parsed["one_change"],
            "terminal_review": None,
            "outcome_state": "errors_cleared" if not error_items else "max_revisions_unresolved",
        }
    else:
        ledger["state"] = "revision_pending"

    atomic_json(run_dir / "ledger.json", ledger)
    commit_all(run_dir, f"round {number} review")
    if smoke_output:
        print(
            f"SMOKE review round={number} ERRORS={parsed['errors']} "
            f"ONE_CHANGE={parsed['one_change']}"
        )
    if stop:
        perform_terminal_review(run_dir, smoke_output)
        if smoke_output:
            print(f"SMOKE stop reason={reason} round={number}")
    return stop


def perform_terminal_review(run_dir: Path, smoke_output: bool = False) -> None:
    ledger = load_ledger(run_dir)
    if ledger["state"] != "terminal_review_pending":
        return
    terminal_review = run_terminal_review_call(run_dir)
    ledger = load_ledger(run_dir)
    ledger["terminal"]["terminal_review"] = terminal_review
    ledger["state"] = ledger["terminal"].get(
        "outcome_state",
        "errors_cleared" if ledger["terminal"]["loop_errors_remaining"] == 0
        else "max_revisions_unresolved",
    )
    mark_preserved_response_consumed(ledger, "terminal")
    atomic_json(run_dir / "ledger.json", ledger)
    commit_all(run_dir, "terminal review")
    if smoke_output:
        print(
            "SMOKE terminal review "
            f"MUST={terminal_review['must_fix']} "
            f"SHOULD={terminal_review['should_fix']} "
            f"MINOR={terminal_review['minor']}"
        )


def validate_run_path(raw_path: Path) -> Path:
    legacy = ROOT / "runs"
    path = raw_path.expanduser()
    if not path.is_absolute() and len(path.parts) == 1:
        path = RUNS_DIR / path
        if not os.path.lexists(path):
            path = legacy / path.name
    else:
        path = ROOT / path
        # Older commands and logs use runs/<id>. Prefer an existing legacy run.
        if path.parent == legacy and not os.path.lexists(path):
            path = RUNS_DIR / path.name
    run_dir = path.resolve()
    if run_dir.parent not in {RUNS_DIR.resolve(), legacy.resolve()} or not run_dir.is_dir():
        raise WaraError(f"Expected an existing run directly under {RUNS_DIR} or {legacy}: {run_dir}")
    if not (run_dir / ".git").is_dir():
        raise WaraError(f"Run is not a Git repository: {run_dir}")
    return run_dir


def loop_run(run_dir: Path, *, smoke_output: bool = False) -> None:
    run_dir = validate_run_path(run_dir)
    ensure_clean(run_dir)
    while True:
        ledger = load_ledger(run_dir)
        state = ledger["state"]
        if state == "evidence_failed":
            raise WaraError("Evidence failed; operator decision required, no automatic repair or retry")
        if state in COMPLETED_STATES:
            if not smoke_output:
                terminal = ledger.get("terminal") or {}
                print(
                    f"Run already complete at round {terminal.get('round')}: "
                    f"{terminal.get('reason')}"
                )
            return
        if state == "initial_executor_pending":
            run_initial_executor(run_dir, git_head(run_dir))
            ensure_clean(run_dir)
            continue
        if state == "revision_pending":
            perform_pending_revision(run_dir, smoke_output)
            ensure_clean(run_dir)
            continue
        if state == "terminal_review_pending":
            perform_terminal_review(run_dir, smoke_output)
            ensure_clean(run_dir)
            return
        if state not in {"gates_pending", "gates_failed", "review_pending"}:
            raise WaraError(f"Cannot resume run in state {state!r}")
        if perform_review_round(run_dir, smoke_output):
            ensure_clean(run_dir)
            return
        ensure_clean(run_dir)


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_smoke(run_dir: Path, source_hashes: dict[str, str]) -> None:
    ledger = load_ledger(run_dir)
    if ledger["state"] != "errors_cleared" or ledger["terminal"]["reason"] != "zero_errors":
        raise WaraError("Smoke ledger did not stop on zero ERRORS")
    if ledger["terminal"]["round"] != 2 or len(ledger["rounds"]) != 2:
        raise WaraError("Smoke loop did not finish in exactly two review rounds")
    counts = [entry["review"]["errors"] for entry in ledger["rounds"]]
    if counts != [1, 0]:
        raise WaraError(f"Unexpected smoke ERRORS sequence: {counts}")
    revisions = [entry["revision"].get("performed") for entry in ledger["rounds"]]
    if revisions != [True, False]:
        raise WaraError(f"Unexpected smoke revision sequence: {revisions}")
    if any(entry["gates"]["fixes_used"] for entry in ledger["rounds"]):
        raise WaraError("Smoke unexpectedly needed a gate-fix executor call")
    if not all(entry["gates"]["final_passed"] for entry in ledger["rounds"]):
        raise WaraError("Smoke gates did not pass in both rounds")
    required_hashes = [
        ledger.get("provision", {}).get("commit_hash"),
        ledger.get("initial_execution", {}).get("commit_hash"),
        *(entry.get("paper_commit_hash") for entry in ledger["rounds"]),
        *(entry.get("gates", {}).get("commit_hash") for entry in ledger["rounds"]),
        ledger["rounds"][0].get("revision", {}).get("commit_hash"),
    ]
    if not all(re.fullmatch(r"[0-9a-f]{40}", value or "") for value in required_hashes):
        raise WaraError("Smoke ledger is missing required Git commit hashes")

    task = (run_dir / "TASK.md").read_text(encoding="utf-8-sig")
    if "EXTRA_INSTRUCTIONS" in task or task.count("SIONNA_MODE=" + ledger["settings"]["sionna_mode"]) != 1:
        raise WaraError("Smoke TASK.md placeholder substitution is incorrect")
    for name, expected in source_hashes.items():
        if file_hash(CONTRACTS_DIR / name) != expected:
            raise WaraError(f"Source contract changed during smoke: {name}")

    subjects = git(run_dir, "log", "--reverse", "--format=%s").splitlines()
    expected_subjects = [
        "provision",
        "register evaluation prerequisites",
        "register falsification protocol",
        "phase A results",
        "record post-results evidence sampling seed",
        "evidence verification passed",
        "colleague check",
        "round 0",
        "round 1 gates",
        "round 1 audit input checkpoint",
        "round 1 audit first verdict",
        "round 1 code audit",
        "round 1 review",
        "round 1",
        "round 2 gates",
        "round 2 review",
        "terminal review",
    ]
    if subjects != expected_subjects:
        raise WaraError(f"Unexpected smoke commit sequence: {subjects}")

    before_head = git_head(run_dir)
    before_ledger = file_hash(run_dir / "ledger.json")
    loop_run(run_dir, smoke_output=True)
    if git_head(run_dir) != before_head or file_hash(run_dir / "ledger.json") != before_ledger:
        raise WaraError("Completed-run resume was not idempotent")
    ensure_clean(run_dir)


def resolve_paper_profile(args: argparse.Namespace) -> tuple[str, str | None, dict[str, Any]]:
    """Resolve explicit flags before sibling metadata; legacy PDFs remain design.

    An explicit design flag discards an inherited analysis kind. An explicit
    analysis-kind overrides just that field, not the paper type. A fully explicit
    profile does not depend on a possibly stale sibling JSON file.
    """
    from tools.paper_types import validate_paper_type
    type_flag = getattr(args, "paper_type", None)
    kind_flag = getattr(args, "analysis_kind", None)
    meta: dict[str, Any] = {}
    path = None
    skeleton_arg = getattr(args, "skeleton", None)
    needs_meta = type_flag is None or (type_flag == "analysis" and kind_flag is None)
    if needs_meta and skeleton_arg and not getattr(args, "smoke", False):
        path = Path(skeleton_arg).expanduser().resolve().with_name("skeleton.json")
        if path.is_file():
            try:
                meta = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise WaraError(f"Cannot read skeleton profile: {path}: {exc}") from exc
            if not isinstance(meta, dict):
                raise WaraError(f"Skeleton metadata must be an object: {path}")
    paper_type = type_flag if type_flag is not None else meta.get("paper_type", "design")
    type_source = "flag" if type_flag is not None else ("skeleton.json" if "paper_type" in meta else "default")
    analysis_kind = kind_flag
    kind_source = "flag" if kind_flag is not None else "default"
    if kind_flag is None and paper_type == "analysis" and meta.get("paper_type") == "analysis":
        analysis_kind = meta.get("analysis_kind")
        kind_source = "skeleton.json" if "analysis_kind" in meta else "default"
    try:
        validate_paper_type(paper_type, analysis_kind)
    except ValueError as exc:
        raise WaraError(str(exc)) from exc
    sources = {"paper_type_source": type_source, "analysis_kind_source": kind_source}
    if "skeleton.json" in (type_source, kind_source):
        sources["skeleton_metadata_path"] = str(path)
    return paper_type, analysis_kind, sources


def paper_command(args: argparse.Namespace) -> None:
    paper_type, analysis_kind, profile_sources = resolve_paper_profile(args)
    config = load_config()
    defaults = config.get("defaults", {})
    runtime_settings = resolved_runtime_settings(config)
    runtime_settings.update(profile_sources)
    smoke = bool(args.smoke)
    if smoke:
        exemplars = sorted((SURVEY_DIR / "exemplars").glob("*.pdf"))
        if not exemplars:
            exemplars = sorted((ROOT / "discovery/exemplar").glob("*.pdf"))
        if not exemplars:
            raise WaraError("Smoke mode needs at least one bundled exemplar PDF")
        skeleton = exemplars[0]
        executor = "stub"
    else:
        if args.skeleton is None:
            raise WaraError("paper requires --skeleton unless --smoke is used")
        skeleton = Path(args.skeleton).expanduser().resolve()
        executor = args.executor or str(defaults.get("executor", "codex"))
    sionna_mode = args.sionna or str(defaults.get("sionna_mode", "auto"))
    max_rounds = (
        args.max_rounds
        if args.max_rounds is not None
        else int(defaults.get("max_rounds", 2))
    )
    if sionna_mode not in {"on", "off", "auto"}:
        raise WaraError("--sionna must be on, off, or auto")
    if executor not in {"codex", "claude", "stub"} or (executor == "stub" and not smoke):
        raise WaraError("--executor must be codex or claude")
    if max_rounds < 0:
        raise WaraError("--max-rounds (maximum revisions) must be nonnegative")
    if not skeleton.is_file() or skeleton.suffix.lower() != ".pdf":
        raise WaraError(f"Skeleton must be an existing PDF: {skeleton}")

    executor_runtime = None
    if not smoke:
        from tools.executor_runtime import RuntimePreflightError, paper_preflight
        if sys.platform == "linux" and executor == "codex":
            from runtime.linux import paper_preflight as sandbox_preflight
            from sandbox import SandboxError
            try:
                executor_runtime = sandbox_preflight()
            except SandboxError as exc:
                raise WaraError(str(exc)) from exc
        else:
            try:
                executor_runtime = paper_preflight(ROOT, load_config())
            except RuntimePreflightError as exc:
                raise WaraError(str(exc)) from exc
    startup_preflight: dict[str, Any] | None = None
    review_enabled = defaults.get("review_enabled", True) and not getattr(args, "no_review", False)
    if not smoke and not review_enabled:
        runtime_settings.update(reviewer="disabled", review_model=None)
    if not smoke and review_enabled:
        print("API quota/balance preflight before paper run startup", flush=True)
        startup_preflight = api_quota_preflight("paper run startup")
        validate_startup_preflight_budget(startup_preflight, runtime_settings)

    source_hashes = {
        name: file_hash(CONTRACTS_DIR / name)
        for name in ("AGENTS.md", "STYLE.md", "TASK.md")
    }
    run_dir, provision_commit = provision_paper(
        skeleton,
        sionna_mode=sionna_mode,
        executor=executor,
        max_rounds=max_rounds,
        smoke=smoke,
        runtime_settings=runtime_settings,
        startup_preflight=startup_preflight,
        executor_runtime=executor_runtime,
        paper_type=paper_type,
        analysis_kind=analysis_kind,
    )
    if smoke:
        print("SMOKE provision PASS")
    else:
        print(f"Provisioned {run_dir}")
    if smoke:
        # Exercise loop recovery from the first durable provision checkpoint.
        loop_run(run_dir, smoke_output=True)
    else:
        run_initial_executor(run_dir, provision_commit)
        loop_run(run_dir, smoke_output=False)
    if smoke:
        verify_smoke(run_dir, source_hashes)
        print(f"SMOKE PASS run={run_dir}")
    else:
        terminal = load_ledger(run_dir)["terminal"]
        print(
            f"Paper run stopped at round {terminal['round']}: {terminal['reason']}"
        )


LIBRARY_FIELDS = {
    "id",
    "source",
    "title",
    "authors",
    "venue",
    "year",
    "month",
    "abstract",
    "url",
    "topics",
    "added_by_run",
    "added_date",
}
LIBRARY_OPTIONAL_FIELDS = {
    "assumptions",
    "claims",
    "open_problems",
    "baselines_used",
}


def parse_library_bytes(raw: bytes, path: Path) -> list[dict[str, Any]]:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise WaraError(f"Shared library is not UTF-8: {path}: {exc}") from exc
    records: list[dict[str, Any]] = []
    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        try:
            record = json.loads(raw_line)
        except json.JSONDecodeError as exc:
            raise WaraError(f"Invalid library JSON on line {line_number}: {exc}") from exc
        if (
            not isinstance(record, dict)
            or not LIBRARY_FIELDS.issubset(record)
            or not set(record).issubset(LIBRARY_FIELDS | LIBRARY_OPTIONAL_FIELDS)
        ):
            raise WaraError(
                f"Library record on line {line_number} does not match the fixed schema"
            )
        string_fields = (
            "id",
            "title",
            "venue",
            "abstract",
            "url",
            "added_by_run",
            "added_date",
        )
        if any(
            not isinstance(record.get(field), str) or not record[field].strip()
            for field in string_fields
        ):
            raise WaraError(f"Invalid library record on line {line_number}")
        if record.get("source") not in {"arxiv", "doi"}:
            raise WaraError(f"Invalid library source on line {line_number}")
        for field in ("authors", "topics"):
            values = record.get(field)
            if (
                not isinstance(values, list)
                or not values
                or any(not isinstance(value, str) or not value.strip() for value in values)
            ):
                raise WaraError(
                    f"Invalid library {field} list on line {line_number}"
                )
        for field in LIBRARY_OPTIONAL_FIELDS:
            if field not in record:
                continue
            values = record[field]
            if not isinstance(values, list) or any(
                not isinstance(value, str) or not value.strip() for value in values
            ):
                raise WaraError(
                    f"Invalid optional library {field} list on line {line_number}"
                )
        year = record.get("year")
        month = record.get("month")
        if isinstance(year, bool) or not isinstance(year, int) or not 1800 <= year <= date.today().year + 1:
            raise WaraError(f"Invalid library year on line {line_number}")
        if isinstance(month, bool) or not isinstance(month, int) or not 1 <= month <= 12:
            raise WaraError(f"Invalid library month on line {line_number}")
        try:
            date.fromisoformat(record["added_date"])
        except ValueError as exc:
            raise WaraError(
                f"Invalid library added_date on line {line_number}"
            ) from exc
        if not re.match(r"^https?://", record["url"], re.IGNORECASE):
            raise WaraError(f"Invalid library URL on line {line_number}")
        records.append(record)
    ids = [str(record["id"]) for record in records]
    if len(ids) != len(set(ids)):
        raise WaraError(f"Library contains duplicate paper IDs: {path}")
    return records


def validate_library_append(before: bytes, after: bytes, path: Path) -> tuple[int, int]:
    if not after.startswith(before):
        raise WaraError(f"Shared library was rewritten instead of appended: {path}")
    records = parse_library_bytes(after, path)
    before_count = len(parse_library_bytes(before, path))
    return before_count, len(records)


def _lock_library_stream(stream: Any) -> None:
    if os.name == "nt":
        import msvcrt

        stream.seek(0, os.SEEK_END)
        if stream.tell() == 0:
            stream.write(b"\0")
            stream.flush()
        stream.seek(0)
        msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
        return
    import fcntl

    fcntl.flock(stream.fileno(), fcntl.LOCK_EX)


def _unlock_library_stream(stream: Any) -> None:
    if os.name == "nt":
        import msvcrt

        stream.seek(0)
        msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        return
    import fcntl

    fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def merge_staged_library(
    baseline: bytes,
    staged: bytes,
    shared_path: Path,
    expected_run_id: str | None = None,
) -> tuple[int, int, int]:
    """Validate a run-local append and merge it under an advisory lock."""

    baseline_records = parse_library_bytes(baseline, shared_path)
    validate_library_append(baseline, staged, shared_path)
    staged_records = parse_library_bytes(staged, shared_path)
    staged_new = staged_records[len(baseline_records) :]
    if expected_run_id is not None:
        bad_provenance = [
            str(record["id"])
            for record in staged_new
            if record["added_by_run"] != expected_run_id
        ]
        if bad_provenance:
            raise WaraError(
                "Staged library records have the wrong added_by_run value: "
                + ", ".join(bad_provenance)
            )
    lock_path = shared_path.with_name(f".{shared_path.name}.lock")
    with lock_path.open("a+b") as lock_stream:
        _lock_library_stream(lock_stream)
        try:
            current = shared_path.read_bytes()
            if not current.startswith(baseline):
                raise WaraError(
                    "Shared library changed non-append-only while the survey was running"
                )
            current_records = parse_library_bytes(current, shared_path)
            existing_ids = {str(record["id"]) for record in current_records}
            accepted = [
                record for record in staged_new if str(record["id"]) not in existing_ids
            ]
            if accepted:
                suffix = bytearray()
                if current and not current.endswith(b"\n"):
                    suffix.extend(b"\n")
                for record in accepted:
                    suffix.extend(
                        json.dumps(
                            record, ensure_ascii=False, separators=(",", ":")
                        ).encode("utf-8")
                        + b"\n"
                    )
                fd, raw_temp = tempfile.mkstemp(
                    prefix=f".{shared_path.name}.", dir=shared_path.parent
                )
                temp_path = Path(raw_temp)
                try:
                    with os.fdopen(fd, "wb") as stream:
                        stream.write(current)
                        stream.write(suffix)
                        stream.flush()
                        os.fsync(stream.fileno())
                    os.chmod(temp_path, shared_path.stat().st_mode)
                    os.replace(temp_path, shared_path)
                    if os.name != "nt":
                        directory_fd = os.open(shared_path.parent, os.O_RDONLY)
                        try:
                            os.fsync(directory_fd)
                        finally:
                            os.close(directory_fd)
                finally:
                    if temp_path.exists():
                        temp_path.unlink()
            after_records = parse_library_bytes(shared_path.read_bytes(), shared_path)
        finally:
            _unlock_library_stream(lock_stream)
    return len(baseline_records), len(after_records), len(accepted)


def require_contained_path(run_dir: Path, path: Path, *, directory: bool = False) -> None:
    run_root = run_dir.resolve()
    try:
        relative = path.absolute().relative_to(run_dir.absolute())
    except ValueError as exc:
        raise WaraError(f"Run artifact is outside the run: {path}") from exc
    cursor = run_root
    for part in relative.parts:
        cursor = cursor / part
        if cursor.is_symlink():
            raise WaraError(f"Run artifact path contains a symlink: {path}")
    try:
        resolved = path.resolve(strict=True)
        resolved.relative_to(run_root)
    except (OSError, ValueError) as exc:
        raise WaraError(f"Run artifact escapes the run: {path}") from exc
    if directory and not path.is_dir():
        raise WaraError(f"Expected survey directory: {path}")
    if not directory and not path.is_file():
        raise WaraError(f"Expected survey file: {path}")
    if not directory and path.stat().st_nlink > 1:
        raise WaraError(f"Survey deliverable is hard-linked: {path}")


def validate_survey_deliverables(
    run_dir: Path, *, expected_count: int | None = 20
) -> None:
    required = [
        run_dir / "00_overall_report.pdf",
        run_dir / "00_overall_report.tex",
        run_dir / "STATUS.md",
    ]
    missing = [str(path.relative_to(run_dir)) for path in required if not path.is_file()]
    ideas_dir = run_dir / "ideas"
    if ideas_dir.exists():
        require_contained_path(run_dir, ideas_dir, directory=True)
    pdfs = sorted(ideas_dir.glob("[0-9][0-9]_*.pdf")) if ideas_dir.is_dir() else []
    tex_paths = sorted(ideas_dir.glob("[0-9][0-9]_*.tex")) if ideas_dir.is_dir() else []
    texs = {path.stem for path in tex_paths}
    if expected_count is not None and len(pdfs) != expected_count:
        missing.append(
            f"ideas/: expected {expected_count} ranked PDFs, found {len(pdfs)}"
        )
    ranks = {
        int(path.name[:2])
        for path in pdfs
        if re.match(r"^[0-9]{2}_", path.name)
    }
    expected_ranks = set(range(1, len(pdfs) + 1))
    if ranks != expected_ranks:
        missing.append(
            "ideas/: ranks must be contiguous from 01 through "
            f"{len(pdfs):02d}"
        )
    unpaired = [path.name for path in pdfs if path.stem not in texs]
    if unpaired:
        missing.append("ideas/: missing TeX source for " + ", ".join(unpaired))
    for path in [*required, *pdfs, *tex_paths]:
        if path.exists() or path.is_symlink():
            require_contained_path(run_dir, path)
    empty = [
        str(path.relative_to(run_dir))
        for path in [*required, *pdfs]
        if path.is_file() and path.stat().st_size == 0
    ]
    if empty:
        missing.append("empty deliverable(s): " + ", ".join(empty))
    pdfinfo = shutil.which("pdfinfo")
    if pdfinfo:
        invalid_pdfs: list[str] = []
        for path in [required[0], *pdfs]:
            if path.is_file():
                checked = run_process([pdfinfo, str(path)], cwd=run_dir)
                if checked.returncode != 0:
                    invalid_pdfs.append(str(path.relative_to(run_dir)))
        if invalid_pdfs:
            missing.append("invalid PDF(s): " + ", ".join(invalid_pdfs))
    else:
        missing.append("pdfinfo is unavailable; survey PDFs cannot be validated")
    if missing:
        raise WaraError("Survey deliverables are incomplete:\n" + "\n".join(missing))


def extract_ranking(run_dir: Path) -> str:
    tex_path = run_dir / "00_overall_report.tex"
    if tex_path.is_file():
        text = tex_path.read_text(encoding="utf-8-sig")
        match = re.search(
            r"(?is)\\(?:section|subsection)\*?\{[^}]*(?:rank|priority)[^}]*\}(.*?)(?=\\(?:section|subsection)\*?\{|\\end\{document\})",
            text,
        )
        if match:
            rendered = re.sub(r"%.*", "", match.group(1))
            rendered = re.sub(r"\\(?:textbf|emph|textit)\{([^{}]*)\}", r"\1", rendered)
            rendered = re.sub(r"\\[A-Za-z@]+\*?(?:\[[^]]*\])?", " ", rendered)
            rendered = rendered.replace("&", " | ").replace("\\\\", "\n")
            rendered = re.sub(r"[{}]", "", rendered)
            rendered = rendered.strip()
            if rendered:
                return "Ranking:\n" + rendered
        table = re.search(
            r"(?is)(\\begin\{(?:longtable|tabularx?|tabular\*?)\}.*?"
            r"(?:rank|priority).*?\\end\{(?:longtable|tabularx?|tabular\*?)\})",
            text,
        )
        if table:
            return "Ranking (TeX):\n" + table.group(1).strip()
    raise WaraError(
        "Cannot extract a ranked list from 00_overall_report.tex; the survey "
        "is not marked complete"
    )


def survey_candidates(run_dir: Path) -> list[dict[str, Any]]:
    ideas_dir = run_dir / "ideas"
    candidates: list[dict[str, Any]] = []
    for tex_path in sorted(ideas_dir.glob("[0-9][0-9]_*.tex")):
        match = re.match(r"^(\d{2})_(.+)$", tex_path.stem)
        if match is None:
            continue
        pdf_path = tex_path.with_suffix(".pdf")
        if not pdf_path.is_file():
            raise WaraError(f"Survey candidate is missing its PDF: {pdf_path.name}")
        candidates.append(
            {
                "id": tex_path.stem,
                "rank": int(match.group(1)),
                "tex": tex_path,
                "pdf": pdf_path,
            }
        )
    return sorted(candidates, key=lambda item: (item["rank"], item["id"]))


def parse_skeleton_verdict(text: str) -> str:
    matches = re.findall(
        r"(?mi)^\s*VERDICT\s*:\s*(KILL|WEAKEN|SURVIVES)\s*$", text
    )
    if len(matches) != 1:
        raise WaraError(
            "Skeleton review must contain exactly one VERDICT: "
            "KILL | WEAKEN | SURVIVES line"
        )
    return matches[0].upper()


def validate_adversarial_response(
    text: str, record: dict[str, Any]
) -> str:
    """Require the contract's active literature search before accepting a verdict."""

    if int(record.get("web_search_calls") or 0) < 1:
        raise WaraError(
            "Skeleton adversarial review did not execute the required web search"
        )
    return parse_skeleton_verdict(text)


def parse_pairwise_decision(text: str) -> dict[str, str]:
    choice = re.findall(r"(?mi)^\s*CHOICE\s*:\s*([AB])\s*$", text)
    falsification = re.findall(
        r"(?mi)^\s*FALSIFICATION\s*:\s*([AB])\s*$", text
    )
    if len(choice) != 1 or len(falsification) != 1:
        raise WaraError(
            "Pairwise review must contain exactly one CHOICE: A|B and one "
            "FALSIFICATION: A|B line"
        )
    return {"choice": choice[0].upper(), "falsification": falsification[0].upper()}


def aggregate_pairwise_order(
    candidate_ids: list[str], decisions: list[dict[str, str]]
) -> tuple[list[str], list[dict[str, Any]]]:
    """Aggregate two order-swapped judgments per unordered candidate pair."""

    scores = {candidate_id: 0.0 for candidate_id in candidate_ids}
    records: list[dict[str, Any]] = []
    for left_index, left in enumerate(candidate_ids):
        for right in candidate_ids[left_index + 1 :]:
            pair = [
                decision
                for decision in decisions
                if {decision["candidate_a"], decision["candidate_b"]}
                == {left, right}
            ]
            if len(pair) != 2:
                raise WaraError(
                    f"Expected two order-swapped decisions for {left} vs {right}; "
                    f"found {len(pair)}"
                )
            chosen = [decision["winner"] for decision in pair]
            if chosen[0] == chosen[1]:
                winner: str | None = chosen[0]
                basis = "two concordant importance judgments"
            else:
                falsification_votes = [
                    decision["falsification_winner"] for decision in pair
                ]
                if falsification_votes[0] == falsification_votes[1]:
                    winner = falsification_votes[0]
                    basis = "stronger falsification protocol after split judgments"
                else:
                    winner = None
                    basis = "unresolved order-swapped tie"
            if winner is None:
                scores[left] += 0.5
                scores[right] += 0.5
            else:
                scores[winner] += 1.0
            records.append(
                {
                    "candidate_1": left,
                    "candidate_2": right,
                    "winner": winner,
                    "basis": basis,
                }
            )
    provisional_index = {value: index for index, value in enumerate(candidate_ids)}
    order = sorted(
        candidate_ids,
        key=lambda value: (-scores[value], provisional_index[value]),
    )
    return order, records


def write_final_survey_ranking(
    run_dir: Path,
    *,
    provisional_candidates: list[dict[str, Any]],
    verdicts: dict[str, str],
    reviewed_order: list[str],
    pair_records: list[dict[str, Any]],
) -> list[str]:
    killed = {candidate_id for candidate_id, verdict in verdicts.items() if verdict == "KILL"}
    unreviewed = [
        item["id"]
        for item in provisional_candidates
        if item["id"] not in verdicts and item["id"] not in killed
    ]
    final_order = [*reviewed_order, *unreviewed]
    review_dir = run_dir / "survey_review"
    review_dir.mkdir(exist_ok=True)
    lines = [
        "# Final pairwise ranking",
        "",
        f"Question: {PAIRWISE_QUESTION}",
        "",
        "## Final order",
        "",
    ]
    lines.extend(
        f"{index}. {candidate_id}"
        for index, candidate_id in enumerate(final_order, start=1)
    )
    lines.extend(["", "## Adversarial verdicts", ""])
    lines.extend(
        f"- {candidate_id}: {verdicts[candidate_id]}" for candidate_id in verdicts
    )
    lines.extend(["", "## Pairwise records", ""])
    for record in pair_records:
        winner = record["winner"] or "TIE"
        lines.append(
            f"- {record['candidate_1']} vs {record['candidate_2']}: "
            f"{winner} ({record['basis']})"
        )
    (review_dir / "final_ranking.md").write_text(
        "\n".join(lines).rstrip() + "\n", encoding="utf-8"
    )
    return final_order


def provision_survey(
    *,
    topic: str,
    executor: str,
    runtime_settings: dict[str, Any],
    startup_preflight: dict[str, Any],
) -> Path:
    sources = {
        name: SURVEY_DIR / name
        for name in ("SURVEY_TASK.md", "SKELETON_SPEC.md", "SKELETON_REVIEW.md")
    }
    for source in sources.values():
        if not source.is_file():
            raise WaraError(f"Missing survey contract: {source}")
    exemplar_source = SURVEY_DIR / "exemplars"
    if not exemplar_source.is_dir():
        raise WaraError(f"Missing survey exemplars: {exemplar_source}")
    library_path = LIBRARY_DIR / "papers.jsonl"
    if not library_path.is_file():
        raise WaraError(f"Missing shared library: {library_path}")
    before = library_path.read_bytes()
    records = parse_library_bytes(before, library_path)

    run_dir = unique_run_dir("survey", slugify(topic, "survey"))
    for name, source in sources.items():
        shutil.copy2(source, run_dir / name)
    shutil.copytree(exemplar_source, run_dir / "exemplars")
    staged_library = run_dir / "library" / "papers.jsonl"
    staged_library.parent.mkdir()
    staged_library.write_bytes(before)
    (run_dir / "library" / "baseline.jsonl").write_bytes(before)
    (run_dir / "SHARED_LIBRARY.md").write_text(
        "# Shared library\n\n"
        f"Run-local append target: `{staged_library.resolve()}`\n\n"
        f"Persistent shared JSONL path: `{library_path.resolve()}`\n\n"
        "The orchestrator validates and merges the appended suffix into the "
        "persistent library after the run.\n",
        encoding="utf-8",
    )
    (run_dir / ".gitignore").write_text(run_gitignore_text(), encoding="utf-8")
    control_dir = run_dir / "survey_review" / "paid_responses"
    control_dir.mkdir(parents=True)
    (control_dir / ".orchestrator_control").write_text(
        "WARA 2.0 control directory.\n", encoding="utf-8"
    )
    log_stage(
        run_dir,
        "startup",
        "survey run provisioned; review API preflight passed with "
        f"{startup_preflight['model_requested']}",
    )
    settings = {
        "executor": executor,
        "topic": topic,
        "smoke": False,
        "review_model": str(startup_preflight["model_requested"]),
        **runtime_settings,
    }
    ledger = base_ledger(run_dir, "survey", settings)
    ledger["protected_artifacts"] = {
        "exemplars": frozen_exemplar_manifest(run_dir)
    }
    ledger["model_calls"].append(startup_preflight)
    ledger["review_cost_usd"] = review_cost_total(ledger)
    ledger["library"] = {
        "path": str(library_path.resolve()),
        "baseline_sha256": hashlib.sha256(before).hexdigest(),
        "records_before": len(records),
    }
    ledger["survey"] = {
        "provisional_candidates": [],
        "leading_candidates": [],
        "adversarial": {},
        "pairwise": {},
        "final_order": [],
    }
    ledger["state"] = "survey_executor_pending"
    atomic_json(run_dir / "ledger.json", ledger)
    init_run_git(run_dir)
    provision_commit = commit_all(run_dir, "provision")
    ledger = load_ledger(run_dir)
    ledger["provision"]["commit_hash"] = provision_commit
    atomic_json(run_dir / "ledger.json", ledger)
    commit_all(run_dir, "provision recorded")
    return run_dir


def _survey_initial_execution(run_dir: Path) -> None:
    ledger = load_ledger(run_dir)
    staged_library = run_dir / "library" / "papers.jsonl"
    library_path = Path(ledger["library"]["path"])
    message = (
        f"TOPIC={ledger['settings']['topic']}\n"
        f"Append-only library for this run: {staged_library.resolve()}\n"
        f"Persistent shared library managed by the orchestrator: {library_path}\n"
        "Use the run-local append-only path instead of the contract default. "
        + SURVEY_INITIAL_MESSAGE
    )
    execution = run_executor(run_dir, message, True)
    require_contained_path(run_dir, staged_library)
    validate_survey_deliverables(run_dir, expected_count=20)
    candidates = survey_candidates(run_dir)
    if len(candidates) != 20:
        raise WaraError(f"Expected 20 provisional candidates, found {len(candidates)}")
    ledger = load_ledger(run_dir)
    ledger["initial_execution"] = execution
    ledger["survey"]["provisional_candidates"] = [item["id"] for item in candidates]
    ledger["survey"]["leading_candidates"] = [item["id"] for item in candidates[:6]]
    ledger["state"] = "survey_adversarial_pending"
    atomic_json(run_dir / "ledger.json", ledger)
    commit_all(run_dir, "survey provisional portfolio")


def _survey_adversarial_reviews(run_dir: Path) -> None:
    contract = (run_dir / "SKELETON_REVIEW.md").read_text(encoding="utf-8-sig")
    ledger = load_ledger(run_dir)
    leading = list(ledger["survey"]["leading_candidates"])
    review_dir = run_dir / "survey_review" / "adversarial"
    review_dir.mkdir(parents=True, exist_ok=True)
    effort = str(ledger["settings"]["reasoning_effort_audit"])
    for candidate_id in leading:
        ledger = load_ledger(run_dir)
        if candidate_id in ledger["survey"]["adversarial"]:
            continue
        tex_path = run_dir / "ideas" / f"{candidate_id}.tex"
        require_contained_path(run_dir, tex_path)
        user_text = (
            f"Candidate identifier: {candidate_id}\n\n"
            "===== BEGIN CANDIDATE LATEX =====\n"
            + tex_path.read_text(encoding="utf-8-sig")
            + "\n===== END CANDIDATE LATEX ====="
        )
        reply, record = invoke_text_reviewer(
            run_dir,
            purpose=f"skeleton adversarial review {candidate_id}",
            instructions=contract,
            user_text=user_text,
            reasoning_effort=effort,
            web_search=True,
            evidence_surface="candidate_latex_with_web_search",
        )
        try:
            verdict = validate_adversarial_response(reply, record)
        except Exception as exc:
            ledger = load_ledger(run_dir)
            purpose = f"skeleton adversarial review {candidate_id}"
            failures = mark_preserved_response_invalid(ledger, purpose, exc)
            atomic_json(run_dir / "ledger.json", ledger)
            commit_all(run_dir, f"adversarial verdict {candidate_id} unparsed")
            raise WaraError(
                f"Adversarial verdict {candidate_id} was contract-invalid (format "
                f"failure {failures}/2)."
            ) from exc
        output_path = review_dir / f"{candidate_id}.md"
        output_path.write_text(reply.rstrip() + "\n", encoding="utf-8")
        ledger = load_ledger(run_dir)
        ledger["survey"]["adversarial"][candidate_id] = {
            "verdict": verdict,
            "path": output_path.relative_to(run_dir).as_posix(),
            "response_id": record.get("response_id"),
        }
        mark_preserved_response_consumed(
            ledger, f"skeleton adversarial review {candidate_id}"
        )
        atomic_json(run_dir / "ledger.json", ledger)
        commit_all(run_dir, f"adversarial verdict {candidate_id} {verdict.lower()}")
    ledger = load_ledger(run_dir)
    ledger["state"] = "survey_revision_pending"
    atomic_json(run_dir / "ledger.json", ledger)
    commit_all(run_dir, "adversarial review complete")


def validate_weaken_revision(
    candidate_id: str,
    before_hashes: tuple[str, str],
    after_hashes: tuple[str, str],
) -> dict[str, str]:
    """Verify that a WEAKEN source changed and its delivered PDF was rebuilt."""

    if after_hashes[0] == before_hashes[0]:
        raise WaraError(
            f"Executor did not revise WEAKEN candidate source: {candidate_id}"
        )
    if after_hashes[1] == before_hashes[1]:
        raise WaraError(
            f"Executor did not recompile a changed WEAKEN candidate PDF: "
            f"{candidate_id}"
        )
    return {
        "tex_before_sha256": before_hashes[0],
        "tex_after_sha256": after_hashes[0],
        "pdf_before_sha256": before_hashes[1],
        "pdf_after_sha256": after_hashes[1],
    }


def _survey_apply_verdicts(run_dir: Path) -> None:
    ledger = load_ledger(run_dir)
    verdicts = {
        candidate_id: item["verdict"]
        for candidate_id, item in ledger["survey"]["adversarial"].items()
    }
    candidates_before = survey_candidates(run_dir)
    immutable_ids = {
        item["id"]
        for item in candidates_before
        if verdicts.get(item["id"]) not in {"WEAKEN", "KILL"}
    }
    immutable_hashes = {
        item["id"]: (file_hash(item["tex"]), file_hash(item["pdf"]))
        for item in candidates_before
        if item["id"] in immutable_ids
    }
    weaken_hashes = {
        item["id"]: (file_hash(item["tex"]), file_hash(item["pdf"]))
        for item in candidates_before
        if verdicts.get(item["id"]) == "WEAKEN"
    }
    report_hashes = {
        name: file_hash(run_dir / name)
        for name in ("00_overall_report.tex", "00_overall_report.pdf")
    }
    execution = run_executor(run_dir, SURVEY_REVISE_MESSAGE, True)
    for candidate_id, verdict in verdicts.items():
        tex_path = run_dir / "ideas" / f"{candidate_id}.tex"
        pdf_path = tex_path.with_suffix(".pdf")
        if verdict == "KILL" and (tex_path.exists() or pdf_path.exists()):
            raise WaraError(f"Executor did not delete KILL candidate {candidate_id}")
        if verdict != "KILL" and (not tex_path.is_file() or not pdf_path.is_file()):
            raise WaraError(f"Executor removed surviving candidate {candidate_id}")
    for candidate_id, expected_hashes in immutable_hashes.items():
        tex_path = run_dir / "ideas" / f"{candidate_id}.tex"
        pdf_path = tex_path.with_suffix(".pdf")
        if (
            not tex_path.is_file()
            or not pdf_path.is_file()
            or (file_hash(tex_path), file_hash(pdf_path)) != expected_hashes
        ):
            raise WaraError(
                "Executor changed a SURVIVES or unreviewed candidate during the "
                f"WEAKEN/KILL stage: {candidate_id}"
            )
    for name, expected_hash in report_hashes.items():
        path = run_dir / name
        if not path.is_file() or file_hash(path) != expected_hash:
            raise WaraError(
                f"Executor changed {name} before pairwise final ranking"
            )
    weaken_revisions: dict[str, dict[str, str]] = {}
    for candidate_id, before_hashes in weaken_hashes.items():
        tex_path = run_dir / "ideas" / f"{candidate_id}.tex"
        pdf_path = tex_path.with_suffix(".pdf")
        after_hashes = (file_hash(tex_path), file_hash(pdf_path))
        weaken_revisions[candidate_id] = validate_weaken_revision(
            candidate_id, before_hashes, after_hashes
        )
    ledger = load_ledger(run_dir)
    ledger["survey"]["verdict_execution"] = execution
    ledger["survey"]["weaken_revisions"] = weaken_revisions
    ledger["state"] = "survey_pairwise_pending"
    atomic_json(run_dir / "ledger.json", ledger)
    commit_all(run_dir, "survey verdict revisions")


def _pairwise_prompt(candidate_a: str, text_a: str, candidate_b: str, text_b: str) -> str:
    return f"""Compare these two candidate research problems. Answer the exact question:
\"{PAIRWISE_QUESTION}\"

Judge the problem, assuming each is solved well; do not reward prose polish or the A/B order. If their importance is otherwise tied, prefer the stronger falsification protocol. Output exactly these fields followed by at most one short paragraph; each of the first two values must be the single letter A or B:

CHOICE: <A or B>
FALSIFICATION: <A or B>
RATIONALE: <why the chosen problem matters more>

===== CANDIDATE A: {candidate_a} =====
{text_a}
===== CANDIDATE B: {candidate_b} =====
{text_b}
"""


def _survey_pairwise_reviews(run_dir: Path) -> None:
    ledger = load_ledger(run_dir)
    verdicts = {
        candidate_id: item["verdict"]
        for candidate_id, item in ledger["survey"]["adversarial"].items()
    }
    survivors = [
        candidate_id
        for candidate_id in ledger["survey"]["leading_candidates"]
        if verdicts.get(candidate_id) != "KILL"
    ]
    effort = str(ledger["settings"]["reasoning_effort_audit"])
    pair_dir = run_dir / "survey_review" / "pairwise"
    pair_dir.mkdir(parents=True, exist_ok=True)
    for left_index, left in enumerate(survivors):
        for right in survivors[left_index + 1 :]:
            for order_number, (candidate_a, candidate_b) in enumerate(
                ((left, right), (right, left)), start=1
            ):
                key = f"{left}__{right}__order_{order_number}"
                ledger = load_ledger(run_dir)
                if key in ledger["survey"]["pairwise"]:
                    continue
                text_a = (run_dir / "ideas" / f"{candidate_a}.tex").read_text(
                    encoding="utf-8-sig"
                )
                text_b = (run_dir / "ideas" / f"{candidate_b}.tex").read_text(
                    encoding="utf-8-sig"
                )
                reply, record = invoke_text_reviewer(
                    run_dir,
                    purpose=f"survey pairwise {key}",
                    instructions=(
                        "You are an independent wireless-communications research editor. "
                        "Follow the requested output exactly."
                    ),
                    user_text=_pairwise_prompt(candidate_a, text_a, candidate_b, text_b),
                    reasoning_effort=effort,
                    web_search=False,
                    evidence_surface="two_candidate_latex_texts",
                )
                try:
                    parsed = parse_pairwise_decision(reply)
                except Exception as exc:
                    ledger = load_ledger(run_dir)
                    purpose = f"survey pairwise {key}"
                    failures = mark_preserved_response_invalid(ledger, purpose, exc)
                    atomic_json(run_dir / "ledger.json", ledger)
                    commit_all(run_dir, f"pairwise decision {key} unparsed")
                    raise WaraError(
                        f"Pairwise decision {key} was unparsable (format failure "
                        f"{failures}/2)."
                    ) from exc
                winner = candidate_a if parsed["choice"] == "A" else candidate_b
                falsification_winner = (
                    candidate_a
                    if parsed["falsification"] == "A"
                    else candidate_b
                )
                output_path = pair_dir / f"{key}.md"
                output_path.write_text(reply.rstrip() + "\n", encoding="utf-8")
                ledger = load_ledger(run_dir)
                ledger["survey"]["pairwise"][key] = {
                    "candidate_a": candidate_a,
                    "candidate_b": candidate_b,
                    "winner": winner,
                    "falsification_winner": falsification_winner,
                    "path": output_path.relative_to(run_dir).as_posix(),
                    "response_id": record.get("response_id"),
                }
                mark_preserved_response_consumed(ledger, f"survey pairwise {key}")
                atomic_json(run_dir / "ledger.json", ledger)
                commit_all(run_dir, f"pairwise decision {key}")

    ledger = load_ledger(run_dir)
    decisions = list(ledger["survey"]["pairwise"].values())
    reviewed_order, pair_records = aggregate_pairwise_order(survivors, decisions)
    provisional = [
        {"id": candidate_id}
        for candidate_id in ledger["survey"]["provisional_candidates"]
    ]
    final_order = write_final_survey_ranking(
        run_dir,
        provisional_candidates=provisional,
        verdicts=verdicts,
        reviewed_order=reviewed_order,
        pair_records=pair_records,
    )
    ledger = load_ledger(run_dir)
    ledger["survey"]["final_order"] = final_order
    ledger["survey"]["pairwise_summary"] = pair_records
    ledger["state"] = "survey_report_pending"
    atomic_json(run_dir / "ledger.json", ledger)
    commit_all(run_dir, "survey pairwise ranking")


def _survey_finalize(run_dir: Path) -> None:
    ledger = load_ledger(run_dir)
    survivor_hashes = {
        item["id"]: (file_hash(item["tex"]), file_hash(item["pdf"]))
        for item in survey_candidates(run_dir)
    }
    execution = run_executor(run_dir, SURVEY_REPORT_MESSAGE, True)
    final_order = list(ledger["survey"]["final_order"])
    validate_survey_deliverables(run_dir, expected_count=len(final_order))
    expected_stems = [
        f"{index:02d}_{candidate_id.split('_', 1)[1]}"
        for index, candidate_id in enumerate(final_order, start=1)
    ]
    actual_stems = [item["id"] for item in survey_candidates(run_dir)]
    if actual_stems != expected_stems:
        raise WaraError(
            "Final idea filenames do not implement survey_review/final_ranking.md; "
            f"expected {expected_stems}, found {actual_stems}"
        )
    for original_id, final_stem in zip(final_order, expected_stems):
        tex_path = run_dir / "ideas" / f"{final_stem}.tex"
        pdf_path = tex_path.with_suffix(".pdf")
        if (file_hash(tex_path), file_hash(pdf_path)) != survivor_hashes[original_id]:
            raise WaraError(
                "Final-report executor changed skeleton content while renaming: "
                f"{original_id} -> {final_stem}"
            )
    report_source = (run_dir / "00_overall_report.tex").read_text(
        encoding="utf-8-sig", errors="replace"
    ).replace(r"\_", "_")
    order_positions = [report_source.find(stem) for stem in expected_stems]
    if any(position < 0 for position in order_positions) or order_positions != sorted(
        order_positions
    ):
        raise WaraError(
            "00_overall_report.tex does not print the final filename stems in "
            "the reviewed order"
        )
    verdicts = {
        candidate_id: item["verdict"]
        for candidate_id, item in ledger["survey"]["adversarial"].items()
    }
    for candidate_id, verdict in verdicts.items():
        identifier_at = report_source.find(candidate_id)
        if identifier_at < 0 or verdict not in report_source[identifier_at : identifier_at + 300]:
            raise WaraError(
                "00_overall_report.tex must print each original reviewed "
                f"candidate identifier with its verdict: {candidate_id} {verdict}"
            )
    for record in ledger["survey"].get("pairwise_summary", []):
        candidate_1 = str(record["candidate_1"])
        candidate_2 = str(record["candidate_2"])
        winner = str(record["winner"] or "TIE")
        pattern = re.compile(
            re.escape(candidate_1)
            + r".{0,500}"
            + re.escape(candidate_2)
            + r".{0,500}"
            + re.escape(winner),
            re.DOTALL,
        )
        if pattern.search(report_source) is None:
            raise WaraError(
                "00_overall_report.tex omits a required pairwise record: "
                f"{candidate_1} vs {candidate_2}: {winner}"
            )
    baseline_path = run_dir / "library" / "baseline.jsonl"
    staged_library = run_dir / "library" / "papers.jsonl"
    library_path = Path(ledger["library"]["path"])
    baseline = baseline_path.read_bytes()
    if hashlib.sha256(baseline).hexdigest() != ledger["library"]["baseline_sha256"]:
        raise WaraError("Survey library baseline changed inside the run")
    before_count, after_count, records_added = merge_staged_library(
        baseline,
        staged_library.read_bytes(),
        library_path,
        expected_run_id=run_dir.name,
    )
    ledger = load_ledger(run_dir)
    ledger["survey"]["report_execution"] = execution
    ledger["library"].update(
        {
            "records_before": before_count,
            "records_after": after_count,
            "records_added": records_added,
        }
    )
    ledger["state"] = "complete"
    ledger["terminal"] = {
        "reason": "adversarial_and_pairwise_complete",
        "survivor_count": len(final_order),
    }
    atomic_json(run_dir / "ledger.json", ledger)
    commit_all(run_dir, "survey final report")
    try:
        print(extract_ranking(run_dir))
    except (OSError, UnicodeError, WaraError):
        print("Ranking extraction failed; open 00_overall_report.pdf for the ranked list.")


def survey_loop(run_dir: Path) -> None:
    run_dir = validate_run_path(run_dir)
    ensure_clean(run_dir)
    while True:
        ledger = load_ledger(run_dir)
        state = ledger["state"]
        if state == "complete":
            return
        log_stage(run_dir, "survey", f"entering {state}")
        if state == "survey_executor_pending":
            _survey_initial_execution(run_dir)
        elif state == "survey_adversarial_pending":
            _survey_adversarial_reviews(run_dir)
        elif state == "survey_revision_pending":
            _survey_apply_verdicts(run_dir)
        elif state == "survey_pairwise_pending":
            _survey_pairwise_reviews(run_dir)
        elif state == "survey_report_pending":
            _survey_finalize(run_dir)
        else:
            raise WaraError(f"Cannot resume survey run in state {state!r}")
        ensure_clean(run_dir)


def survey_command(args: argparse.Namespace) -> None:
    config = load_config()
    defaults = config.get("defaults", {})
    executor = str(defaults.get("executor", "codex"))
    if executor not in {"codex", "claude"}:
        raise WaraError("Survey executor must be codex or claude")
    runtime_settings = resolved_runtime_settings(config)
    required_sources = [
        SURVEY_DIR / "SURVEY_TASK.md",
        SURVEY_DIR / "SKELETON_SPEC.md",
        SURVEY_DIR / "SKELETON_REVIEW.md",
        LIBRARY_DIR / "papers.jsonl",
    ]
    missing = [str(path) for path in required_sources if not path.is_file()]
    if not (SURVEY_DIR / "exemplars").is_dir():
        missing.append(str(SURVEY_DIR / "exemplars"))
    if missing:
        raise WaraError("Survey prerequisites are missing:\n" + "\n".join(missing))
    print("API quota/balance preflight before survey run startup", flush=True)
    startup_preflight = api_quota_preflight("survey run startup")
    validate_startup_preflight_budget(startup_preflight, runtime_settings)
    run_dir = provision_survey(
        topic=args.topic,
        executor=executor,
        runtime_settings=runtime_settings,
        startup_preflight=startup_preflight,
    )
    print(f"Provisioned {run_dir}")
    survey_loop(run_dir)


def resume_run(
    raw_path: Path,
    *,
    max_review_usd: float | None = None,
    reconcile_unknown_review_usd: float | None = None,
) -> None:
    run_dir = validate_run_path(raw_path)
    ensure_clean(run_dir)
    ledger = load_ledger(run_dir)
    verify_frozen_exemplars(run_dir, ledger)
    if reconcile_unknown_review_usd is not None:
        if (
            not math.isfinite(reconcile_unknown_review_usd)
            or reconcile_unknown_review_usd < 0
        ):
            raise WaraError("--reconcile-unknown-review-usd must be finite and nonnegative")
        unknown = unknown_review_cost_calls(ledger)
        if not unknown:
            raise WaraError("No unknown review-call cost is awaiting reconciliation")
        per_call = reconcile_unknown_review_usd / len(unknown)
        for call in unknown:
            call["cost_usd"] = per_call
            call["cost_estimate_status"] = "operator_reconciled"
        ledger.setdefault("cost_reconciliations", []).append(
            {
                "unknown_call_count": len(unknown),
                "total_usd": reconcile_unknown_review_usd,
                "timestamp_utc": utc_now(),
            }
        )
        ledger["review_cost_usd"] = review_cost_total(ledger)
        atomic_json(run_dir / "ledger.json", ledger)
        commit_all(run_dir, "unknown review cost reconciled")
        ledger = load_ledger(run_dir)
    if max_review_usd is not None:
        max_review_usd = validated_review_cap(
            max_review_usd, "--max-review-usd"
        )
        old_cap = validated_review_cap(
            ledger["settings"]["max_review_usd_per_run"]
        )
        spent = review_cost_total(ledger)
        if max_review_usd <= spent:
            raise WaraError(
                f"--max-review-usd must exceed the already spent ${spent:.4f}"
            )
        ledger["settings"]["max_review_usd_per_run"] = max_review_usd
        ledger.setdefault("budget_cap_adjustments", []).append(
            {
                "old_cap_usd": old_cap,
                "new_cap_usd": max_review_usd,
                "spent_usd": spent,
                "timestamp_utc": utc_now(),
            }
        )
        atomic_json(run_dir / "ledger.json", ledger)
        commit_all(run_dir, "review budget cap adjusted")
        ledger = load_ledger(run_dir)
    exhausted_formats = [
        purpose
        for purpose, failures in ledger.get("format_retry_failures", {}).items()
        if len(failures) >= 2
    ]
    if exhausted_formats:
        raise WaraError(
            "Reviewer format retries are exhausted; no resume preflight or paid "
            "call was made. Inspect the preserved raw responses for: "
            + ", ".join(sorted(exhausted_formats))
        )
    if ledger["state"] == "evidence_failed":
        raise WaraError("Evidence failed; operator decision required, no automatic repair or retry")
    if (ledger["state"] not in COMPLETED_STATES and not ledger["settings"].get("smoke")
            and ledger["settings"].get("reviewer") != "disabled"):
        cap = validated_review_cap(ledger["settings"]["max_review_usd_per_run"])
        spent = review_cost_total(ledger)
        pending = [
            item
            for item in ledger.get("pending_paid_responses", {}).values()
            if isinstance(item, dict)
            and item.get("consumed_at") is None
            and (not item.get("over_budget") or spent < cap)
        ]
        if pending:
            log_stage(
                run_dir,
                "resume",
                "API preflight deferred while consuming a completed paid response",
            )
        else:
            enforce_review_budget(run_dir, "resume startup")
            expected_model = str(ledger["settings"]["review_model"])
            print("API quota/balance preflight before run resume", flush=True)
            preflight = api_quota_preflight(
                "resume startup", expected_model=expected_model, run_dir=run_dir
            )
            append_model_call(run_dir, preflight)
            # Legacy initial-pending runs have no accepted executor work yet.
            # Backfill only this case; never relabel a completed historical run.
            fresh = load_ledger(run_dir)
            if fresh["state"] == "initial_executor_pending" and fresh.get("initial_execution") is None:
                identity = configured_executor_identity(fresh["settings"].get("executor"))
                for key, value in identity.items():
                    if fresh.get(key) is None:
                        fresh[key] = value
                atomic_json(run_dir / "ledger.json", fresh)
            commit_all(run_dir, "resume startup preflight")
            enforce_review_budget(run_dir, "resume dispatch")
    if ledger["run_type"] == "survey":
        survey_loop(run_dir)
    else:
        loop_run(run_dir)


def discovery_survey_command(args: argparse.Namespace) -> None:
    script = ROOT / "discovery" / "discover.py"
    completed = subprocess.run(
        [sys.executable, "-X", "utf8", str(script), args.discovery_command, *args.discovery_args],
        cwd=script.parent, check=False,
    )
    if completed.returncode:
        raise WaraError(f"Discovery exited with {completed.returncode}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="WiScientist survey/paper executor-reviewer orchestrator"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    from tools.evaluate import add_arguments as evaluation_arguments
    evaluate = subparsers.add_parser("evaluate", help="independent blind placement or human export, never a gate")
    evaluation_arguments(evaluate)

    from tools.windows_phase_b import command as phase_b_command
    phase_b = subparsers.add_parser("phase-b", help="fork old evidence with the new writing contract, without review")
    phase_b.add_argument("--source", required=True, type=Path)
    phase_b.add_argument("--prepare-only", action="store_true")
    phase_b.set_defaults(handler=phase_b_command)

    survey = subparsers.add_parser("survey", help="run bundled problem discovery")
    survey.add_argument("discovery_command", choices=("run", "smoke", "summary", "check", "retitle", "retarget", "pdf", "reference_set"))
    survey.add_argument("discovery_args", nargs=argparse.REMAINDER)
    survey.set_defaults(handler=discovery_survey_command)

    paper = subparsers.add_parser("paper", help="create and iterate a paper run")
    paper.add_argument("--paper-type", choices=("design", "analysis"),
                       help="default: sibling skeleton.json paper_type, else design")
    paper.add_argument("--analysis-kind", choices=("A1", "A2", "A3"))
    paper.add_argument("--skeleton", help="selected skeleton PDF")
    paper.add_argument("--no-review", action="store_true", help="skip all external review APIs; retain mechanical gates")
    paper.add_argument("--sionna", choices=("on", "off", "auto"))
    paper.add_argument("--executor", choices=("codex", "claude"))
    paper.add_argument("--max-rounds", type=int, help="maximum executor revisions (default: 2)")
    paper.add_argument(
        "--smoke",
        action="store_true",
        help="exercise the full local flow with stub model calls",
    )
    paper.set_defaults(handler=paper_command)

    loop = subparsers.add_parser("loop", help="resume an existing paper or survey run")
    loop.add_argument("--run", required=True, type=Path, help="run ID, absolute run directory or runs/<id>")
    loop.add_argument(
        "--max-review-usd",
        type=float,
        help="explicitly raise or replace this run's review-cost cap before resume",
    )
    loop.add_argument(
        "--reconcile-unknown-review-usd",
        type=float,
        help="record the externally verified total charge for unknown-cost calls",
    )
    loop.set_defaults(
        handler=lambda args: resume_run(
            args.run,
            max_review_usd=args.max_review_usd,
            reconcile_unknown_review_usd=args.reconcile_unknown_review_usd,
        )
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        args.handler(args)
    except (WaraError, OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.modules["wiscientist"] = sys.modules[__name__]
    raise SystemExit(main())
