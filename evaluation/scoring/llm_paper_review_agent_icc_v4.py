#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[1]
PHASE2_SCRIPTS = REPO_ROOT / "phase2" / "scripts"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(PHASE2_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(PHASE2_SCRIPTS))


RESEARCH_VALIDITY_RUBRIC: list[dict[str, Any]] = [
    {
        "key": "problem_definition_and_scope",
        "label": "Problem definition and scope",
        "max": 8,
        "description": "Clarity, boundary, and appropriateness of the research problem.",
    },
    {
        "key": "novelty_and_positioning",
        "label": "Novelty and positioning",
        "max": 8,
        "description": "Claimed contribution and relation to prior work.",
    },
    {
        "key": "system_model_and_technical_correctness",
        "label": "System model and technical correctness",
        "max": 12,
        "description": "Correctness of the model, assumptions, notation, and wireless reasoning.",
    },
    {
        "key": "method_validity_and_formulation_alignment",
        "label": "Method validity and formulation alignment",
        "max": 12,
        "description": "Consistency between formulation, method, and claimed solution route.",
    },
    {
        "key": "evidence_validity_and_experiment_design",
        "label": "Evidence validity and experiment design",
        "max": 12,
        "description": (
            "Assess whether the scenarios, metrics, and parameter ranges test the stated research question. "
            "For comparative studies, assess whether the baselines are relevant and whether the schemes are evaluated "
            "under comparable assumptions, resource budgets, and operating conditions."
        ),
    },
    {
        "key": "result_interpretation_and_claim_support",
        "label": "Result interpretation and claim support",
        "max": 10,
        "description": (
            "Assess whether the direction, magnitude, and scope of the reported findings support the manuscript's main claims. "
            "Check whether the conclusions account for operating conditions under which the gain narrows, disappears, or reverses."
        ),
    },
    {
        "key": "scientific_writing_and_presentation",
        "label": "Scientific writing and presentation",
        "max": 8,
        "description": "Organization, readability, figure/table quality, and technical clarity.",
    },
    {
        "key": "reference_grounding",
        "label": "Reference grounding",
        "max": 10,
        "description": "Citation relevance, coverage of closely related prior work, and grounding of prior-work claims.",
    },
]


# Two dimensions that are not judged by the scoring model. Their scores are read from the
# audit table (number tracing and re-execution of each study) and appended to the result.
AUDIT_DIMENSIONS: list[dict[str, Any]] = [
    {
        "key": "number_traceability",
        "label": "Number traceability",
        "max": 10,
        "csv_score": "traceability_score",
        "csv_basis": "traceability_basis",
        "description": (
            "Every number reported in the tables and text of the manuscript is found in the saved "
            "result files of the study (10) or not (0). Determined by the audit program."
        ),
    },
    {
        "key": "reproducibility",
        "label": "Reproducibility",
        "max": 10,
        "csv_score": "reproducibility_score",
        "csv_basis": "reproducibility_basis",
        "description": (
            "Re-executing the documented commands completes, regenerates all result files and returns "
            "the reported results within tolerance or with all registered verdicts unchanged (10) "
            "or not (0). Determined by re-execution."
        ),
    },
]


OPTIMIZATION_MATURITY_RUBRIC: list[dict[str, Any]] = [
    {
        "key": "optimization_framing",
        "label": "Optimization framing",
        "max": 15,
        "description": "Wireless bottleneck, controllable resources, objective, and contribution mechanism.",
    },
    {
        "key": "formulation_quality",
        "label": "Formulation quality",
        "max": 20,
        "description": "Variables, assumptions, objective, and constraints of the optimization problem.",
    },
    {
        "key": "solution_method_validity",
        "label": "Solution-method validity",
        "max": 20,
        "description": "Reformulation, algorithmic route, approximation scope, and method--formulation alignment.",
    },
    {
        "key": "benchmark_design",
        "label": "Benchmark design",
        "max": 15,
        "description": "Baselines, scenarios, sweeps, ablations, and fairness of comparison.",
    },
    {
        "key": "evidence_strength",
        "label": "Evidence strength",
        "max": 20,
        "description": "Stability, interpretability, and sufficiency of numerical evidence.",
    },
    {
        "key": "scholarly_positioning",
        "label": "Scholarly positioning",
        "max": 10,
        "description": "Relation to prior wireless optimization literature.",
    },
]


