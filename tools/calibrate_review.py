#!/usr/bin/env python3
"""Review a PDF-only calibration cell without changing the production reviewer."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import tempfile
import time
from pathlib import Path
from typing import Sequence

if __package__:
    from . import review as base_review
else:
    import review as base_review


CALIBRATION_DIR = base_review.PROJECT_ROOT / "calibration"
ORIGINAL_ATTACHMENT_DESCRIPTION = """Attached: (1) the submitted paper as page images and its LaTeX source; (2)
results.json, from which every number in the paper is supposed to derive; (3)
STATUS.md, the authors' run log; (4) AGENTS.md and STYLE.md, the style and
honesty contract the paper must satisfy. Treat the contract as binding: do not
recommend changes that would violate it."""
CALIBRATION_ATTACHMENT_DESCRIPTION = (
    "Attached: the submitted paper as page images and, when available, its "
    "LaTeX source. No simulation code, results data, or run log is provided; "
    "review on the basis of what is attached."
)

CALIBRATION_USER_PROMPT = base_review.USER_PROMPT.replace(
    ORIGINAL_ATTACHMENT_DESCRIPTION,
    CALIBRATION_ATTACHMENT_DESCRIPTION,
    1,
)
def validate_calibration_prompt() -> None:
    # Validate when this legacy reviewer is used, not when its path-safety
    # helpers are imported by independent evaluation. Never relax the check.
    if base_review.USER_PROMPT.count(ORIGINAL_ATTACHMENT_DESCRIPTION) != 1:
        raise RuntimeError(
            "tools/review.py USER_PROMPT attachment description no longer matches "
            "the calibration replacement contract."
        )
    if CALIBRATION_USER_PROMPT.replace(
        CALIBRATION_ATTACHMENT_DESCRIPTION, ORIGINAL_ATTACHMENT_DESCRIPTION, 1,
    ) != base_review.USER_PROMPT:
        raise RuntimeError("Calibration USER_PROMPT changed outside its attachment description.")


def _regular_input(path: Path, label: str) -> Path:
    try:
        resolved = path.expanduser().resolve(strict=True)
    except OSError as exc:
        raise SystemExit(f"Missing {label}: {path}") from exc
    if not resolved.is_file():
        raise SystemExit(f"Expected a regular {label}: {path}")
    return resolved


def _safe_name(raw_name: str) -> str:
    name = raw_name.strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name) or name in {".", ".."}:
        raise SystemExit(
            "Calibration name must start with an alphanumeric character and "
            "contain only letters, digits, dots, underscores, or hyphens."
        )
    return name


def _safe_output(path: Path) -> None:
    if path.is_symlink():
        raise SystemExit(f"Refusing to write through an output symlink: {path}")
    if path.exists() and path.stat().st_nlink > 1:
        raise SystemExit(f"Refusing to write through a hard-linked output: {path}")


def build_calibration_content(
    pdf_path: Path,
    tex_path: Path | None,
) -> list[dict[str, str]]:
    """Render exactly as review.py and attach only pages plus optional TeX."""

    validate_calibration_prompt()

    content: list[dict[str, str]] = [
        {"type": "input_text", "text": CALIBRATION_USER_PROMPT}
    ]
    with tempfile.TemporaryDirectory(prefix="wara2-calibration-") as temp_name:
        temp_dir = Path(temp_name)
        shutil.copyfile(pdf_path, temp_dir / "main.pdf")
        image_paths = base_review.render_pdf_pages(temp_dir)
        page_count = len(image_paths)
        for page_number, image_path in enumerate(image_paths, start=1):
            content.append(
                {
                    "type": "input_text",
                    "text": f"Attachment: main.pdf page {page_number} of {page_count}.",
                }
            )
            content.append(
                {
                    "type": "input_image",
                    "image_url": base_review.image_data_url(image_path),
                    "detail": "original",
                }
            )

    if tex_path is not None:
        try:
            tex_source = tex_path.read_text(encoding="utf-8")
        except UnicodeError as exc:
            raise SystemExit(f"LaTeX source is not valid UTF-8: {tex_path}") from exc
        content.append(base_review._text_attachment(tex_path.name, tex_source))
    return content


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Render one paper PDF with the production reviewer settings and "
            "write a calibration review outside runs/."
        )
    )
    parser.add_argument("pdf_path", type=Path, help="submitted paper PDF")
    parser.add_argument(
        "tex_path",
        nargs="?",
        type=Path,
        help="optional LaTeX source to attach after the rendered pages",
    )
    parser.add_argument(
        "--name",
        help="calibration output stem; defaults to the PDF filename stem",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    pdf_path = _regular_input(args.pdf_path, "PDF")
    tex_path = _regular_input(args.tex_path, "LaTeX source") if args.tex_path else None
    name = _safe_name(args.name or pdf_path.stem)

    CALIBRATION_DIR.mkdir(parents=True, exist_ok=True)
    output_path = CALIBRATION_DIR / f"{name}.REVIEW.md"
    usage_log_path = CALIBRATION_DIR / "usage.log"
    _safe_output(output_path)
    _safe_output(usage_log_path)

    api_key, model = base_review._load_review_settings()
    user_content = build_calibration_content(pdf_path, tex_path)
    client = base_review._openai_client(api_key)

    started = time.perf_counter()
    response = client.responses.create(
        model=model,
        instructions=base_review.SYSTEM_PROMPT,
        input=[{"role": "user", "content": user_content}],
        reasoning={"effort": "max"},
        max_output_tokens=base_review.REVIEW_MAX_OUTPUT_TOKENS,
        truncation="disabled",
        store=False,
        timeout=base_review.REVIEW_TIMEOUT_SECONDS,
    )
    elapsed_seconds = time.perf_counter() - started

    record = base_review.usage_record(response, model, elapsed_seconds)
    print("Token usage:")
    print(json.dumps(record["usage"], indent=2, sort_keys=True))
    with usage_log_path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")

    reply = response.output_text
    if not reply:
        raise RuntimeError(
            "The API response contained no output text; usage was appended."
        )
    output_path.write_text(reply, encoding="utf-8")

    print(f"Saved verbatim review to {output_path}")
    print(f"Appended usage record to {usage_log_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