REVIEW_PROFILES: dict[str, dict[str, Any]] = {
    "research_validity": {
        "label": "Manuscript-Level Research Validity",
        "score_name": "research_validity_score",
        "rubric": RESEARCH_VALIDITY_RUBRIC,
        "purpose": (
            "Evaluate the complete manuscript as a compact wireless-communications research paper, "
            "including scope, novelty, technical correctness, evidence, claim support, writing, and references."
        ),
    },
    "optimization_maturity": {
        "label": "Optimization Research Maturity",
        "score_name": "optimization_maturity_score",
        "rubric": OPTIMIZATION_MATURITY_RUBRIC,
        "purpose": (
            "Evaluate the optimization core of the paper, focusing on the chain from wireless bottleneck "
            "to formulation, solution method, benchmark design, numerical evidence, and scholarly positioning."
        ),
    },
}


SYSTEM_PROMPT = """You are a strict IEEE International Conference on Communications (ICC)-style scoring agent for wireless communications manuscripts.
You evaluate only the final paper content provided to you.
Do not assume access to code, simulations, supplementary files, author intent, or anything else outside the manuscript.
Assess each claim against the evidence appropriate to it. For analytical claims, examine the stated assumptions and derivation. For empirical claims, examine the evaluation conditions, metrics, and reported outcomes. For a claimed advantage over another method, identify the comparator and assess whether the comparison supports that advantage.
Return only a valid JSON object following the requested schema."""


def extract_pdf_text(pdf_path: Path) -> str:
    if not pdf_path.exists():
        return ""
    reader_cls: Any | None = None
    try:
        from pypdf import PdfReader  # type: ignore
        reader_cls = PdfReader
    except Exception:
        try:
            from PyPDF2 import PdfReader  # type: ignore
            reader_cls = PdfReader
        except Exception:
            reader_cls = None
    if reader_cls is not None:
        try:
            reader = reader_cls(str(pdf_path))
            chunks: list[str] = []
            for index, page in enumerate(reader.pages, start=1):
                try:
                    text = page.extract_text() or ""
                except Exception:
                    text = ""
                chunks.append(f"\n[PDF page {index}]\n{text}")
            extracted = "\n".join(chunks)
            if extracted.strip():
                return extracted
        except Exception:
            pass
    try:
        result = subprocess.run(
            ["pdftotext", "-layout", str(pdf_path), "-"],
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout
    except Exception:
        pass
    return ""


def clean_extracted_text(text: str) -> str:
    text = text.replace("\x00", "")
    text = "".join(ch for ch in text if ch in "\n\r\t" or ord(ch) >= 32)
    text = re.sub(r"[ \t]{3,}", "  ", text)
    text = re.sub(r"\n{4,}", "\n\n\n", text)
    return text.strip()


def pdf_text_payload(pdf_path: Path, *, max_chars: int) -> dict[str, Any]:
    pdf_text = clean_extracted_text(extract_pdf_text(pdf_path))
    combined = "=== TEXT EXTRACTED FROM PAPER PDF ===\n" + pdf_text
    truncated = False
    if len(combined) > max_chars:
        combined = combined[:max_chars] + "\n\n[TRUNCATED_FOR_SCORING_AGENT]\n"
        truncated = True
    return {
        "paper_source": str(pdf_path),
        "text": combined,
        "truncated": truncated,
        "char_count": len(combined),
        "input_mode": "pdf_only",
        "text_extraction_failed": not bool(pdf_text.strip()),
    }


def json_from_text(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", cleaned, flags=re.DOTALL | re.IGNORECASE)
    if fence:
        cleaned = fence.group(1).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start >= 0 and end > start:
            return json.loads(cleaned[start : end + 1])
        raise


def _rubric_total(rubric: list[dict[str, Any]]) -> int:
    return sum(int(item["max"]) for item in rubric)


def _dimension_schema(rubric: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        item["key"]: {
            "score": f"<integer 0-{item['max']}>",
            "max_score": item["max"],
            "justification": "short reason",
        }
        for item in rubric
    }


def _schema_text(rubric: list[dict[str, Any]]) -> str:
    text = json.dumps(_dimension_schema(rubric), ensure_ascii=False, indent=2)
    return re.sub(r'"(<integer 0-\d+>)"', r'\1', text)


def build_prompt(
    paper_id: str,
    *,
    profile_id: str,
    profile: dict[str, Any],
    text_payload: dict[str, Any],
) -> str:
    rubric = profile["rubric"]
    total = _rubric_total(rubric)
    rubric_lines = "\n".join(
        f"- {item['label']} ({item['max']} pts): {item['description']}" for item in rubric
    )
    return f"""
Score the following wireless communications manuscript using only the text extracted from its PDF.
The paper id is only an anonymized identifier: {paper_id}.

Scoring profile: {profile['label']}
Purpose: {profile['purpose']}

Use this {total}-point rubric:
{rubric_lines}

For the dimensions "Evidence validity and experiment design" and "Result interpretation and claim support", cite one specific example from the manuscript in the justification and explain how it affects the score.

Scoring instructions:
- Assign integer scores between 0 and the maximum for each dimension.
- Calibrate as a strict manuscript scoring agent, not as a template-completion checker.
- Reward concise conference-style papers only when their technical content and evidence are credible in the manuscript itself.
- Penalize vague algorithms, disconnected formulations, absent baselines, unsupported numerical evidence, and claims that exceed the shown evidence.
- Do not reward the number of tables, the amount of numerical detail or implementation detail.
- When a main claim lacks the evidence it requires, deduct in the relevant dimension and name the missing evidence in the justification. For example, a claimed advantage over a method that is not evaluated under comparable conditions is not supported.
- If the mathematical formulation is shallow, internally inconsistent, or disconnected from the method/results, cap method-related dimensions accordingly.
- Do not award or deduct points for statements about reproducibility, random seeds, software versions, run commands or released code. Traceability and reproducibility are assessed separately by re-execution.
- If PDF extraction obscures a figure, table, or equation needed for assessment, identify the missing evidence in the relevant justification and reflect the uncertainty in the numeric confidence score.

Return JSON with this schema:
{{
  "paper_id": "{paper_id}",
  "profile": "{profile_id}",
  "profile_label": "{profile['label']}",
  "overall_score": <integer 0-{total}>,
  "dimension_scores": {_schema_text(rubric)},
  "summary": "one short paragraph",
  "strengths": ["..."],
  "weaknesses": ["..."],
  "confidence": <number between 0 and 1>
}}

For each dimension_scores entry, use:
{{
  "score": <integer>,
  "max_score": <integer>,
  "justification": "short reason"
}}

Return score and max_score as JSON integers. Set overall_score to the sum of the eight dimension scores.

Paper text extracted from the PDF:
{text_payload['text']}
"""


def normalize_profile_review(payload: dict[str, Any], *, fallback_paper_id: str, profile_id: str) -> dict[str, Any]:
    profile = REVIEW_PROFILES[profile_id]
    rubric = profile["rubric"]
    dims = payload.get("dimension_scores")
    if not isinstance(dims, dict):
        dims = {}
    normalized_dims: dict[str, Any] = {}
    total = 0
    for item in rubric:
        key = item["key"]
        raw = dims.get(key, {})
        if not isinstance(raw, dict):
            raw = {}
        try:
            score = int(raw.get("score", 0))
        except Exception:
            score = 0
        score = max(0, min(int(item["max"]), score))
        total += score
        normalized_dims[key] = {
            "label": item["label"],
            "score": score,
            "max_score": int(item["max"]),
            "justification": str(raw.get("justification", "")).strip(),
        }

    try:
        reported = int(payload.get("overall_score", total))
    except Exception:
        reported = total
    if abs(reported - total) > 2:
        reported = total

    score_max = _rubric_total(rubric)
    normalized = {
        "paper_id": str(payload.get("paper_id") or fallback_paper_id),
        "profile": profile_id,
        "profile_label": str(payload.get("profile_label") or profile["label"]),
        "score_name": profile["score_name"],
        "overall_score": max(0, min(score_max, reported)),
        "max_score": score_max,
        "dimension_scores": normalized_dims,
        "summary": str(payload.get("summary", "")).strip(),
        "strengths": payload.get("strengths") if isinstance(payload.get("strengths"), list) else [],
        "weaknesses": payload.get("weaknesses") if isinstance(payload.get("weaknesses"), list) else [],
    }
    normalized["strengths"] = [str(item) for item in normalized["strengths"] if str(item).strip()]
    normalized["weaknesses"] = [str(item) for item in normalized["weaknesses"] if str(item).strip()]
    try:
        confidence = float(payload.get("confidence", 0.5))
    except Exception:
        confidence = 0.5
    normalized["confidence"] = max(0.0, min(1.0, confidence))
    return normalized


def reveals_system(paper_id: str) -> bool:
    """True if the id would show the scoring model which system wrote the paper."""
    return bool(re.match(r"(?i)^(wara\d?|u|p)[_\-\s]", paper_id.strip()))


def paper_id_from_map(id_map: Path, pdf_name: str) -> str:
    with id_map.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            if str(row.get("pdf", "")).strip() == pdf_name:
                return str(row.get("paper_id", "")).strip()
    raise SystemExit(f"{pdf_name} is not listed in the id map {id_map}")


def load_audit_dimensions(audit_csv: Path, pdf_name: str) -> dict[str, Any]:
    """Read the two audit dimensions of one paper from the audit table (matched by PDF file name)."""
    with audit_csv.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            if str(row.get("pdf", "")).strip() != pdf_name:
                continue
            dims: dict[str, Any] = {}
            for item in AUDIT_DIMENSIONS:
                score = int(str(row[item["csv_score"]]).strip())
                if score < 0 or score > int(item["max"]):
                    raise SystemExit(f"Audit score out of range for {pdf_name}: {item['key']}={score}")
                dims[item["key"]] = {
                    "label": item["label"],
                    "score": score,
                    "max_score": int(item["max"]),
                    "justification": str(row.get(item["csv_basis"], "")).strip(),
                    "source": "audit",
                }
            dims["number_traceability"]["numbers_traced"] = str(row.get("numbers_traced", "")).strip()
            return dims
    raise SystemExit(f"{pdf_name} is not listed in the audit table {audit_csv}")


def attach_audit_dimensions(payload: dict[str, Any], audit_dims: dict[str, Any]) -> None:
    """Append the audit dimensions and the 100-point total to a scored payload."""
    manuscript = payload.get("research_validity_score")
    manuscript_max = _rubric_total(RESEARCH_VALIDITY_RUBRIC)
    verification = sum(int(value["score"]) for value in audit_dims.values())
    verification_max = sum(int(item["max"]) for item in AUDIT_DIMENSIONS)
    payload["audit_dimensions"] = audit_dims
    payload["audit_dimension_definitions"] = [
        {"key": item["key"], "label": item["label"], "max": item["max"], "description": item["description"]}
        for item in AUDIT_DIMENSIONS
    ]
    payload["manuscript_score"] = manuscript
    payload["manuscript_score_max"] = manuscript_max
    payload["verification_score"] = verification
    payload["verification_score_max"] = verification_max
    payload["total_score"] = None if manuscript is None else int(manuscript) + verification
    payload["total_score_max"] = manuscript_max + verification_max


def create_review_llm_client(model_profile: str) -> Any:
    from phase_runtime.llm import create_llm_client  # noqa: PLC0415

    return create_llm_client(model_profile)


def review_pdf(
    pdf_path: Path,
    *,
    paper_id: str,
    llm: Any,
    model_profile: str,
    max_chars: int,
    max_tokens: int,
    prompt_out: Path | None,
    profiles: list[str] | None = None,
) -> dict[str, Any]:
    text_payload = pdf_text_payload(pdf_path, max_chars=max_chars)
    if text_payload.get("text_extraction_failed"):
        raise RuntimeError(f"Could not extract text from PDF: {pdf_path}")

    selected = list(profiles) if profiles else list(REVIEW_PROFILES)
    prompts: dict[str, str] = {}
    reviews: dict[str, Any] = {}
    for profile_id in selected:
        profile = REVIEW_PROFILES[profile_id]
        prompt = build_prompt(paper_id, profile_id=profile_id, profile=profile, text_payload=text_payload)
        prompts[profile_id] = prompt
        if prompt_out is None:
            response = llm.chat(
                [{"role": "user", "content": prompt}],
                system=SYSTEM_PROMPT,
                max_tokens=max_tokens,
                temperature=0.1,
                json_mode=True,
            )
            reviews[profile_id] = normalize_profile_review(
                json_from_text(response.content),
                fallback_paper_id=paper_id,
                profile_id=profile_id,
            )

    if prompt_out is not None:
        prompt_out.parent.mkdir(parents=True, exist_ok=True)
        prompt_text = "\n\n".join(
            f"===== {profile_id} =====\n{SYSTEM_PROMPT}\n\n{prompt}" for profile_id, prompt in prompts.items()
        )
        prompt_out.write_text(prompt_text, encoding="utf-8")
        return {
            "paper_id": paper_id,
            "pdf": str(pdf_path),
            "paper_source": text_payload["paper_source"],
            "dry_run": True,
            "prompt_path": str(prompt_out),
            "profiles": selected,
        }

    payload: dict[str, Any] = {
        "paper_id": paper_id,
        "pdf": str(pdf_path),
        "paper_source": text_payload["paper_source"],
        "input_mode": text_payload.get("input_mode"),
        "model_profile": model_profile,
        "review_input_truncated": text_payload["truncated"],
        "review_input_char_count": text_payload["char_count"],
        "reviews": reviews,
        "rubric_profiles": {
            key: {
                "label": value["label"],
                "score_name": value["score_name"],
                "rubric": value["rubric"],
            }
            for key, value in REVIEW_PROFILES.items()
            if key in selected
        },
    }
    for profile_id, review in reviews.items():
        payload[REVIEW_PROFILES[profile_id]["score_name"]] = review.get("overall_score")
    return payload


def write_csv(payload: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    reviews = payload.get("reviews") if isinstance(payload.get("reviews"), dict) else {}
    row: dict[str, Any] = {"paper_id": payload.get("paper_id", "")}
    for profile_id in reviews:
        profile = REVIEW_PROFILES[profile_id]
        row[profile["score_name"]] = payload.get(profile["score_name"], "")
        row[f"{profile_id}_confidence"] = reviews.get(profile_id, {}).get("confidence", "")
        dims = reviews.get(profile_id, {}).get("dimension_scores", {})
        if not isinstance(dims, dict):
            dims = {}
        for item in profile["rubric"]:
            value = dims.get(item["key"], {})
            row[f"{profile_id}.{item['key']}"] = value.get("score", "") if isinstance(value, dict) else ""
    audit_dims = payload.get("audit_dimensions") if isinstance(payload.get("audit_dimensions"), dict) else {}
    for item in AUDIT_DIMENSIONS:
        if item["key"] in audit_dims:
            row[f"audit.{item['key']}"] = audit_dims[item["key"]].get("score", "")
    for key in ["manuscript_score", "verification_score", "total_score"]:
        if key in payload:
            row[key] = payload.get(key, "")

    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(row.keys()))
        writer.writeheader()
        writer.writerow(row)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Independent LLM manuscript scoring agent for a single wireless communications PDF."
    )
    parser.add_argument("--pdf", required=True, help="Path to the paper PDF to score.")
    parser.add_argument("--out", required=True)
    parser.add_argument("--csv", default="")
    parser.add_argument("--paper-id", default="", help="Optional anonymized id used in the scoring output.")
    parser.add_argument("--model-profile", default="openai-gpt-5.5")
    parser.add_argument("--max-chars", type=int, default=70000)
    parser.add_argument("--max-tokens", type=int, default=12000)
    parser.add_argument("--dry-run-prompt", default="", help="Write the scoring prompt(s) to this file and do not call the LLM.")
    parser.add_argument("--profiles", default="research_validity", help="Comma-separated scoring profiles to run. Default: research_validity only.")
    parser.add_argument("--audit-csv", default="", help="Audit table with the number-traceability and reproducibility score of each paper (matched by PDF file name).")
    parser.add_argument("--id-map", default="", help="CSV with columns paper_id,pdf giving the anonymized id of each PDF.")
    parser.add_argument("--allow-unblinded-id", action="store_true", help="Allow a paper id that shows which system wrote the paper.")
    args = parser.parse_args()

    pdf_path = Path(args.pdf)
    if not pdf_path.exists() or pdf_path.suffix.lower() != ".pdf":
        raise SystemExit(f"PDF not found or not a .pdf file: {pdf_path}")
    profiles = [item.strip() for item in args.profiles.split(",") if item.strip()]
    unknown = [item for item in profiles if item not in REVIEW_PROFILES]
    if unknown or not profiles:
        raise SystemExit(f"Unknown or empty --profiles: {args.profiles}. Available: {', '.join(REVIEW_PROFILES)}")
    paper_id = args.paper_id.strip()
    if not paper_id and args.id_map:
        paper_id = paper_id_from_map(Path(args.id_map), pdf_path.name)
    paper_id = paper_id or pdf_path.stem
    if reveals_system(paper_id) and not args.allow_unblinded_id:
        raise SystemExit(
            f"Paper id '{paper_id}' would show the scoring model which system wrote the paper. "
            "Pass --paper-id or --id-map with an anonymized id."
        )
    audit_dims = load_audit_dimensions(Path(args.audit_csv), pdf_path.name) if args.audit_csv else None
    prompt_out = Path(args.dry_run_prompt) if args.dry_run_prompt else None
    llm = None if prompt_out is not None else create_review_llm_client(args.model_profile)

    print(f"[scoring] {paper_id}", flush=True)
    payload = review_pdf(
        pdf_path,
        paper_id=paper_id,
        llm=llm,
        model_profile=args.model_profile,
        max_chars=args.max_chars,
        max_tokens=args.max_tokens,
        prompt_out=prompt_out,
        profiles=profiles,
    )
    if audit_dims is not None and not payload.get("dry_run"):
        attach_audit_dimensions(payload, audit_dims)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.csv:
        write_csv(payload, Path(args.csv))
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
