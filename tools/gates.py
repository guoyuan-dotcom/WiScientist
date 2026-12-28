#!/usr/bin/env python3
"""Mechanical quality gates for one WARA 2.0 paper run.

The checks in this module are deliberately syntactic.  They compile and inspect
artifacts, but they never call a model and never edit paper source files.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Iterable, Sequence

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    from tools.gate_source import MappedTex, mapped_sub, mapped_transform, location as _location
except ImportError:  # Also invoked as python tools/gates.py by the harness.
    from gate_source import MappedTex, mapped_sub, mapped_transform, location as _location


GATE_NAMES = (
    "build",
    "number_tracing",
    "style_lint",
    "simulation_results",
    "figure_style",
    "references",
    "evidence",
)
BUILD_TIMEOUT_SECONDS = 600


def _paper_profile(run_dir: Path) -> tuple[str, str | None]:
    """Legacy runs default to design; a typed run must have a valid kind."""
    path = run_dir / "ledger.json"
    settings = json.loads(path.read_text(encoding="utf-8-sig")).get("settings", {}) if path.exists() else {}
    paper_type, kind = settings.get("paper_type", "design"), settings.get("analysis_kind")
    if paper_type not in ("design", "analysis"):
        raise ValueError("Invalid ledger paper_type")
    if paper_type == "analysis" and kind not in ("A1", "A2", "A3"):
        raise ValueError("Analysis ledger requires analysis_kind A1, A2 or A3")
    if paper_type == "design" and kind is not None:
        raise ValueError("Design ledger must not set analysis_kind")
    return paper_type, kind


def _typed_gate_source(run_dir: Path, source: str) -> str:
    """Canonicalize analysis headings/list licenses in memory only.

    The existing syntax checks (setup/table exemptions, outcome placement,
    discussion counts and list structure) then share exactly the same logic.
    This never changes a manuscript on disk or transforms a design source.
    """
    if _paper_profile(run_dir)[0] != "analysis":
        return source
    source = mapped_sub(r"(\\section\*?\s*(?:\[[^\]]*\]\s*)?\{)\s*Numerical\s+Results\s*(\})",
                    lambda m: m[1] + "Simulation Results" + m[2], source, flags=re.I)
    return mapped_sub(r"(For\s+comparison\s+purposes,\s+we\s+consider\s+the\s+following\s+)reference\s+systems:",
                  lambda m: m[1] + "schemes:", source)


def _analysis_validation_details(run_dir: Path) -> list[str]:
    """Check the recorded validation schema, not the truth of an analysis."""
    if _paper_profile(run_dir)[0] != "analysis":
        return []
    details = []
    try:
        data = json.loads((run_dir / "results.json").read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            raise ValueError("expected an object")
    except (OSError, ValueError) as exc:
        return ["analysis_validation: cannot read results.json: " + str(exc)]
    entries = data.get("analysis_validation")
    if not isinstance(entries, list) or not entries:
        details.append("analysis_validation must be a non-empty list")
        entries = []
    status = (run_dir / "STATUS.md").read_text(encoding="utf-8-sig") if (run_dir / "STATUS.md").exists() else ""
    protocol = re.search(r"^## Falsification protocol\s*\n(.*?)(?=^## |\Z)", status, re.M | re.S)
    protocol = protocol[1] if protocol else ""
    required = {"label", "class", "form", "methods", "grid", "error_metric", "tolerance", "max_error", "pass"}
    labels = set()
    for index, entry in enumerate(entries):
        prefix = f"analysis_validation[{index}]"
        if not isinstance(entry, dict):
            details.append(prefix + " must be an object")
            continue
        missing = sorted(required - entry.keys())
        if missing:
            details.append(prefix + " missing fields: " + ", ".join(missing))
        label = entry.get("label")
        if not isinstance(label, str) or not label.strip():
            details.append(prefix + " needs a non-empty label")
        elif label in labels:
            details.append(prefix + " duplicate label: " + label)
        else:
            labels.add(label)
        if entry.get("class") not in ("exact", "bound", "approximation"):
            details.append(prefix + " class must be exact, bound or approximation")
        for key in ("form", "error_metric"):
            if not isinstance(entry.get(key), str) or not entry[key].strip():
                details.append(prefix + f" needs non-empty {key}")
        methods = entry.get("methods")
        if (not isinstance(methods, list) or len(methods) < 2 or
                not all(isinstance(m, str) and m.strip() for m in methods) or
                len(set(methods)) < 2):
            details.append(prefix + " methods must name at least two independent numerical methods")
        elif not any(re.search(r"\b(?:monte[ _-]?carlo|MC)\b", m, re.I) for m in methods):
            details.append(prefix + " methods must include Monte Carlo")
        if not isinstance(entry.get("grid"), (list, dict)) or not entry["grid"]:
            details.append(prefix + " grid must be non-empty")
        for key in ("tolerance", "max_error"):
            value = entry.get(key)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not (0 <= value < float('inf')):
                details.append(prefix + f" {key} must be finite and nonnegative")
        if type(entry.get("pass")) is not bool:
            details.append(prefix + " pass must be true or false")
        elif entry["pass"] is False and isinstance(label, str) and label.strip():
            if not re.search(r"(?<!\w)" + re.escape(label) + r"(?!\w)", protocol):
                details.append(prefix + f" failed result {label!r} must be named under STATUS.md ## Falsification protocol")
    if _paper_profile(run_dir)[1] == "A2":
        try:
            from tools.window_convergence import record_details
        except ImportError:
            from window_convergence import record_details
        details.extend(record_details(data.get("window_convergence")))
    return details


def _read_gate_text(path: Path, *, errors: str = "strict") -> str:
    """Normalize Windows line endings before regexes or source offsets."""
    return path.read_text(encoding="utf-8-sig", errors=errors).replace("\r\n", "\n")


def _normalize_tex_text(value: str) -> str:
    """Decode textual TeX accents without discarding the actual diacritics.

    No replacement consumes a newline, so callers can recompute masks and
    still report the original source line. This is not a TeX interpreter.
    """
    marks = {"'": "\u0301", "`": "\u0300", "^": "\u0302", '"': "\u0308",
             "~": "\u0303", "=": "\u0304", ".": "\u0307", "u": "\u0306",
             "v": "\u030c", "H": "\u030b", "c": "\u0327", "k": "\u0328",
             "r": "\u030a", "b": "\u0331", "d": "\u0323"}
    letter = r"(?:\\[ij](?![A-Za-z])|[^\W\d_])"
    command = r"\\(?P<accent>['`^\"~=.]|[uvHckrbd](?![A-Za-z]))"
    target = rf"[ \t]*(?:\{{(?P<braced>{letter})\}}|(?P<bare>{letter}))"
    accent = re.compile(command + target)

    def decode(match: re.Match) -> str:
        base = match.group("braced") or match.group("bare")
        if base in (r"\i", r"\j"):
            base = base[1:]
        return unicodedata.normalize("NFC", base + marks[match.group("accent")])

    # Remove an outer accent-only group as a whole: {\'e} must remain part
    # of Cramér, not become three separately tokenized words.
    value = mapped_sub(r"\{(" + command.replace("?P<accent>", "?:")
                   + target.replace("?P<braced>", "?:").replace("?P<bare>", "?:")
                   + r")\}", lambda m: mapped_sub(accent, decode, m.group(1)), value)
    value = mapped_sub(accent, decode, value)
    value = mapped_sub("--", "-", value)
    return mapped_transform(lambda text: unicodedata.normalize("NFC", text), value)


@dataclass(frozen=True)
class GateResult:
    """One stable, JSON-serializable gate outcome."""

    name: str
    ok: bool
    summary: str
    details: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "ok": self.ok,
            "summary": self.summary,
            "details": list(self.details),
        }


def _line_number(text: str, offset: int) -> int:
    return text.count("\n", 0, max(0, offset)) + 1


def _mask_range(chars: list[str], start: int, end: int) -> None:
    """Blank a source range while preserving offsets and line numbers."""

    for index in range(max(0, start), min(len(chars), end)):
        if chars[index] not in "\r\n":
            chars[index] = " "


def _is_escaped(text: str, index: int) -> bool:
    backslashes = 0
    index -= 1
    while index >= 0 and text[index] == "\\":
        backslashes += 1
        index -= 1
    return bool(backslashes % 2)


def _balanced_end(text: str, start: int, opener: str, closer: str) -> int | None:
    """Return the offset just after one balanced group, or None."""

    if start >= len(text) or text[start] != opener:
        return None
    depth = 0
    quoted = False
    index = start
    while index < len(text):
        char = text[index]
        if char == '"' and not _is_escaped(text, index):
            quoted = not quoted
        if not quoted and not _is_escaped(text, index):
            if char == opener:
                depth += 1
            elif char == closer:
                depth -= 1
                if depth == 0:
                    return index + 1
        index += 1
    return None


def _mask_comments(chars: list[str], source: str) -> None:
    index = 0
    while index < len(source):
        if source[index] == "%" and not _is_escaped(source, index):
            end = source.find("\n", index)
            if end < 0:
                end = len(source)
            _mask_range(chars, index, end)
            index = end
        else:
            index += 1


MATH_ENVIRONMENTS = (
    "math",
    "displaymath",
    "equation",
    "eqnarray",
    "align",
    "alignat",
    "flalign",
    "gather",
    "multline",
    "split",
    "cases",
    "matrix",
    "pmatrix",
    "bmatrix",
    "Bmatrix",
    "vmatrix",
    "Vmatrix",
)

NON_PROSE_ENVIRONMENTS = (
    "algorithmic",
    "algorithmicx",
    "axis",
    "lstlisting",
    "minted",
    "picture",
    "pspicture",
    "tikzpicture",
    "verbatim",
    "Verbatim",
)


def _mask_math(chars: list[str], source: str) -> None:
    env_names = "|".join(re.escape(name) + r"\*?" for name in MATH_ENVIRONMENTS)
    env_pattern = re.compile(
        rf"\\begin\s*\{{(?P<env>{env_names})\}}.*?"
        rf"\\end\s*\{{(?P=env)\}}",
        re.DOTALL,
    )
    for match in env_pattern.finditer(source):
        _mask_range(chars, match.start(), match.end())

    for pattern in (
        re.compile(r"\\\[.*?\\\]", re.DOTALL),
        re.compile(r"\\\(.*?\\\)", re.DOTALL),
    ):
        for match in pattern.finditer(source):
            _mask_range(chars, match.start(), match.end())

    # Pair unescaped dollar delimiters.  This also handles $$...$$: masking the
    # first pair leaves the second pair inside an already blanked range.
    dollars = [
        index
        for index, char in enumerate(source)
        if char == "$" and not _is_escaped(source, index)
    ]
    index = 0
    while index + 1 < len(dollars):
        start = dollars[index]
        if index + 3 < len(dollars) and dollars[index + 1] == start + 1:
            end_pair = index + 2
            while end_pair + 1 < len(dollars):
                if dollars[end_pair + 1] == dollars[end_pair] + 1:
                    _mask_range(chars, start, dollars[end_pair + 1] + 1)
                    index = end_pair + 2
                    break
                end_pair += 1
            else:
                _mask_range(chars, start, dollars[index + 1] + 1)
                index += 2
        else:
            _mask_range(chars, start, dollars[index + 1] + 1)
            index += 2


def _mask_non_prose_environments(chars: list[str], source: str) -> None:
    env_names = "|".join(
        re.escape(name) + r"\*?" for name in NON_PROSE_ENVIRONMENTS
    )
    pattern = re.compile(
        rf"\\begin\s*\{{(?P<env>{env_names})\}}.*?"
        rf"\\end\s*\{{(?P=env)\}}",
        re.DOTALL,
    )
    for match in pattern.finditer(source):
        _mask_range(chars, match.start(), match.end())


NON_PROSE_COMMANDS = (
    "addbibresource",
    "addtocounter",
    "autoref",
    "bibliography",
    "bibliographystyle",
    "bstctlcite",
    "cite",
    "citealp",
    "citeauthor",
    "citep",
    "citet",
    "citeyear",
    "Cref",
    "cref",
    "documentclass",
    "eqref",
    "hspace",
    "href",
    "IEEEtriggeratref",
    "include",
    "includegraphics",
    "input",
    "label",
    "nocite",
    "pageref",
    "ref",
    "setcounter",
    "url",
    "usepackage",
    "vspace",
)


def _mask_command_arguments(chars: list[str], source: str) -> None:
    command_pattern = re.compile(
        r"\\(?:" + "|".join(re.escape(name) for name in NON_PROSE_COMMANDS) + r")\*?\b"
    )
    for match in command_pattern.finditer(source):
        cursor = match.end()
        end = cursor
        # TeX citation/layout commands can have optional arguments followed by
        # one or more mandatory arguments.  Mask all immediately adjacent ones.
        while True:
            while cursor < len(source) and source[cursor].isspace():
                cursor += 1
            if cursor < len(source) and source[cursor] in "[{":
                opener = source[cursor]
                closer = "]" if opener == "[" else "}"
                group_end = _balanced_end(source, cursor, opener, closer)
                if group_end is None:
                    break
                end = group_end
                cursor = group_end
                continue
            break
        _mask_range(chars, match.start(), end)


def _bibliography_ranges(source: str) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    begin_pattern = re.compile(r"\\begin\s*\{thebibliography\}")
    end_pattern = re.compile(r"\\end\s*\{thebibliography\}")
    for begin in begin_pattern.finditer(source):
        end = end_pattern.search(source, begin.end())
        ranges.append((begin.start(), end.end() if end else len(source)))
    return ranges


def _body_mask(source: str, *, mask_math: bool = True) -> str:
    """Return source-shaped text containing only inspectable body prose."""

    chars = list(source)
    _mask_comments(chars, source)
    uncommented = "".join(chars)
    begin = re.search(r"\\begin\s*\{document\}", uncommented)
    end = re.search(r"\\end\s*\{document\}", uncommented)
    body_start = begin.end() if begin else 0
    body_end = end.start() if end else len(source)
    _mask_range(chars, 0, body_start)
    _mask_range(chars, body_end, len(source))
    for start, stop in _bibliography_ranges(uncommented):
        _mask_range(chars, start, stop)
    _mask_non_prose_environments(chars, "".join(chars))
    if mask_math:
        # Comment text can contain unmatched dollar signs; use the already
        # comment-masked view so those signs cannot disturb math pairing.
        _mask_math(chars, "".join(chars))
    _mask_command_arguments(chars, "".join(chars))
    return "".join(chars)


def _setup_paragraph_range(source: str) -> tuple[int, int] | None:
    cleaned_chars = list(source)
    _mask_comments(cleaned_chars, source)
    cleaned = "".join(cleaned_chars)
    heading = re.search(
        r"\\section\*?\s*\{\s*Simulation\s+Results\s*\}",
        cleaned,
        re.IGNORECASE,
    )
    if not heading:
        return None
    cursor = heading.end()
    label_pattern = re.compile(r"\s*\\label\s*\{[^{}]*\}")
    while True:
        whitespace = re.match(r"\s*", cleaned[cursor:])
        if whitespace:
            cursor += whitespace.end()
        label = label_pattern.match(cleaned, cursor)
        if not label:
            break
        cursor = label.end()
    start = cursor
    candidates = [
        match.start()
        for pattern in (r"\n\s*\n", r"\\par\b", r"\\section\*?\s*\{")
        if (match := re.search(pattern, cleaned[start:], re.IGNORECASE))
    ]
    stop = start + min(candidates) if candidates else len(source)
    return (start, stop)


def build_gate(run_dir: Path, *, read_only: bool = False) -> GateResult:
    """Compile a disposable copy; a failed build cannot remove run artifacts.

    Copy regular build inputs without private/control or scratch directories.
    Publish only main's build products after the complete build/page check passes.
    In particular, latexmk's cleanup on error runs only in the temporary copy.
    """
    run_dir = run_dir.resolve()
    if not (run_dir / "main.tex").is_file():
        return GateResult("build", False, "main.tex is missing", (str(run_dir / "main.tex"),))
    with tempfile.TemporaryDirectory(prefix="wara-gate-build-") as temporary:
        work = Path(temporary) / "paper"
        excluded = shutil.ignore_patterns(".git", ".env", ".env.*", ".codex*", "scratch",
                                          ".executor", "ledger.json*", ".ledger.json.*", "evaluation", "launch.log",
                                          "review", "exemplars", ".venv", "venv", "__pycache__")

        def ignore_private_and_links(directory, names):
            return set(excluded(directory, names)) | {
                name for name in names if (Path(directory) / name).is_symlink()
            }

        shutil.copytree(run_dir, work, ignore=ignore_private_and_links)
        result = _build_gate_workspace(work)
        if result.ok and not read_only:
            for suffix in ("pdf", "log", "aux", "bbl", "blg", "fls", "fdb_latexmk", "out", "toc", "lof", "lot"):
                product = work / ("main." + suffix)
                destination = run_dir / product.name
                if product.is_file() and not product.is_symlink():
                    if destination.is_symlink():
                        return GateResult("build", False, "unsafe build destination", (destination.name,))
                    shutil.copy2(product, destination)
        return result


def _build_gate_workspace(run_dir: Path) -> GateResult:
    main_tex = run_dir / "main.tex"
    if not main_tex.is_file():
        return GateResult("build", False, "main.tex is missing", (str(main_tex),))

    latexmk = shutil.which("latexmk")
    if sys.platform != "linux" and not latexmk:
        return GateResult(
            "build",
            False,
            "latexmk is unavailable",
            ("Install latexmk or add it to PATH.",),
        )
    command = [
        latexmk,
        "-pdf",
        "-g",
        "-interaction=nonstopmode",
        "-halt-on-error",
        "-file-line-error",
        "main.tex",
    ]
    try:
        if sys.platform == "linux":
            from runtime.linux import compile_paper
            from sandbox import SandboxError
            try:
                completed = compile_paper(run_dir, command[1:], BUILD_TIMEOUT_SECONDS)
            except (SandboxError, OSError, ValueError) as exc:
                return GateResult("build", False, "Sandboxed LaTeX build failed", (str(exc),))
        else:
            completed = subprocess.run(command, cwd=run_dir, capture_output=True, text=True,
                                       errors="replace", timeout=BUILD_TIMEOUT_SECONDS, check=False)
    except subprocess.TimeoutExpired:
        return GateResult(
            "build",
            False,
            "latexmk timed out",
            (f"Exceeded {BUILD_TIMEOUT_SECONDS} seconds.",),
        )

    details: list[str] = []
    if completed.returncode != 0:
        combined = (completed.stdout + "\n" + completed.stderr).splitlines()
        diagnostic = next(
            (
                line.strip()
                for line in combined
                if re.search(
                    r"(?:\.tex:\d+:|^! ).*(?:error|undefined|fatal|emergency|"
                    r"missing|extra|runaway|control sequence)",
                    line,
                    re.I,
                )
            ),
            next(
                (
                    line.strip()
                    for line in reversed(combined)
                    if re.search(r"(?:error|fatal|emergency stop|failure)", line, re.I)
                ),
                f"latexmk exited with status {completed.returncode}",
            ),
        )
        details.append(diagnostic[:500])

    log_path = run_dir / "main.log"
    if log_path.is_file():
        log_text = log_path.read_text(encoding="utf-8-sig", errors="replace")
        error_patterns = (
            r"(?m)^! .*$",
            r"(?mi)^.*(?:LaTeX|Package [^\n]+) Error:.*$",
            r"(?m)^\./?[^\n:]*\.tex:\d+:\s*\S.*$",
            r"(?m)^l\.\d+ .*$",
            r"(?mi)^.*(?:Fatal error occurred|Emergency stop).*$",
        )
        log_errors: list[str] = []
        for pattern in error_patterns:
            log_errors.extend(match.group(0).strip() for match in re.finditer(pattern, log_text))
        for error in dict.fromkeys(log_errors):
            if error not in details:
                details.append(f"main.log: {error[:400]}")
    elif completed.returncode == 0:
        details.append("main.log was not produced.")

    if completed.returncode != 0:
        return GateResult("build", False, "latexmk failed", tuple(dict.fromkeys(details)))

    pdf_path = run_dir / "main.pdf"
    if not pdf_path.is_file():
        details.append("main.pdf was not produced.")
        return GateResult("build", False, "LaTeX build failed", tuple(details))

    pdfinfo = shutil.which("pdfinfo")
    page_count: int | None = None
    if not pdfinfo:
        details.append("pdfinfo is unavailable; page count cannot be checked.")
    else:
        info = subprocess.run(
            [pdfinfo, "main.pdf"],
            cwd=run_dir,
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
        )
        if info.returncode != 0:
            details.append(f"pdfinfo exited with status {info.returncode}.")
        else:
            pages = re.search(r"(?m)^Pages:\s*(\d+)\s*$", info.stdout)
            if pages:
                page_count = int(pages.group(1))
            else:
                details.append("pdfinfo output has no Pages field.")

    if page_count is not None and not 6 <= page_count <= 8:
        details.append(f"main.pdf has {page_count} pages; expected 6 to 8.")

    if details:
        return GateResult("build", False, "build or page-count check failed", tuple(details))
    return GateResult(
        "build", True, f"compiled main.pdf; {page_count} pages", ()
    )


def _parse_macro_definitions(source: str) -> list[tuple[str, str, int]]:
    cleaned_chars = list(source)
    _mask_comments(cleaned_chars, source)
    cleaned = "".join(cleaned_chars)
    definitions: list[tuple[str, str, int]] = []
    pattern = re.compile(
        r"\\(?:newcommand|renewcommand|providecommand)\*?\s*"
        r"(?:\{\s*\\([A-Za-z@]+)\s*\}|\\([A-Za-z@]+))"
    )
    for match in pattern.finditer(cleaned):
        cursor = match.end()
        while cursor < len(cleaned) and cleaned[cursor].isspace():
            cursor += 1
        # Optional arity and default-value arguments.
        while cursor < len(cleaned) and cleaned[cursor] == "[":
            end = _balanced_end(cleaned, cursor, "[", "]")
            if end is None:
                break
            cursor = end
            while cursor < len(cleaned) and cleaned[cursor].isspace():
                cursor += 1
        if cursor >= len(cleaned) or cleaned[cursor] != "{":
            continue
        end = _balanced_end(cleaned, cursor, "{", "}")
        if end is None:
            continue
        name = match.group(1) or match.group(2)
        definitions.append((name, cleaned[cursor + 1 : end - 1], match.start()))
    return definitions


NUMBER_TOKEN = re.compile(
    r"(?<![A-Za-z@])[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?(?![A-Za-z@])"
)


def _json_numbers(value: object) -> list[Decimal]:
    numbers: list[Decimal] = []
    if isinstance(value, bool) or value is None:
        return numbers
    if isinstance(value, (int, float)):
        try:
            numbers.append(Decimal(str(value)))
        except InvalidOperation:
            pass
    elif isinstance(value, str) and re.fullmatch(
        r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?", value.strip()
    ):
        try:
            numbers.append(Decimal(value.strip()))
        except InvalidOperation:
            pass
    elif isinstance(value, dict):
        for child in value.values():
            numbers.extend(_json_numbers(child))
    elif isinstance(value, list):
        for child in value:
            numbers.extend(_json_numbers(child))
    return numbers


def _reported_numbers(body: str) -> list[tuple[str, Decimal, bool]]:
    """Extract rendered numeric values from one macro replacement body."""

    found: list[tuple[str, Decimal, bool]] = []
    occupied: list[tuple[int, int]] = []
    tex_scientific = re.compile(
        r"(?P<m>[-+]?(?:\d+(?:\.\d*)?|\.\d+))\s*"
        r"(?:\\ensuremath\s*\{\s*|\$\s*)?"
        r"\\(?:times|cdot)\s*10\s*\^\s*\{?\s*(?P<e>[-+]?\d+)\s*\}?"
    )
    for match in tex_scientific.finditer(body):
        try:
            value = Decimal(match.group("m")) * (Decimal(10) ** int(match.group("e")))
        except (InvalidOperation, ValueError):
            continue
        percent = bool(
            re.search(
                r"(?:\\%|\\percent|\bpercent\b)",
                body[match.end() : match.end() + 24],
            )
        )
        found.append((match.group(0), value, percent))
        occupied.append((match.start(), match.end()))
    for match in NUMBER_TOKEN.finditer(body):
        if any(start <= match.start() < stop for start, stop in occupied):
            continue
        try:
            value = Decimal(match.group(0))
        except InvalidOperation:
            continue
        percent = bool(
            re.search(r"^\s*(?:\\%|\\percent|percent\b)", body[match.end() :])
        )
        found.append((match.group(0), value, percent))
    return found


class _NumberIndex:
    """Sorted finite stored values; answers 'is there a value within tolerance of center' by bisection."""

    __slots__ = ("values",)

    def __init__(self, values: Iterable[Decimal]) -> None:
        self.values = tuple(sorted(v for v in values if v.is_finite()))

    def __len__(self) -> int:
        return len(self.values)

    def __iter__(self):
        return iter(self.values)

    def contains_within(self, center: Decimal, tolerance: Decimal) -> bool:
        from bisect import bisect_left
        i = bisect_left(self.values, center - tolerance)
        return i < len(self.values) and self.values[i] <= center + tolerance


def _number_matches_json(token: str, reported: Decimal, percent: bool, values: Iterable[Decimal]) -> bool:
    plain_match = re.search(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)", token)
    plain = plain_match.group(0) if plain_match else token
    decimal_places = len(plain.partition(".")[2]) if "." in plain else 0
    tolerance = Decimal("0.5") * (Decimal(10) ** -decimal_places)
    exponent_match = re.search(r"[eE]([-+]?\d+)", token)
    if exponent_match is None:
        exponent_match = re.search(
            r"\\(?:times|cdot)\s*10\s*\^\s*\{?\s*([-+]?\d+)", token
        )
    if exponent_match is not None:
        tolerance *= Decimal(10) ** int(exponent_match.group(1))
    candidates = (
        ((reported / Decimal(100), tolerance / Decimal(100)), (reported, tolerance))
        if percent
        else ((reported, tolerance),)
    )
    index = values if isinstance(values, _NumberIndex) else _NumberIndex(values)
    for candidate, candidate_tolerance in candidates:
        # Formatting a stored result to the precision shown by the macro is
        # a valid trace; the half-unit tolerance admits that rounding only.
        if index.contains_within(candidate, candidate_tolerance):
            return True
    return False


def _raw_prose_numbers(main_source: str, *, offsets: bool = False) -> list[tuple[str, int]]:
    inspectable = list(_body_mask(main_source, mask_math=True))
    setup = _setup_paragraph_range(main_source)
    if setup:
        _mask_range(inspectable, *setup)
    # The contract permits parameter tables here as an extension of setup.
    # Apply exactly the setup literal exemption; macro provenance is still
    # checked independently by number_tracing_gate, including table macros.
    for start, stop in _simulation_parameter_table_ranges(main_source):
        _mask_range(inspectable, start, stop)
    masked = "".join(inspectable)
    ieee_identifier_ranges = tuple(
        match.span()
        for match in re.finditer(
            r"\bIEEE\s+802\.\d+[A-Za-z]+\b", masked, re.IGNORECASE
        )
    )
    findings: list[tuple[str, int]] = []
    for match in NUMBER_TOKEN.finditer(masked):
        token = match.group(0)
        start, stop = match.span()
        prefix = masked[max(0, start - 48) : start]
        suffix = masked[stop : stop + 8]
        if any(
            identifier_start <= start and stop <= identifier_stop
            for identifier_start, identifier_stop in ieee_identifier_ranges
        ):
            continue
        if re.match(r"-(?:QAM|PSK|PAM|FSK|ary)\b", suffix, re.IGNORECASE):
            continue
        if re.search(r"(?:\bRel-|\bRelease\s)$", prefix, re.IGNORECASE):
            continue
        if re.search(
            r"\b(?:Fig(?:ure)?s?\.?|Sec(?:tion)?s?\.?|Table|Eq(?:uation)?s?\.?|"
            r"Lemma|Proposition|Theorem|Corollary|Remark|Algorithm|Appendix)"
            r"\s*(?:~|\\,)?\s*$",
            prefix,
            re.IGNORECASE,
        ):
            continue
        # The token boundaries exclude identifiers such as 6G and 3GPP.  Years
        # are bibliographic context, not reported result values.
        try:
            integer = int(token)
        except ValueError:
            integer = -1
        if 1900 <= integer <= 2099:
            continue
        findings.append((token, start if offsets else _line_number(main_source, start)))
    return findings


def number_tracing_gate(run_dir: Path) -> GateResult:
    required = [run_dir / "main.tex", run_dir / "results.json", run_dir / "results.tex"]
    missing = [path.name for path in required if not path.is_file()]
    sim_dir = run_dir / "sim"
    if not sim_dir.is_dir():
        missing.append("sim/")
    if missing:
        return GateResult(
            "number_tracing",
            False,
            "required provenance artifacts are missing",
            tuple(f"Missing {name}." for name in missing),
        )

    details: list[str] = []
    try:
        results_data = json.loads((run_dir / "results.json").read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        return GateResult(
            "number_tracing",
            False,
            "results.json is invalid",
            (str(exc),),
        )
    json_values = _NumberIndex(_json_numbers(results_data))
    if not json_values:
        details.append("results.json contains no numeric values.")

    results_source = (run_dir / "results.tex").read_text(encoding="utf-8-sig", errors="replace")
    definitions = _parse_macro_definitions(results_source)
    numeric_definitions = [
        (name, body, offset, _reported_numbers(body))
        for name, body, offset in definitions
        if _reported_numbers(body)
    ]
    if not numeric_definitions:
        details.append("results.tex defines no numeric result macros with \\newcommand.")
    for name, _body, offset, reported_values in numeric_definitions:
        for token, value, percent in reported_values:
            if not _number_matches_json(token, value, percent, json_values):
                line = _line_number(results_source, offset)
                details.append(
                    f"results.tex:{line}: \\{name} value {token!r} is not traceable "
                    "to a numeric value in results.json."
                )

    producers: list[str] = []
    for script in sorted(sim_dir.rglob("*.py")):
        try:
            script_source = script.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError):
            continue
        try:
            tree = ast.parse(script_source, filename=str(script))
        except SyntaxError:
            continue
        string_literals = {
            node.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
        }
        call_names: set[str] = set()
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if isinstance(node.func, ast.Attribute):
                call_names.add(node.func.attr)
            elif isinstance(node.func, ast.Name):
                call_names.add(node.func.id)
        names_inputs = any("results.json" in value for value in string_literals)
        names_output = any("results.tex" in value for value in string_literals)
        reads_data = bool(
            call_names & {"load", "loads", "read", "read_text", "readlines"}
        )
        writes_tex = bool(
            call_names & {"dump", "print", "write", "writelines", "write_text"}
        )
        if names_inputs and names_output and reads_data and writes_tex:
            producers.append(str(script.relative_to(run_dir)))
    if not producers:
        details.append(
            "No Python generator under sim/ reads results.json and writes results.tex."
        )

    dependencies: set[Path] = set()
    try:
        main_source = _flatten_tex_inputs_for_gate(
            run_dir, run_dir / "main.tex", dependencies=dependencies
        )
    except (OSError, ValueError) as exc:
        details.append(f"Cannot expand manuscript TeX inputs: {exc}")
        main_source = _read_gate_text(run_dir / "main.tex", errors="replace")
    main_source = _typed_gate_source(run_dir, main_source)
    visible = _body_mask(main_source, mask_math=False)
    sections = list(SECTION_PATTERN.finditer(visible))
    model_start = next((m.end() for m in sections
                        if m.group("title").strip().casefold()
                        in {"system model", "system model and problem formulation"}), None)
    results_start = next((m.start() for m in sections
                          if m.group("title").strip().casefold() == "simulation results"), None)
    if model_start is not None and results_start is not None and model_start < results_start:
        model_body = visible[model_start:results_start]
        outcome = re.compile(r"(?:Res)?(?:Headline|Axis|Axes|Control)[A-Za-z0-9_]*$")
        aliases = {name for name, _, _ in definitions if outcome.fullmatch(name)}
        all_definitions = definitions + _parse_macro_definitions(main_source)
        while True:
            more = {name for name, body, _ in all_definitions
                    if any(token in aliases or outcome.fullmatch(token)
                           for token in re.findall(r"\\([A-Za-z@]+)", body))}
            if more <= aliases:
                break
            aliases.update(more)
        for match in re.finditer(r"\\([A-Za-z@]+)\b", model_body):
            if match[1] not in aliases and not outcome.fullmatch(match[1]):
                continue
            details.append(
                f"{_location(main_source, model_start + match.start())}: "
                f"measured-outcome macro {match.group(0)!r} appears before Simulation Results."
            )
    if (run_dir / "results.tex").resolve() not in dependencies:
        details.append("main.tex does not input results.tex.")
    for token, offset in _raw_prose_numbers(main_source, offsets=True):
        details.append(
            f"{_location(main_source, offset)}: raw numeric literal {token!r} in prose."
        )

    if details:
        return GateResult(
            "number_tracing",
            False,
            f"{len(details)} provenance or raw-number violation(s)",
            tuple(details),
        )
    return GateResult(
        "number_tracing",
        True,
        f"{len(numeric_definitions)} numeric macros traced; no raw prose literals",
        (),
    )


# These expressions transcribe only the exact register/process vocabulary in
# AGENTS.md and TASK.md.  Broader stylistic judgment belongs to the reviewer.
REGISTER_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    *tuple((word, re.compile(r"\b" + re.escape(word) + r"\b", re.I))
           for word in ("falsification", "registered", "registration", "protocol",
                        "cohort", "denominator", "seed", "audit", "gate",
                        "pre-registered")),
    ("test failed", re.compile(r"\btest\s+failed\b", re.I)),
    ("test passed", re.compile(r"\btest\s+passed\b", re.I)),
    (
        "sweep",
        re.compile(r"(?<!\bbeam[ -])\b(?:sweep(?:s|ing|ed)?|swept)\b", re.I),
    ),
    ("held-out", re.compile(r"\bheld(?:\s*[-–—]+|\s+)out\b", re.I)),
    ("holdout", re.compile(r"\bholdout\b", re.I)),
    ("disclosed", re.compile(r"\bdisclosed\b", re.I)),
    ("predeclared", re.compile(r"\bpredeclared\b", re.I)),
    (
        "previously untouched",
        re.compile(r"\bpreviously\s+untouched\b", re.I),
    ),
    (
        "evaluation-driven",
        re.compile(r"\bevaluation\s*[-–—]\s*driven\b", re.I),
    ),
    ("distill", re.compile(r"\bdistill(?:s|ed|ing|ation)?\b", re.I)),
    ("certify", re.compile(r"\bcertif(?:y|ies|ied|ying|ication)\b", re.I)),
    ("leverage", re.compile(r"\bleverag(?:e|es|ed|ing)\b", re.I)),
    ("delve", re.compile(r"\bdelv(?:e|es|ed|ing)\b", re.I)),
    ("showcase", re.compile(r"\bshowcas(?:e|es|ed|ing)\b", re.I)),
    ("genuinely", re.compile(r"\bgenuinely\b", re.I)),
    ("tier", re.compile(r"\btiers?\b", re.I)),
    ("freeze", re.compile(r"\b(?:freeze|freezes|freezing|froze|frozen)\b", re.I)),
    ("ledger", re.compile(r"\bledgers?\b", re.I)),
)


def _is_tex_identifier_match(text: str, offset: int) -> bool:
    """Return whether a prose-shaped match is a TeX control identifier.

    Command arguments such as labels, citations, and file names are already
    masked by :func:`_body_mask`.  This final check exempts a bare custom
    control sequence (for example ``\\holdout``), whose name is an identifier
    rather than rendered manuscript prose.
    """

    return offset > 0 and text[offset - 1] == "\\"


def _sentence_window(text: str, offset: int) -> str:
    start = max(text.rfind(mark, 0, offset) for mark in (".", "!", "?", "\n"))
    stops = [position for mark in (".", "!", "?", "\n") if (position := text.find(mark, offset)) >= 0]
    stop = min(stops) if stops else len(text)
    return text[start + 1 : stop]


def _licensed_contribution_list_span(source: str) -> tuple[int, int] | None:
    """Locate the one STYLE.md-licensed Introduction contribution list."""

    chars = list(source)
    _mask_comments(chars, source)
    cleaned = "".join(chars)
    sections = list(SECTION_PATTERN.finditer(cleaned))
    introduction: tuple[int, int] | None = None
    for index, section in enumerate(sections):
        title = re.sub(r"\s+", " ", section.group("title")).strip().casefold()
        if title != "introduction":
            continue
        stop = sections[index + 1].start() if index + 1 < len(sections) else len(source)
        introduction = (section.end(), stop)
        break
    if introduction is None:
        return None
    start, stop = introduction
    intro = cleaned[start:stop]
    lead = re.search(
        r"The\s+main\s+contributions\s+of\s+this\s+paper\s+are\s+"
        r"summarized\s+as\s+follows\.",
        intro,
        re.IGNORECASE,
    )
    if lead is None:
        return None
    begin = re.search(r"\\begin\s*\{itemize\}", intro[lead.end() :], re.IGNORECASE)
    if begin is None:
        return None
    begin_at = lead.end() + begin.start()
    end = re.search(r"\\end\s*\{itemize\}", intro[begin_at:], re.IGNORECASE)
    if end is None:
        return None
    end_at = begin_at + end.end()
    body = intro[begin_at:end_at]
    item_count = len(re.findall(r"\\item(?:\s*\[[^]]*\])?\s+", body))
    if not 2 <= item_count <= 4:
        return None
    return start + begin_at, start + end_at


def _licensed_benchmark_list_span(source: str) -> tuple[int, int] | None:
    """One named-scheme itemize, immediately after its Results-only lead-in.

    Validate the structural license, not benchmark fairness or the identity
    of the proposed method. Those require the manuscript/evidence audit.
    """
    cleaned = _body_mask(source, mask_math=False)
    sections = list(SECTION_PATTERN.finditer(cleaned))
    for index, section in enumerate(sections):
        title = re.sub(r'\s+', ' ', section.group('title')).strip().casefold()
        if title != 'simulation results':
            continue
        start = section.end()
        stop = sections[index + 1].start() if index + 1 < len(sections) else len(cleaned)
        text = cleaned[start:stop]
        lead = re.search(r'For\s+comparison\s+purposes,\s+we\s+consider\s+the\s+'
                         r'following\s+schemes:\s*(?P<begin>\\begin\s*\{itemize\})', text)
        if lead is None:
            return None
        end = re.search(r'\\end\s*\{itemize\}', text[lead.end():])
        if end is None:
            return None
        body = text[lead.end():lead.end() + end.start()]
        if re.search(r'\\(?:begin|end)\s*\{(?:itemize|enumerate)\}', body):
            return None
        items = list(re.finditer(r'\\item\b', body))
        if not items or body[:items[0].start()].strip():
            return None
        for number, item in enumerate(items):
            item_stop = items[number + 1].start() if number + 1 < len(items) else len(body)
            content = body[item.end():item_stop].strip()
            bold = re.match(r'\\textbf\s*\{', content)
            if bold is None:
                return None
            name_end = _balanced_end(content, bold.end() - 1, '{', '}')
            if (name_end is None or not content[bold.end():name_end - 1].strip()
                    or not content[name_end:].strip(' \t\r\n:.-')):
                return None
        return start + lead.start('begin'), start + lead.end() + end.end()
    return None


def _abstract_style_details(source: str, prose: str) -> list[str]:
    """Narrow abstract syntax checks, not a model of scientific contribution.

    In particular, a results lead is allowed; a setup lead followed by what
    the experiment uses/configures is not. Essential method assumptions and
    honest central tradeoffs are not prohibited by keyword or sign checks.
    """
    chars = list(source)
    _mask_comments(chars, source)
    cleaned = "".join(chars)
    setup = re.compile(
        r"(?:\A|[.!?]\s+)(?P<setup>"
        r"(?:in|for)\s+(?:(?:our|the|these)\s+)?simulations?\s*,?\s+"
        r"(?:we\s+(?:use|set|assume|generate|simulate|consider)\b|"
        r"(?:(?:the|our)\s+)?(?:encoder|decoder|detector|receiver|system|model|"
        r"network|channel|experiment)\s+"
        r"(?:uses?|receives?|assumes?|has|is\s+(?:given|supplied|set|configured))\b)"
        r"|(?:the|our)\s+simulation\s+(?:setup|configuration)\b)",
        re.I,
    )
    bookkeeping = re.compile(
        r"\b(?:confidence\s+intervals?|(?:trial|sample)\s+(?:counts?|sizes?)|"
        r"random\s+seeds?|bootstrap\s+(?:procedures?|samples?))\b|"
        r"(?:\b\d+|\\[A-Za-z@]+)\s+(?:independent\s+)?trials?\b",
        re.I,
    )
    details = []
    for abstract in re.finditer(
        r"\\begin\s*\{abstract\}(?P<body>.*?)\\end\s*\{abstract\}",
        cleaned, re.S,
    ):
        start, stop = abstract.span("body")
        body = prose[start:stop]
        # Preserve source offsets while accepting a leading newline/indent.
        leading = len(body) - len(body.lstrip())
        for match in setup.finditer(body[leading:]):
            line = _location(source, start + leading + match.start("setup"))
            details.append(
                f"{line}: abstract setup narration; move configuration "
                "to the body and connect method directly to the finding."
            )
        for match in bookkeeping.finditer(body):
            if _is_tex_identifier_match(body, match.start()):
                continue
            line = _location(source, start + match.start())
            details.append(
                f"{line}: abstract statistical bookkeeping "
                f"({match.group(0)!r}) belongs in the body, not the abstract."
            )
    return details


def _acronym_style_details(source: str, prose: str) -> list[str]:
    """Check observed short forms and local expansions, not a field lexicon.

    Initial-letter alignment is syntactic, not verification that an expansion
    has the right scientific meaning. All masks retain source offsets.
    """
    # Accent decoding changes character offsets. Rebuild the mask from that
    # same source rather than mixing normalized prose with raw scope spans.
    source = _normalize_tex_text(source)
    prose = _body_mask(source, mask_math=True)
    chars = list(prose)
    for match in re.finditer(
        r"\\(?:title|(?:sub)*section)\*?\s*(?:\[[^\]]*\]\s*)?\{", prose
    ):
        end = _balanced_end(prose, match.end() - 1, "{", "}")
        if end is not None:
            _mask_range(chars, match.start(), end)
    # Retain human-visible formatted words but not TeX formatting syntax.
    for match in re.finditer(r"\\(?:textit|textbf|textrm|textnormal|emph)\s*\{", prose):
        _mask_range(chars, match.start(), match.end())
    for i, char in enumerate(chars):
        if char in "{}~":
            chars[i] = " "
    visible = "".join(chars)
    cleaned = _body_mask(source, mask_math=False)
    abstracts = list(re.finditer(
        r"\\begin\s*\{abstract\}(?P<body>.*?)\\end\s*\{abstract\}", cleaned, re.S))
    scopes = [("abstract", *match.span("body")) for match in abstracts]
    body_chars = list(visible)
    for match in abstracts:
        _mask_range(body_chars, match.start(), match.end())
    for match in re.finditer(
        r"\\begin\s*\{IEEEkeywords\}.*?\\end\s*\{IEEEkeywords\}", cleaned, re.S):
        _mask_range(body_chars, match.start(), match.end())
    # The abstract, title and keywords do not establish a body definition.
    first_section = SECTION_PATTERN.search(cleaned)
    if first_section:
        _mask_range(body_chars, 0, first_section.start())
    for section in SECTION_PATTERN.finditer(cleaned):
        if section.group("title").strip().casefold() in {"references", "bibliography"}:
            _mask_range(body_chars, section.start(), len(source))
            break
    scopes.append(("main text", 0, len(source)))

    token_pattern = re.compile(r"\b[A-Za-z0-9]{2,6}\b")
    unit_symbols = {"Hz", "kHz", "MHz", "GHz", "dB", "dBm", "dBi",
                    "m", "km", "cm", "ms", "µs", "ns", "W", "mW",
                    "bit/s/Hz", "bps"}
    word_pattern = re.compile(r"[^\W\d_]+")  # Unicode letters, including Cramér.
    roman_pattern = re.compile(
        r"M{0,3}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})"
    )

    def parenthesized(text, use):
        opening = use.start() - 1
        while opening >= 0 and text[opening].isspace():
            opening -= 1
        if (opening >= 0 and text[opening] == "("
                and re.match(r"\s*\)", text[use.end():])):
            return opening
        return None

    def expansion(text, opening, short):
        if opening is None:
            return None
        # At most ten adjacent words immediately before the parenthesis. Do
        # not pull initials across a sentence, comma or another parenthesis.
        words = []
        stop = opening
        for word in reversed(list(word_pattern.finditer(text, 0, opening))):
            if (not re.fullmatch(r"[\s\-–—]*", text[word.end():stop])
                    or _is_tex_identifier_match(text, word.start())):
                break
            words.append(word)
            stop = word.start()
            if len(words) == 10:
                break
        words.reverse()
        letters = [char.casefold() for char in short if char.isalpha()]
        pending = len(letters) - 1
        for index in range(len(words) - 1, -1, -1):
            if words[index].group()[0].casefold() != letters[pending]:
                continue
            pending -= 1
            if pending < 0:
                # Keep compounds intact when digits were ignored, e.g.
                # sixth-generation (6G), rather than recording just generation.
                while index > 0 and re.fullmatch(
                    r"\s*[-–—]+\s*", text[words[index - 1].end():words[index].start()]
                ):
                    index -= 1
                return words[index].start(), tuple(
                    word.group().casefold() for word in words[index:]
                )
        return None

    details = []
    for scope, start, stop in scopes:
        text = (visible if scope == "abstract" else "".join(body_chars))[start:stop]
        candidates = {}
        for match in token_pattern.finditer(text):
            token = match.group()
            if token in unit_symbols:
                continue
            short = token[:-1] if token.endswith("s") else token
            capitals = sum(char.isupper() for char in token)
            # Digit-prefixed forms such as 6G are the specified exception to
            # the two-uppercase-letter criterion. This is not a term list.
            numeric_prefix = re.fullmatch(r"\d+[A-Z]", short)
            if ((capitals < 2 and not numeric_prefix)
                    or short in {"IEEE", "3GPP"}
                    or roman_pattern.fullmatch(short)
                    or _is_tex_identifier_match(text, match.start())):
                continue
            candidates.setdefault(short, []).append(match)
        for short, uses in candidates.items():
            first = uses[0]
            if expansion(text, parenthesized(text, first), short) is None:
                line = _location(source, start + first.start())
                details.append(f"{line}: {scope} first use of {short} "
                               "needs full term followed by abbreviation in parentheses.")
            defined = None
            repeated_definitions = []
            for use in uses:
                opening = parenthesized(text, use)
                full = expansion(text, opening, short)
                if defined is not None and opening is not None:
                    offset = full[0] if full else use.start()
                    line = _location(source, start + offset)
                    details.append(f"{line}: repeated definition of {short} in "
                                   f"{scope}; use its already-defined abbreviation.")
                    repeated_definitions.append((offset, use.end()))
                elif full is not None:
                    defined = (use.end(), full[1])
            if defined is None:
                continue
            defined_end, full_words = defined
            long_pattern = r"\b" + r"[\s\-–—]+".join(
                re.escape(word) for word in full_words
            ) + r"\b"
            for match in re.finditer(long_pattern, text, re.I):
                if (match.start() < defined_end
                        or _is_tex_identifier_match(text, match.start())
                        or any(a <= match.start() < b for a, b in repeated_definitions)):
                    continue
                line = _location(source, start + match.start())
                details.append(f"{line}: repeated expansion of {short} in "
                               f"{scope}; use its already-defined abbreviation.")
    return details


DISPLAY_PATTERN = re.compile(
    r"\\begin\s*\{(?P<env>equation\*?|align\*?|alignat\*?|flalign\*?|"
    r"eqnarray\*?|gather\*?|multline\*?|displaymath)\}(?P<envbody>.*?)"
    r"\\end\s*\{(?P=env)\}|\\\[(?P<bracketbody>.*?)\\\]|"
    r"(?<!\\)\$\$(?P<dollarbody>.*?)\$\$", re.S)
_RELATION_COMMANDS = {
    "le", "leq", "ge", "geq", "subseteq", "subset", "succeq", "preceq",
    "sim", "approx", "equiv", "triangleq", "in", "notin", "ne", "neq",
    "coloneqq", "coloneq", "doteq", "leqslant", "geqslant", "prec", "succ",
}
_INNER_MATH_ENVS = {
    "matrix", "pmatrix", "bmatrix", "Bmatrix", "vmatrix", "Vmatrix",
    "cases", "array", "smallmatrix",
}


def _display_rows(math: str) -> list[tuple[int, int, str]]:
    """Top-level rendered rows: (start, stop, relation/operand projection).

    TeX source newlines are whitespace. Ignore nested operands, scripts and
    matrix/cases rows; aligned/split rows remain real display rows.
    """
    rows = []
    start = i = braces = 0
    brackets = []
    inner = []
    tokens = []

    def finish(stop):
        nonlocal start, tokens
        rows.append((start, stop, ''.join(tokens)))
        start, tokens = stop, []

    while i < len(math):
        if math.startswith(r"\begin", i) or math.startswith(r"\end", i):
            m = re.match(r"\\(begin|end)\s*\{([^{}]+)\}", math[i:])
            if m:
                kind, name = m.groups()
                if name in _INNER_MATH_ENVS:
                    if kind == "begin":
                        if not inner and not braces and not brackets:
                            tokens.append('@')
                        inner.append(name)
                    elif inner and inner[-1] == name:
                        inner.pop()
                i += m.end()
                continue
        if math.startswith(r"\\", i):
            if not braces and not inner and not brackets:
                gap = re.match(r"\\\\\*?(?:\s*\[[^\]]*\])?", math[i:])
                stop = i + gap.end()
                finish(stop)
                i = stop
            else:
                i += 2
            continue
        char = math[i]
        if char == "\\":
            m = re.match(r"\\([A-Za-z]+|.)", math[i:], re.S)
            if m:
                command = m.group(1)
                if command in ('label', 'tag'):
                    argument = re.match(r"\\(?:label|tag)\*?\s*\{[^{}]*\}", math[i:])
                    if argument:
                        i += argument.end()
                        continue
                if command in ('notag', 'nonumber', 'left', 'right', 'big', 'Big', 'bigg', 'Bigg'):
                    i += m.end()
                    continue
                if command in ('text', 'mathrm', 'operatorname'):
                    conjunction = re.match(r"\\(?:text|mathrm|operatorname)\s*\{\s*(?:and|or)\s*\}", math[i:])
                    if conjunction and not braces and not inner and not brackets:
                        tokens.append('|')
                        i += conjunction.end()
                        continue
                if command in ("{", "[", "("):
                    if not braces and not inner and not brackets:
                        tokens.append('@')
                    brackets.append(command)
                elif command in ("}", "]", ")") and brackets:
                    brackets.pop()
                elif not braces and not inner and not brackets:
                    if command in _RELATION_COMMANDS:
                        tokens.append('=')
                    elif command in ("quad", "qquad"):
                        tokens.append('|')
                    elif command in (',', ';', ':', '!', ' '):
                        tokens.append(' ')
                    else:
                        tokens.append('@')
                i += m.end()
                continue
        if char == "{":
            if not braces and not inner and not brackets:
                tokens.append('@')
            braces += 1
        elif char == "}":
            braces = max(0, braces - 1)
        elif not braces and not inner:
            if char in "[(":
                if not brackets:
                    tokens.append('@')
                brackets.append(char)
            elif char in "])" and brackets:
                brackets.pop()
            elif not brackets:
                tokens.append('=' if char in '=<>' else char)
        i += 1
    finish(len(math))
    return rows


def _system_model_display_details(source: str) -> list[str]:
    """One number per independent relation throughout the manuscript.

    Historical helper name retained. Chains and continuation rows belong to
    one relation; nested matrices, cases, scripts and operands are not rows.
    This syntax check does not attempt to judge the quality of the lead-in.
    """
    cleaned = _body_mask(source, mask_math=False)
    original = list(source)
    _mask_comments(original, source)
    original = ''.join(original)
    details = []
    optimization_aligns = []
    for problem in re.finditer(r'\\begin\s*\{subequations\}(.*?)\\end\s*\{subequations\}', original, re.S):
        body = problem.group(1)
        if not re.search(r'\\(?:max|min|maximize|minimize)(?![A-Za-z])|\\operatorname\s*\{(?:max|min)(?:imize)?\}', body):
            continue
        for interruption in re.finditer(r'\\(?:intertext|shortintertext)\s*\{', body):
            line = _location(source, problem.start(1) + interruption.start())
            details.append(f'{line}: optimization problem is split by prose; '
                           'keep its objective and constraints in one subequations/align display.')
        displays = list(DISPLAY_PATTERN.finditer(body))
        for display in displays:
            if display.group('env') in ('align', 'align*', 'alignat', 'alignat*'):
                optimization_aligns.append((problem.start(1) + display.start(),
                                            problem.start(1) + display.end()))
        # Any authored text between objective/constraint displays splits the
        # problem. Labels and TeX whitespace/comments are not prose.
        for left, right in zip(displays, displays[1:]):
            gap = body[left.end():right.start()]
            gap = re.sub(r'\\label\s*\{[^{}]*\}', '', gap)
            if re.search(r'[A-Za-z]', gap):
                line = _location(source, problem.start(1) + left.end())
                details.append(f'{line}: optimization problem is split by prose; '
                               'keep its objective and constraints in one subequations/align display.')
    for display in DISPLAY_PATTERN.finditer(cleaned):
        if any(a <= display.start() and display.end() <= b for a, b in optimization_aligns):
            continue
        group = next(g for g in ('envbody', 'bracketbody', 'dollarbody')
                     if display.group(g) is not None)
        start = display.start(group)
        math = original[start:display.end(group)]

        def row_line(offset):
            offset += len(math[offset:]) - len(math[offset:].lstrip())
            return _location(source, start + offset)

        independent = []
        for offset, stop, tokens in _display_rows(math):
            operators = [m.start() for m in re.finditer('=', tokens)]
            # A separator followed by another left-hand side starts a new
            # relation. A terminal comma, or '= b = c', does not.
            packed = any(re.search(r'[,|&]\s*[^\s&,.|]+', tokens[a + 1:b])
                         for a, b in zip(operators, operators[1:]))
            line = row_line(offset)
            if packed:
                details.append(f'{line}: display packs multiple relations '
                               'into one rendered row; give each relation its own '
                               'row and subnumber within the same display.')
            prefix = tokens[:operators[0]] if operators else tokens
            if (operators or not independent) and prefix.strip(' \t\r\n&,.|'):
                independent.append((offset, stop))
        env = display.group('env') or ''
        if env in ('equation', 'equation*', 'multline', 'multline*', 'displaymath') and len(independent) > 1:
            line = row_line(independent[1][0])
            details.append(f'{line}: {env} bundles multiple relation rows '
                           'under one equation number; use separate equations or '
                           'a parallel align with one label per relation row.')
        if env in ('align', 'alignat', 'flalign', 'eqnarray', 'gather'):
            for offset, stop in independent:
                row = math[offset:stop]
                labels = re.findall(r'\\label\s*\{([^{}]+)\}', row)
                if len(labels) != 1 or re.search(r'\\(?:notag|nonumber)\b', row):
                    line = row_line(offset)
                    details.append(f'{line}: parallel {env} relation needs '
                                   'its own equation number and one label on its row.')
    return details

def _question_mark_details(source: str, prose: str) -> list[str]:
    """Literal body-prose backstop; not a parser of interrogative grammar.

    The existing mask excludes math, comments, references and control arguments.
    Titles in the preamble, macro-expanded prose and figure artwork still need
    the rendered-reader audit specified by STYLE.md.
    """
    return [
        f"{_location(source, match.start())}: question mark "
        "in authored prose; rewrite the question as a declarative statement, "
        "preserving its uncertainty and scope."
        for match in re.finditer(r"[?\uff1f]", prose)
    ]


def _semicolon_details(source: str, prose: str) -> list[str]:
    """Literal prose-only backstop, not a test of sentence coherence.

    The body mask preserves offsets and excludes math and reference text.
    Escaped TeX spacing commands (\\;) are not authored punctuation.
    """
    return [
        f"{_location(source, match.start())}: semicolon "
        "in authored prose; use complete connected sentences or genuine "
        "coordination, preserving the logical relationship."
        for match in re.finditer(r"(?<!\\)[;\uff1b]", prose)
    ]


def _quoted_number_count(text: str, macro_names: set[str]) -> int:
    """Count displayed values, not cross-reference IDs or symbolic arithmetic.

    Every result-macro use counts once, including inside symbolic math. Literal
    scientific notation counts once; math containing variables contributes no
    literal counts. TeX unit/format wrappers are not mathematical variables.
    """
    chars = list(text)
    _mask_comments(chars, text)
    text = "".join(chars)
    text = re.sub(r"\\(?:ref|eqref|autoref|[cC]ref|cite\w*|label)\*?(?:\s*\[[^\]]*\])*\s*\{[^{}]*\}", " ", text)
    count = 0

    def macro(match):
        nonlocal count
        if match.group(1) in macro_names:
            count += 1
            return " "
        return match.group()

    text = re.sub(r"\\([A-Za-z@]+)\b", macro, text)
    numeric = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"
    scientific = re.compile(r"(?:" + numeric + r"\s*(?:\\times|\\cdot|×)\s*)?10\s*\^\s*(?:\{[-+]?\d+\}|[-+]?\d+)")

    def literals(value):
        value = scientific.sub("0", value)
        return len(re.findall(r"(?<![\w.])" + numeric + r"(?![\d.])", value))

    def math(match):
        nonlocal count
        value = match.group()
        value = re.sub(r"\\(?:begin|end)\{[^{}]*\}", "", value)
        value = re.sub(r"\\(?:mathrm|text|textrm)\{(?:dB|dBm|Hz|kHz|MHz|GHz|m|cm|mm|s|ms|W|mW|bits?)\}", "", value)
        value = re.sub(r"\b(?:dBm?|[kMG]?Hz|cm|mm|ms|mW|bits)\b", "", value)
        value = scientific.sub("0", value)
        # e/E belongs to a scientific numeric literal, not a variable.
        symbolic = re.sub(numeric, "", value)
        symbolic = re.sub(r"\\(?:left|right|frac|dfrac|tfrac|sqrt)\b|\\[,;!%]", "", symbolic)
        if not re.search(r"[A-Za-z]|\\[A-Za-z]+", symbolic):
            count += literals(value)
        return " "

    math_pattern = re.compile(
        r"(?<!\\)\$\$.*?(?<!\\)\$\$|(?<!\\)\$.*?(?<!\\)\$|"
        r"\\\(.*?\\\)|\\\[.*?\\\]|"
        r"\\begin\{(?P<mathenv>equation\*?|align\*?|gather\*?|multline\*?)\}.*?\\end\{(?P=mathenv)\}", re.S)
    text = math_pattern.sub(math, text)
    return count + literals(text)


def _exact_json_equal(left, right) -> bool:
    """Deep equality, without evidence replay's numeric tolerance or bool/int aliasing."""
    if type(left) in (int, float) and type(right) in (int, float):
        return left == right
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(_exact_json_equal(left[k], right[k]) for k in left)
    if isinstance(left, list):
        return len(left) == len(right) and all(_exact_json_equal(a, b) for a, b in zip(left, right))
    return left == right


def _v2_verdict_macro_exemptions(run_dir: Path) -> tuple[set[str], list[str]]:
    """Validate v2 bindings before exempting registered verdict quantities.

    research/ is the only Phase B record location; scratch/ is never consulted.
    A same-value scalar alone is not proof that two paths name one statistic.
    """
    try:
        from tools import evidence
    except ImportError:  # wiscientist.py invokes this file as a script, with tools/ on sys.path.
        import evidence
    try:
        protocol = evidence.read_json(run_dir, "sim/protocol.json")
        if not isinstance(protocol, dict) or protocol.get("protocol_version") != 2:
            return set(), []
        paths = set()
        for rule in protocol["verdict_rules"]:
            paths.add(tuple(evidence.path_tokens(rule["statistic"])))
            if "oracle_statistic" in rule:
                paths.add(tuple(evidence.path_tokens(rule["oracle_statistic"])))
            for interval in (rule.get("interval", {}),
                             evidence._oracle_interval(rule) if "oracle_statistic" in rule else {}):
                paths.update(tuple(evidence.path_tokens(p)) for p in interval.values())
        registered = protocol["result_macro_paths"]
        # Fail closed on malformed registered bindings, as before change O2.
        registered_tokens = {name: tuple(evidence.path_tokens(path)) for name, path in registered.items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, evidence.EvidenceError):
        return set(), []  # Missing/malformed protocols do not relax the existing gate.

    details = []
    bindings = dict(registered)
    origins = dict.fromkeys(bindings, "sim/protocol.json result_macro_paths")
    blocked = set()
    record_path = "research/phase_b_macro_bindings.json"
    record_file = run_dir / record_path
    if record_file.exists() or record_file.is_symlink():
        try:
            extra = evidence.read_json(run_dir, record_path)
            if not isinstance(extra, dict):
                raise evidence.EvidenceError("expected an object mapping macro names to JSON path strings")
            non_paths = [name for name, path in extra.items() if not isinstance(path, str)]
            if non_paths:
                details.append(
                    f"{record_path}: {len(non_paths)} of {len(extra)} entries are not JSON-path strings; "
                    f"file ignored for exemptions (first 3 macros: {', '.join(non_paths[:3])})")
                extra = {}  # Reject the whole Phase B file; retain registered Phase A bindings.
            for name, path in extra.items():
                origins[name] = record_path
                bindings[name] = path
                try:
                    if not re.fullmatch(r"[A-Za-z]+", name):
                        raise evidence.EvidenceError("macro name must contain ASCII letters only, without a backslash")
                    tokens = tuple(evidence.path_tokens(path))
                    if name in registered_tokens and tokens != registered_tokens[name]:
                        raise evidence.EvidenceError("cannot replace the macro's registered Phase A path")
                except evidence.EvidenceError as exc:
                    blocked.add(name)
                    details.append(f"{record_path}: {name}: {exc}; not exempt")
        except (OSError, ValueError, evidence.EvidenceError) as exc:
            details.append(f"{record_path}: {exc}; no Phase B bindings accepted")

    try:
        data = evidence.read_json(run_dir, "results.json")
        definitions = _parse_macro_definitions(evidence.safe_file(run_dir, "results.tex").read_text())
    except (OSError, ValueError, evidence.EvidenceError) as exc:
        return set(), details + [f"verdict macro bindings: {exc}; no exemptions accepted"]
    by_name = {}
    for definition in definitions:
        by_name.setdefault(definition[0], []).append(definition)

    def parent(tokens):
        value = data
        for token in tokens[:-1]:
            value = value[int(token)] if isinstance(value, list) else value[token]
        return value

    parents = {}
    for tokens in paths:
        if tokens[-1] in {"value", "ci95_low", "ci95_high"}:
            try:
                value = parent(tokens)
                if isinstance(value, dict) and tokens[-1] in value:
                    parents.setdefault(tokens[-1], []).append(value)
            except (KeyError, IndexError, TypeError, ValueError):
                pass  # Unresolvable rule paths cannot establish an alias.

    names = set()
    for name, path in bindings.items():
        if name in blocked:
            continue
        try:
            if name not in by_name:
                raise evidence.EvidenceError("macro is missing from results.tex")
            evidence.macro_bindings_check(run_dir, {name: path}, _inputs=(data, by_name[name]))
            tokens = tuple(evidence.path_tokens(path))
            if tokens in paths or (tokens[-1] in parents and any(
                    _exact_json_equal(parent(tokens), other) for other in parents[tokens[-1]])):
                names.add(name)
        except (OSError, ValueError, KeyError, IndexError, TypeError, evidence.EvidenceError) as exc:
            details.append(f"{origins[name]}: {name}: {exc}; not exempt")
    return names, details


def _v2_interval_macro_names(run_dir: Path) -> set[str]:
    """Compatibility name for callers of the earlier interval-only helper."""
    return _v2_verdict_macro_exemptions(run_dir)[0]


def _discussion_number_counts(source: str, results_source: str,
                              interval_macro_names: set[str] | None = None) -> list[tuple[str, int]]:
    """Return one count per referenced result label/paragraph and Conclusion.

    Figure/table floats, the setup paragraph and benchmark lists are excluded.
    Captions never consume a discussion paragraph's budget.
    """
    macros = {name for name, _, _ in _parse_macro_definitions(results_source)}
    chars = list(source)
    _mask_comments(chars, source)
    source = "".join(chars)
    counts = []
    scope = _simulation_results_range(source)
    if scope:
        start, stop = scope
        section = source[start:stop]
        figures = list(FIGURE_ENVIRONMENT_PATTERN.finditer(section))
        labels = {label for figure in figures for label in re.findall(r"\\label\s*\{([^{}]+)\}", figure.group())}
        setup = _setup_paragraph_range(source)
        chars = list(section)
        if setup:
            _mask_range(chars, max(0, setup[0] - start), min(len(chars), setup[1] - start))
        section = "".join(chars)
        section = re.sub(r"\\begin\{(?P<env>figure\*?|table\*?|itemize)\}.*?\\end\{(?P=env)\}", "\n\n", section, flags=re.S)
        for paragraph in re.split(r"(?:\r?\n[ \t]*){2,}|\\par\b", section):
            refs = {label.strip() for match in re.finditer(r"\\(?:ref|autoref|[cC]ref)\*?\s*\{([^{}]+)\}", paragraph) for label in match.group(1).split(',')}
            if interval_macro_names:
                paragraph = re.sub(r"\\([A-Za-z@]+)\b",
                                   lambda m: " " if m.group(1) in interval_macro_names else m.group(), paragraph)
            for label in sorted(labels & refs):
                counts.append((label, _quoted_number_count(paragraph, macros)))
    sections = list(SECTION_PATTERN.finditer(source))
    for index, heading in enumerate(sections):
        if heading.group('title').strip().casefold() not in ('conclusion', 'conclusions'):
            continue
        stop = sections[index + 1].start() if index + 1 < len(sections) else len(source)
        conclusion = source[heading.end():stop]
        conclusion = re.split(r"\\(?:appendix|appendices|bibliography|begin\{thebibliography\}|end\{document\})\b", conclusion)[0]
        counts.append(('Conclusion', _quoted_number_count(conclusion, macros)))
    return counts


def style_lint_gate(run_dir: Path) -> GateResult:
    main_path = run_dir / "main.tex"
    if not main_path.is_file():
        return GateResult("style_lint", False, "main.tex is missing", (str(main_path),))
    try:
        source = _flatten_tex_inputs_for_gate(run_dir, main_path)
    except (OSError, ValueError) as exc:
        return GateResult(
            "style_lint",
            False,
            "Manuscript TeX inputs cannot be expanded",
            (str(exc),),
        )
    prose = _body_mask(source, mask_math=True)
    source = _typed_gate_source(run_dir, source)
    prose = _body_mask(source, mask_math=True)
    details: list[str] = _abstract_style_details(source, prose)
    # Keep the preamble: theorem style overrides usually precede the body.
    theorem_source = list(source)
    _mask_comments(theorem_source, source)
    if re.search(r"\\(?:newtheoremstyle|theoremstyle)(?![A-Za-z@])", "".join(theorem_source)):
        details.append(r"theorem style override; use IEEEtran's default \newtheorem")
    details.extend(_acronym_style_details(source, prose))
    details.extend(_system_model_display_details(source))
    details.extend(_question_mark_details(source, prose))
    details.extend(_semicolon_details(source, prose))
    results_path = run_dir / "results.tex"
    results_source = results_path.read_text(encoding="utf-8-sig") if results_path.exists() else ""
    exempt_macros, binding_details = _v2_verdict_macro_exemptions(run_dir)
    details.extend(binding_details)
    for label, count in _discussion_number_counts(source, results_source, exempt_macros):
        if count > 2:
            if label == "Conclusion":
                details.append(f"Conclusion quotes {count} numbers; state findings as trends and insights and keep at most two numbers")
            else:
                details.append(f"{label} paragraph quotes {count} numbers; describe the trend and the reason in words and keep at most two numbers")

    statement = re.compile(
        r"\\begin\s*\{(?P<env>theorem|lemma|proposition)\}.*?"
        r"\\end\s*\{(?P=env)\}", re.DOTALL | re.IGNORECASE
    )
    display_env = re.compile(
        r"\\begin\s*\{(?:equation\*?|align\*?|gather\*?|multline\*?)\}",
        re.IGNORECASE,
    )
    for match in statement.finditer(_body_mask(source, mask_math=False)):
        count = len(display_env.findall(match.group(0)))
        if count > 2:
            details.append(
                f"{_location(source, match.start())}: formal statement "
                f"contains {count} equation environments; at most two are allowed."
            )

    for label, pattern in REGISTER_PATTERNS:
        for match in pattern.finditer(prose):
            if _is_tex_identifier_match(prose, match.start()):
                continue
            details.append(
                f"{_location(source, match.start())}: forbidden vocabulary "
                f"{label!r} ({match.group(0)!r})."
            )

    not_but = re.compile(
        r"\bit(?:['’]|\\textquotesingle)?s\s+not\b[^.!?\n]{0,140}\bbut\b"
        r"|\bit\s+is\s+not\b[^.!?\n]{0,140}\bbut\b",
        re.I,
    )
    for match in not_but.finditer(prose):
        details.append(
            f"{_location(source, match.start())}: forbidden "
            "'It is not X but Y' construction."
        )

    for sentence in re.finditer(r"[^.!?\n]*(?:[—]|---)[^.!?\n]*(?:[—]|---)[^.!?\n]*", prose):
        details.append(
            f"{_location(source, sentence.start())}: em-dash chain."
        )

    body_no_bib = _body_mask(source, mask_math=False)
    licensed_lists = [span for span in (_licensed_contribution_list_span(source),
                                       _licensed_benchmark_list_span(source)) if span is not None]
    construct_patterns = (
        ("itemize/enumerate in prose", re.compile(r"\\begin\s*\{(?P<env>itemize|enumerate)\}")),
        ("\\emph in body text", re.compile(r"\\emph\s*\{")),
        ("Proof sketch", re.compile(r"\bProof\s+sketch\b", re.I)),
    )
    for label, pattern in construct_patterns:
        for match in pattern.finditer(body_no_bib):
            if (
                label == "itemize/enumerate in prose"
                and match.groupdict().get("env", "").casefold() == "itemize"
                and any(span[0] == match.start() for span in licensed_lists)
            ):
                continue
            if label == "itemize/enumerate in prose":
                expected = (
                    f"{match.group('env')} is not licensed here. A scheme list is licensed only in "
                    'the Simulation Results section, immediately after the sentence "For comparison purposes, '
                    'we consider the following schemes:", with every item starting \\textbf{Name.}; '
                    'the Introduction contribution list is licensed only after "The main contributions '
                    'of this paper are summarized as follows."; anywhere else write the content as prose. '
                    '(itemize/enumerate in prose)')
            elif label == "\\emph in body text":
                expected = r"forbidden \emph in body text; use ordinary prose without emphasis."
            else:
                expected = ('forbidden Proof sketch; give a complete proof' +
                            ('.' if _paper_profile(run_dir)[0] == 'analysis' else
                             ' or exactly "The details are omitted due to space limitation."'))
            details.append(f"{_location(source, match.start())}: {expected}")

    titled_environment = re.compile(
        r"\\begin\s*\{(?:lemma|proposition)\}\s*\[[^\]]+\]", re.I
    )
    titled_header = re.compile(
        r"(?m)^[ \t]*(?:\\noindent\s*)?"
        r"(?:\\(?:textbf|textit)\s*\{\s*)?(?:Lemma|Proposition)\s*"
        r"(?:~?\s*(?:\\ref\s*\{[^{}]+\}|\d+))?"
        r"\s*\([^\n)]+\)",
        re.I,
    )
    titled_first_content = re.compile(
        r"\\begin\s*\{(?:lemma|proposition)\}\s*"
        r"(?:\\label\s*\{[^{}]+\}\s*)?(?:\\(?:textbf|textit|textnormal)\s*\{\s*)?"
        r"\([^\n)]+\)",
        re.I,
    )
    titled_paragraph = re.compile(
        r"\\paragraph\s*\{\s*(?:Lemma|Proposition)\s+\d+\s*\([^{}\n)]+\)",
        re.I,
    )
    for pattern in (
        titled_environment,
        titled_header,
        titled_first_content,
        titled_paragraph,
    ):
        for match in pattern.finditer(body_no_bib):
            details.append(
                f"{_location(source, match.start())}: lemma/proposition "
                "header carries a parenthetical title."
            )

    # Keep the report deterministic if overlapping expressions find the same
    # exact violation.
    details = list(dict.fromkeys(details))
    if details:
        return GateResult(
            "style_lint",
            False,
            f"{len(details)} style-contract violation(s)",
            tuple(details),
        )
    return GateResult("style_lint", True, "no mechanical style violations", ())


SECTION_PATTERN = re.compile(
    r"\\section\*?\s*(?:\[[^\]]*\]\s*)?\{(?P<title>[^{}]*)\}",
    re.IGNORECASE,
)

FIGURE_ENVIRONMENT_PATTERN = re.compile(
    r"\\begin\s*\{(?P<env>figure\*?)\}.*?"
    r"\\end\s*\{(?P=env)\}",
    re.DOTALL | re.IGNORECASE,
)


def _simulation_results_range(source: str) -> tuple[int, int] | None:
    """Return the source range after the Simulation Results heading."""

    chars = list(source)
    _mask_comments(chars, source)
    cleaned = "".join(chars)
    sections = list(SECTION_PATTERN.finditer(cleaned))
    for index, section in enumerate(sections):
        title = re.sub(r"\s+", " ", section.group("title")).strip()
        if title.casefold() != "simulation results":
            continue
        if index + 1 < len(sections):
            stop = sections[index + 1].start()
        else:
            document_end = re.search(
                r"\\end\s*\{document\}", cleaned[section.end() :], re.IGNORECASE
            )
            stop = (
                section.end() + document_end.start()
                if document_end is not None
                else len(source)
            )
        return section.end(), stop
    return None


def _has_paragraph_prose(chunk: str) -> bool:
    """Return whether a TeX paragraph chunk contains rendered prose."""

    # Formatting and cross-reference control sequences do not themselves make
    # a prose paragraph. Their literal surrounding words, captions excluded,
    # remain available to this test.
    candidate = re.sub(r"\\[A-Za-z@]+\*?", " ", chunk)
    candidate = re.sub(r"[{}\[\]~]", " ", candidate)
    return bool(re.search(r"[A-Za-z]{2,}", candidate))


def _simulation_parameter_table_ranges(
    source: str, *, include_float: bool = False
) -> list[tuple[int, int]]:
    """Find setup tabulars only within Simulation Results, ignoring comments."""
    section_range = _simulation_results_range(source)
    if section_range is None:
        return []
    chars = list(source)
    _mask_comments(chars, source)
    cleaned = "".join(chars)
    start, stop = section_range
    tabulars = list(re.finditer(
        r"\\begin\s*\{(?P<env>tabular\*?)\}.*?\\end\s*\{(?P=env)\}",
        cleaned[start:stop], re.DOTALL,
    ))
    ranges = [(start + item.start(), start + item.end()) for item in tabulars]
    if include_float:
        # Captions/layout in a parameter-table float are not prose paragraphs.
        for table in re.finditer(
            r"\\begin\s*\{(?P<env>table\*?)\}.*?\\end\s*\{(?P=env)\}",
            cleaned[start:stop], re.DOTALL,
        ):
            left, right = start + table.start(), start + table.end()
            if any(left <= a and b <= right for a, b in ranges):
                ranges.append((left, right))
    return ranges


def _simulation_results_structure(
    source: str,
) -> tuple[list[set[str]], list[set[str]]] | None:
    """Collect figure labels and references in prose, not captions or equations.

    Prelude paragraphs have no quota. Coverage is checked by cross-reference,
    so extra setup/benchmark paragraphs cannot hide an undiscussed figure.
    """

    section_range = _simulation_results_range(source)
    if section_range is None:
        return None
    start, stop = section_range
    section = source[start:stop]

    chars = list(section)
    _mask_comments(chars, section)
    cleaned = "".join(chars)
    figures = list(FIGURE_ENVIRONMENT_PATTERN.finditer(cleaned))
    for figure in figures:
        _mask_range(chars, figure.start(), figure.end())
    for left, right in _simulation_parameter_table_ranges(source, include_float=True):
        _mask_range(chars, left - start, right - start)

    paragraph_source = "".join(chars)
    _mask_non_prose_environments(chars, paragraph_source)
    _mask_math(chars, "".join(chars))
    heading_source = "".join(chars)
    for heading in re.finditer(
        r"\\(?:subsection|subsubsection|paragraph|subparagraph)\*?\s*(?:\[[^\]]*\]\s*)?\{",
        heading_source,
    ):
        end = _balanced_end(heading_source, heading.end() - 1, "{", "}")
        if end is not None:
            _mask_range(chars, heading.start(), end)
    reference_pattern = re.compile(r"\\(?:ref|autoref|[cC]ref)\*?\s*\{([^{}]+)\}")
    # Preserve references while applying the existing non-prose command mask.
    # A reference nested in a caption, heading, etc. is still masked with it.
    command_source = list("".join(chars))
    for match in reference_pattern.finditer("".join(chars)):
        _mask_range(command_source, match.start(), match.end())
    _mask_command_arguments(chars, "".join(command_source))
    paragraph_source = "".join(chars)
    chunks = re.split(r"(?:\r?\n[ \t]*){2,}|\\par\b", paragraph_source)
    paragraphs = []
    for chunk in chunks:
        if _has_paragraph_prose(reference_pattern.sub(" ", chunk)):
            paragraphs.append({label.strip()
                for match in reference_pattern.finditer(chunk)
                for label in match.group(1).split(",")})
    labels = [set(re.findall(r"\\label\s*\{([^{}]+)\}", figure.group()))
              for figure in figures]
    return paragraphs, labels


def _simulation_results_counts(source: str) -> tuple[int, int] | None:
    """Keep the count helper for callers; counts no longer impose a quota."""
    structure = _simulation_results_structure(source)
    if structure is None:
        return None
    paragraphs, figures = structure
    return len(paragraphs), len(figures)


def _flatten_tex_inputs_for_gate(
    run_dir: Path,
    path: Path,
    stack: tuple[Path, ...] = (),
    dependencies: set[Path] | None = None,
) -> str:
    """Inline local TeX fragments so the section-shape gate sees compiled prose."""

    root = run_dir.resolve()
    resolved = path.resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"TeX input escapes the run: {path}") from exc
    if resolved in stack:
        raise ValueError(f"Cyclic TeX input: {resolved.relative_to(root)}")
    source = MappedTex.original(_read_gate_text(resolved, errors="replace"),
                                resolved.relative_to(root).as_posix())
    comment_mask = list(source)
    _mask_comments(comment_mask, source)
    visible = "".join(comment_mask)
    pattern = re.compile(r"\\(?:input|include)\s*\{\s*([^{}]+?)\s*\}")
    replacements: list[tuple[int, int, str]] = []
    for match in pattern.finditer(visible):
        raw_name = match.group(1).strip()
        target = resolved.parent / raw_name
        if target.suffix == "":
            target = target.with_suffix(".tex")
        target_resolved = target.resolve()
        try:
            target_resolved.relative_to(root)
        except ValueError as exc:
            raise ValueError(f"TeX input escapes the run: {raw_name}") from exc
        if not target_resolved.is_file():
            raise ValueError(f"TeX input is missing: {raw_name}")
        if dependencies is not None:
            dependencies.add(target_resolved)
        replacement = _flatten_tex_inputs_for_gate(
            run_dir,
            target_resolved,
            (*stack, resolved),
            dependencies=dependencies,
        )
        replacements.append((match.start(), match.end(), replacement))
    for start, stop, replacement in reversed(replacements):
        source = MappedTex.join_parts((source[:start], replacement, source[stop:]))
    return source


def _simulation_results_gate(run_dir: Path) -> GateResult:
    """Require a prose discussion for every result figure, with any prelude."""

    main_path = run_dir / "main.tex"
    if not main_path.is_file():
        return GateResult(
            "simulation_results", False, "main.tex is missing", (str(main_path),)
        )
    try:
        source = _flatten_tex_inputs_for_gate(run_dir, main_path)
    except (OSError, ValueError) as exc:
        return GateResult(
            "simulation_results",
            False,
            "Simulation Results source cannot be expanded",
            (str(exc),),
        )
    source = _typed_gate_source(run_dir, source)
    structure = _simulation_results_structure(source)
    if structure is None:
        return GateResult(
            "simulation_results",
            False,
            "Simulation Results section is missing",
            (
                "Simulation Results has 0 prose paragraphs and 0 result figures; "
                "expected a Simulation Results section discussing its result figures.",
            ),
        )

    paragraphs, figures = structure
    paragraph_count, figure_count = len(paragraphs), len(figures)
    missing = [", ".join(sorted(labels)) if labels else f"unlabelled result figure {index}"
               for index, labels in enumerate(figures, 1)
               if not any(labels & references for references in paragraphs)]
    if missing:
        return GateResult(
            "simulation_results",
            False,
            "Simulation Results has result figures without discussion paragraphs",
            tuple(f"{label}: needs a prose paragraph referring to this result figure."
                  for label in missing),
        )
    return GateResult(
        "simulation_results",
        True,
        f"{paragraph_count} paragraphs for {figure_count} result figures",
        (),
    )


def simulation_results_gate(run_dir: Path) -> GateResult:
    result = _simulation_results_gate(run_dir)
    if _paper_profile(run_dir)[0] != "analysis":
        return result
    validation = _analysis_validation_details(run_dir)
    details = tuple(item.replace("Simulation Results", "Numerical Results")
                    for item in result.details) + tuple(validation)
    return GateResult(result.name, result.ok and not validation,
                      ("analysis validation record failed" if validation else
                       result.summary.replace("Simulation Results", "Numerical Results")), details)


@dataclass(frozen=True)
class BibEntry:
    entry_type: str
    key: str
    body: str
    fields: dict[str, str]


def _split_top_level(source: str, delimiter: str = ",") -> list[str]:
    parts: list[str] = []
    start = 0
    brace_depth = 0
    paren_depth = 0
    quoted = False
    for index, char in enumerate(source):
        if char == '"' and not _is_escaped(source, index):
            quoted = not quoted
        elif not quoted and not _is_escaped(source, index):
            if char == "{":
                brace_depth += 1
            elif char == "}":
                brace_depth = max(0, brace_depth - 1)
            elif char == "(":
                paren_depth += 1
            elif char == ")":
                paren_depth = max(0, paren_depth - 1)
            elif char == delimiter and brace_depth == 0 and paren_depth == 0:
                parts.append(source[start:index])
                start = index + 1
    parts.append(source[start:])
    return parts


def _parse_bibtex(source: str) -> list[BibEntry]:
    entries: list[BibEntry] = []
    cursor = 0
    entry_start = re.compile(r"@\s*([A-Za-z]+)\s*([({])")
    while (match := entry_start.search(source, cursor)) is not None:
        entry_type = match.group(1).lower()
        opener = match.group(2)
        closer = "}" if opener == "{" else ")"
        end = _balanced_end(source, match.start(2), opener, closer)
        if end is None:
            break
        content = source[match.end() : end - 1]
        cursor = end
        if entry_type in {"comment", "preamble", "string"}:
            continue
        pieces = _split_top_level(content)
        key = pieces[0].strip() if pieces else ""
        fields: dict[str, str] = {}
        for piece in pieces[1:]:
            if "=" not in piece:
                continue
            name, value = piece.split("=", 1)
            field = name.strip().lower()
            if re.fullmatch(r"[A-Za-z][\w-]*", field):
                fields[field] = value.strip().rstrip(",")
        entries.append(BibEntry(entry_type, key, content, fields))
    return entries


def _bibitems(source: str) -> list[tuple[str, str]]:
    pattern = re.compile(r"\\bibitem(?:\s*\[[^\]]*\])?\s*\{([^{}]+)\}")
    matches = list(pattern.finditer(source))
    items: list[tuple[str, str]] = []
    for index, match in enumerate(matches):
        stop = matches[index + 1].start() if index + 1 < len(matches) else len(source)
        end_environment = source.find(r"\end{thebibliography}", match.end(), stop)
        if end_environment >= 0:
            stop = end_environment
        items.append((match.group(1).strip(), source[match.end() : stop]))
    return items


def _bibliography_files(run_dir: Path, main_source: str) -> tuple[list[Path], list[str]]:
    paths: list[Path] = []
    errors: list[str] = []
    for match in re.finditer(r"\\bibliography\s*\{([^{}]+)\}", main_source):
        for name in match.group(1).split(","):
            relative = name.strip()
            if not relative:
                continue
            path = run_dir / relative
            if path.suffix.lower() != ".bib":
                path = path.with_suffix(".bib")
            paths.append(path)
    for match in re.finditer(
        r"\\addbibresource(?:\s*\[[^\]]*\])?\s*\{([^{}]+)\}", main_source
    ):
        paths.append(run_dir / match.group(1).strip())
    unique: list[Path] = []
    for path in paths:
        if path not in unique:
            unique.append(path)
            if not path.is_file():
                try:
                    display_path = path.relative_to(run_dir)
                except ValueError:
                    display_path = path
                errors.append(f"Bibliography file is missing: {display_path}.")
    return unique, errors


VENUE_FIELDS = {
    "journal",
    "booktitle",
    "publisher",
    "school",
    "institution",
    "organization",
}

IEEE_MONTH_ABBREVIATIONS = {
    "jan",
    "jan.",
    "feb",
    "feb.",
    "mar",
    "mar.",
    "apr",
    "apr.",
    "may",
    "jun",
    "jun.",
    "jul",
    "jul.",
    "aug",
    "aug.",
    "sep",
    "sep.",
    "oct",
    "oct.",
    "nov",
    "nov.",
    "dec",
    "dec.",
}

MONTH_TOKEN_PATTERN = re.compile(
    r"(?<![A-Za-z])(?:"
    r"Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|"
    r"Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|"
    r"Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?"
    r")\.?(?![A-Za-z])",
    re.I,
)

FORBIDDEN_REFERENCE_PATTERNS = {
    "DOI": re.compile(
        r"\bdoi\b\s*(?::|=)?|\b10\.\d{4,9}/[-._;()/:A-Z0-9]+",
        re.I,
    ),
    "URL": re.compile(r"https?://|\bwww\.|\\url\s*\{", re.I),
    "arXiv identifier": re.compile(
        r"(?:\barxiv\b|arxiv\.org|archiveprefix\s*=|\bCoRR\b)", re.I
    ),
}


def _bib_field_text(value: str) -> str:
    """Normalize one simple BibTeX scalar without interpreting TeX."""

    normalized = value.strip()
    while len(normalized) >= 2 and (
        (normalized[0] == "{" and normalized[-1] == "}")
        or (normalized[0] == '"' and normalized[-1] == '"')
    ):
        normalized = normalized[1:-1].strip()
    return normalized


def _entry_is_early_access(entry: BibEntry) -> bool:
    return bool(re.search(r"\bearly[\s~-]+access\b", entry.body, re.I))


def _entry_is_explicit_preprint(entry: BibEntry) -> bool:
    # The contract prefers published versions but permits verified preprints.
    # An explicit misc publication status is not a fabricated journal venue;
    # identifier, year, and any actual journal/conference checks still apply.
    return (
        entry.entry_type.casefold() == "misc"
        and _bib_field_text(entry.fields.get("howpublished", "")).casefold()
        == "preprint"
    )


def _entry_forbidden_identifiers(entry: BibEntry) -> list[str]:
    violations: list[str] = []
    if entry.fields.get("doi", "").strip():
        violations.append("DOI")
    if entry.fields.get("url", "").strip():
        violations.append("URL")
    if entry.fields.get('eprint', '').strip():
        violations.append('arXiv identifier')
    if _entry_is_arxiv(entry.body, entry.fields):
        violations.append("arXiv identifier")
    for label, pattern in FORBIDDEN_REFERENCE_PATTERNS.items():
        if pattern.search(entry.body):
            violations.append(label)
    return list(dict.fromkeys(violations))


def _rendered_forbidden_identifiers(body: str) -> list[str]:
    return [
        label
        for label, pattern in FORBIDDEN_REFERENCE_PATTERNS.items()
        if pattern.search(body)
    ]


def _conference_rendering_has_month(body: str) -> bool:
    proceeding = re.search(r"\bProc\.", body, re.I)
    return bool(proceeding and MONTH_TOKEN_PATTERN.search(body, proceeding.end()))


def _has_ieee_abbreviated_month(value: str) -> bool:
    return _bib_field_text(value).lower() in IEEE_MONTH_ABBREVIATIONS


def _entry_is_arxiv(body: str, fields: dict[str, str] | None = None) -> bool:
    if re.search(r"(?:arxiv|arxiv\.org|archiveprefix\s*=|\bCoRR\b)", body, re.I):
        return True
    fields = fields or {}
    archive = " ".join(
        fields.get(name, "") for name in ("archiveprefix", "eprinttype", "journal")
    )
    return bool(re.search(r"(?:arxiv|corr)", archive, re.I))


def _inline_has_venue(body: str) -> bool:
    return bool(
        re.search(
            r"\b(?:IEEE|ACM|EURASIP|Elsevier|Springer|Wiley|"
            r"Proc\.?|Proceedings|Trans(?:actions)?\.?|Journal|"
            r"Letters|Lett\.?|Magazine|Conference|Conf\.?|Symposium|"
            r"Workshop|Press)\b|\\(?:emph|textit)\s*\{",
            body,
            re.I,
        )
    )


def _reference_record_text(value: str) -> str:
    value = _normalize_tex_text(value)
    return re.sub(r"[^\w]+", "", value.replace("{", "").replace("}", "")).casefold()


def _reference_verification(run_dir: Path) -> tuple[dict, list[str]]:
    """Offline receipts, not an inference that a failed search proves absence.

    research/reference_verification.json is keyed by BibTeX key. Exceptions
    require exact-title, dated, linked records. Published receipts may also
    pin the verified venue abbreviation. Source truth is checked by the writer.
    """
    path = run_dir / 'research/reference_verification.json'
    if not path.exists():
        return {}, []
    if path.is_symlink() or path.parent.is_symlink():
        return {}, ['Reference verification receipt must be a local regular file.']
    try:
        value = json.loads(_read_gate_text(path))
        if not isinstance(value, dict) or not all(isinstance(v, dict) for v in value.values()):
            raise ValueError('expected an object keyed by BibTeX key')
        return value, []
    except (OSError, ValueError) as exc:
        return {}, [f'Reference verification receipt is invalid: {exc}.']


def _reference_publication_details(entry: BibEntry, record: dict) -> list[str]:
    details = []
    scalar = lambda key: _bib_field_text(entry.fields.get(key, ''))
    prefix = f'Reference {entry.key!r}'
    early, preprint = _entry_is_early_access(entry), _entry_is_explicit_preprint(entry)
    sources = record.get('sources', [])
    verified = (
        isinstance(record.get('title'), str)
        and _reference_record_text(record['title']) == _reference_record_text(scalar('title'))
        and bool(re.fullmatch(r'\d{4}-\d{2}-\d{2}', str(record.get('checked_on', ''))))
        and isinstance(sources, list) and bool(sources)
        and all(isinstance(s, str) and re.match(r'https?://[^/\s]+', s) for s in sources)
    )
    status = record.get('publication_status')
    if preprint:
        if not (verified and status == 'preprint_only'
                and record.get('published_version_found') is False
                and isinstance(record.get('searches'), list) and record['searches']
                and all(isinstance(s, str) and s.strip() for s in record['searches'])):
            details.append(prefix + " is a preprint without a dated, exact-title research record (matching title, checked_on YYYY-MM-DD, non-empty HTTP(S) sources list, publication_status 'preprint_only', published_version_found false, non-empty searches list of non-empty strings describing published-version searches).")
    if early:
        publisher = record.get('publisher_acceptance_url')
        if not (verified and status == 'early_access' and publisher in sources
                and isinstance(publisher, str)
                and not re.search(r'arxiv|biorxiv|medrxiv', publisher, re.I)):
            details.append(prefix + " uses early access without a verified publisher acceptance record (matching title, checked_on YYYY-MM-DD, non-empty HTTP(S) sources list, publication_status 'early_access', publisher_acceptance_url included in sources and not an arXiv/bioRxiv/medRxiv link).")
        if not scalar('journal') or scalar('pages') or scalar('volume') or scalar('number'):
            details.append(prefix + ' must use the unpaginated early-access form, not assigned volume/issue/pages.')
    if (preprint or early) and status == 'published':
        details.append(prefix + ' has a published version in the research record; cite that version.')
    if not scalar('author') or not scalar('title'):
        details.append(prefix + ' needs author and title fields.')
    if scalar('journal'):
        number = scalar('number')
        issue = record.get('issue')
        if ((record.get('issue_numbering') is False and number)
                or ('issue' in record and number != str(issue or '').strip())):
            details.append(prefix + ' issue number not in the reference record.')
    if scalar('journal') and not early:
        # Continuous-volume journals have final volume/pages but no issue.
        # This is an evidence-backed exception, never inferred from the venue
        # name or confused with unpaginated early access. The writer verifies
        # source truth; this offline gate requires the publisher-page receipt.
        publisher = record.get('publisher_url')
        issue_less = (
            verified and status == 'published'
            and record.get('issue_numbering') is False
            and isinstance(publisher, str) and publisher in sources
            and bool(re.match(r'https?://[^/\s]+/', publisher))
            and not re.search(r'arxiv|biorxiv|medrxiv', publisher, re.I)
        )
        for field in ('volume', 'number', 'pages'):
            if field == 'number' and issue_less:
                continue
            if not scalar(field):
                details.append(f'Journal reference {entry.key!r} is missing {field}.')
    venue = scalar('journal') or scalar('booktitle')
    expected = record.get('venue_abbreviation')
    verified_abbreviation = (
        verified and isinstance(expected, str) and venue == expected
    )
    # Common unabbreviated IEEE/ComSoc venue words; already-short journal
    # names (Nature, IEEE Access) and accepted words (Wireless, Signal) remain.
    # An exact publisher-verified abbreviation can itself contain a keyword.
    if not verified_abbreviation and re.search(r'\b(?:Transactions|Journal|Proceedings|International|Conference|European|Communications|Processing|Selected|Letters|Systems|Aerospace|Electronic|Technology|Microwave|Techniques)\b', venue):
        details.append(prefix + ' must use an abbreviated venue name.')
    if scalar('booktitle') and not re.match(r'^Proc\.\s+\S', scalar('booktitle')):
        details.append(prefix + ' booktitle must start with "Proc. " so BibTeX renders "in Proc. <abbreviated venue>".')
    if record:
        if not verified:
            details.append(prefix + ' verification record must match its title and include a date and source links.')
        if expected and _reference_record_text(expected) != _reference_record_text(venue):
            details.append(prefix + ' venue differs from its verified abbreviation.')
    return details


def references_gate(run_dir: Path) -> GateResult:
    main_path = run_dir / "main.tex"
    if not main_path.is_file():
        return GateResult("references", False, "main.tex is missing", (str(main_path),))
    try:
        main_source = _flatten_tex_inputs_for_gate(run_dir, main_path)
    except (OSError, ValueError) as exc:
        return GateResult(
            "references",
            False,
            "Manuscript TeX inputs cannot be expanded",
            (str(exc),),
        )
    uncommented_chars = list(main_source)
    _mask_comments(uncommented_chars, main_source)
    uncommented_main = "".join(uncommented_chars)
    details: list[str] = []
    verification, verification_errors = _reference_verification(run_dir)
    details.extend(verification_errors)

    if re.search(r"\\begin\s*\{thebibliography\}", uncommented_main):
        details.append(
            "main.tex uses a hand-written thebibliography environment; use refs.bib."
        )
    if not re.search(
        r"\\bibliographystyle\s*\{\s*IEEEtran\s*\}", uncommented_main
    ):
        details.append(r"main.tex must use \bibliographystyle{IEEEtran}.")
    if not re.search(r"\\bibliography\s*\{[^{}]+\}", uncommented_main):
        details.append(r"main.tex must load a .bib file with \bibliography{...}.")
    for match in re.finditer(r'(?<!\\)\[\s*\d+(?:\s*[,\-–]\s*\d+)*\s*\]', _body_mask(uncommented_main)):
        details.append(f'{_location(main_source, match.start())}: typed reference number; use \\cite{{key}}.')

    inline_items = _bibitems(uncommented_main)
    bbl_path = run_dir / "main.bbl"
    bbl_items = (
        _bibitems(bbl_path.read_text(encoding="utf-8-sig", errors="replace"))
        if bbl_path.is_file()
        else []
    )
    bib_paths, bib_errors = _bibliography_files(run_dir, uncommented_main)
    details.extend(bib_errors)
    entries: dict[str, BibEntry] = {}
    for path in bib_paths:
        if not path.is_file():
            continue
        bib_source = _read_gate_text(path, errors="replace")
        for identifier in _rendered_forbidden_identifiers(bib_source):
            details.append(f'{path.name} contains a forbidden {identifier}.')
        for entry in _parse_bibtex(bib_source):
            if entry.key in entries:
                details.append(f'Duplicate BibTeX key {entry.key!r}.')
            entries[entry.key] = entry

    for entry in entries.values():
        details.extend(_reference_publication_details(entry, verification.get(entry.key, {})))
        for identifier in _entry_forbidden_identifiers(entry):
            details.append(f"Reference {entry.key!r} contains a forbidden {identifier}.")
        conference_month = entry.fields.get("month", "").strip() or any(
            MONTH_TOKEN_PATTERN.search(value)
            for name, value in entry.fields.items()
            if name not in {"author", "title", "booktitle", "pages", "volume", "number"}
        )
        if entry.fields.get("booktitle", "").strip() and conference_month:
            details.append(
                f"Conference reference {entry.key!r} contains a month; conferences "
                "carry the year only."
            )
        if entry.fields.get("journal", "").strip():
            month = entry.fields.get("month", "").strip()
            if re.sub(r'[{}"\s]', '', month) and not _has_ieee_abbreviated_month(month):
                details.append(
                    f"Journal reference {entry.key!r} has a month that is not an IEEE abbreviation."
                )

    if inline_items:
        listed_items = inline_items
    elif bbl_items:
        listed_items = bbl_items
    elif entries:
        cited: list[str] = []
        wildcard = False
        for match in re.finditer(
            r"\\(?:cite\w*|nocite)(?:\s*\[[^\]]*\])?\s*\{([^{}]+)\}",
            uncommented_main,
        ):
            keys = [key.strip() for key in match.group(1).split(",")]
            wildcard = wildcard or "*" in keys
            cited.extend(key for key in keys if key and key != "*")
        keys = list(entries) if wildcard else list(dict.fromkeys(cited))
        listed_items = [(key, "") for key in keys]
    else:
        listed_items = []

    # A stale bbl must not hide a newly added, unresolved cite key.
    for match in re.finditer(r'\\cite\w*(?:\s*\[[^\]]*\])?\s*\{([^{}]+)\}', uncommented_main):
        for key in match.group(1).split(','):
            if key.strip() not in entries:
                details.append(f'Citation {key.strip()!r} has no BibTeX entry.')

    reference_count = len(listed_items)
    if reference_count > 20:
        details.append(f"Bibliography contains {reference_count} references; maximum is 20.")

    for key, rendered_body in listed_items:
        entry = entries.get(key)
        for identifier in _rendered_forbidden_identifiers(rendered_body):
            details.append(f"Reference {key!r} contains a forbidden {identifier}.")
        structured_journal = bool(entry and entry.fields.get("journal", "").strip())
        if entry is None:
            details.append(f'Reference {key!r} has no BibTeX entry; a hand-written/stale bbl is not a source.')
        if entry and entry.fields.get('booktitle') and rendered_body:
            plain = re.sub(r'\\[A-Za-z]+', '', rendered_body).replace('{', '').replace('}', '').replace('~', ' ')
            if not re.search(r'\bin\s+Proc\.\s+', plain):
                details.append(f'Conference reference {key!r} must render as "in Proc. <abbreviated venue>".')
        if not structured_journal and _conference_rendering_has_month(rendered_body):
            details.append(
                f"Conference reference {key!r} contains a month; conferences "
                "carry the year only."
            )
        if entry is not None:
            body = entry.body
            year = entry.fields.get("year", "")
            if not re.search(r"(?:19|20)\d{2}", year):
                details.append(f"Reference {key!r} is missing a four-digit year.")
            if not _entry_is_explicit_preprint(entry) and not any(
                entry.fields.get(field, "").strip(" {}\t\r\n\"")
                for field in VENUE_FIELDS
            ):
                details.append(f"Reference {key!r} is missing a venue.")
        else:
            body = rendered_body
            if not re.search(r"(?:19|20)\d{2}", body):
                details.append(f"Reference {key!r} is missing a four-digit year.")
            if not _inline_has_venue(body):
                details.append(f"Reference {key!r} is missing a venue.")

    details = list(dict.fromkeys(details))
    if details:
        return GateResult(
            "references",
            False,
            f"{len(details)} bibliography violation(s)",
            tuple(details),
        )
    return GateResult(
        "references", True,
        f"{reference_count} references; BibTeX publication fields and research-record exceptions checked", ()
    )


def _ieee_pdf_fonts(path: Path) -> list[tuple[str, bool]]:
    """Inspect embedded fonts, including descendant fonts and nested Forms."""
    from pypdf import PdfReader
    fonts: list[tuple[str, bool]] = []
    seen: set[int] = set()

    def font_record(font):
        font = font.get_object()
        descendants = font.get("/DescendantFonts")
        if descendants:
            for child in descendants:
                font_record(child)
            return
        descriptor = font.get("/FontDescriptor", {}).get_object() if font.get("/FontDescriptor") else {}
        name = str(font.get("/BaseFont", descriptor.get("/FontName", "unknown"))).lstrip("/")
        embedded = any(key in descriptor for key in ("/FontFile", "/FontFile2", "/FontFile3"))
        embedded |= font.get("/Subtype") == "/Type3" and bool(font.get("/CharProcs"))
        fonts.append((name, bool(embedded)))

    def resources(value):
        value = value.get_object()
        if id(value) in seen:
            return
        seen.add(id(value))
        for font in value.get("/Font", {}).get_object().values() if value.get("/Font") else ():
            font_record(font)
        for child in value.get("/XObject", {}).get_object().values() if value.get("/XObject") else ():
            child = child.get_object()
            if child.get("/Resources"):
                resources(child["/Resources"])

    for page in PdfReader(path).pages:
        if page.get("/Resources"):
            resources(page["/Resources"])
    return sorted(set(fonts))


def _is_ieee_font(name: str) -> bool:
    name = re.sub(r"^[A-Z]{6}\+", "", name).lower()
    # Nimbus Roman is the embedded Times face supplied by TeX's mathptmx.
    return bool(re.fullmatch(
        r"(?:times(?:newroman)?(?:ps)?(?:mt)?(?:[-,].*)?|"
        r"nimbus(?:rom(?:no9l)?|roman)(?:[-,].*)?|"
        r"cm(?:r|mi|sy|ex|b|bx|bxti|sl|ss|ssi|ssbx|ti|tt|u)\d+(?:[-,].*)?)", name))


def _figure_title_calls(source: str) -> list[int]:
    """AST calls only: comments, strings and unrelated variable names are safe."""
    tree = ast.parse(source)
    pyplot = {"plt", "pyplot"}
    direct = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            pyplot.update(alias.asname or alias.name for alias in node.names if alias.name == "matplotlib.pyplot")
        elif isinstance(node, ast.ImportFrom) and node.module == "matplotlib.pyplot":
            direct.update(alias.asname or alias.name for alias in node.names if alias.name in ("title", "suptitle"))
        elif isinstance(node, ast.ImportFrom) and node.module == "matplotlib":
            pyplot.update(alias.asname or alias.name for alias in node.names if alias.name == "pyplot")
    lines = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        if (isinstance(fn, ast.Name) and fn.id in direct or
            isinstance(fn, ast.Attribute) and
            (fn.attr in ("set_title", "suptitle") or
             fn.attr == "title" and ast.unparse(fn.value) in pyplot)):
            lines.append(node.lineno)
    return sorted(set(lines))


def _render_source_matches(source: str, figure: str, manifest: str | None, *, analysis: bool = False) -> bool:
    """Static attribution, never execute rendering code.

    Require a savefig call (or plot_analysis_validation for analysis) and either a literal filename/stem, a dynamic
    path prefix plus a literal suffix name, or a write of the active manifest.
    Manifest ownership covers runtime-generated names; it does not attribute
    figures absent from that manifest. Comments and read-only manifest consumers
    are not ownership evidence. Ambiguous matches are all inspected.
    """
    tree = ast.parse(source)
    nodes = list(ast.walk(tree))
    calls = [n for n in nodes if isinstance(n, ast.Call)]
    render_calls = {"savefig", "plot_analysis_validation"} if analysis else {"savefig"}
    if not any((isinstance(n.func, ast.Attribute) and n.func.attr in render_calls)
               or (analysis and isinstance(n.func, ast.Name) and n.func.id == "plot_analysis_validation")
               for n in calls):
        return False
    strings = {n.value for n in nodes if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    path = Path(figure)
    if strings & {figure, path.name, path.stem}:
        return True
    # e.g. 'figures/phase_b_' + name + '.pdf', with save('budget').
    for prefix in strings:
        if prefix.startswith("figures/") and figure.startswith(prefix):
            suffix = figure[len(prefix):]
            if suffix in strings or str(Path(suffix).with_suffix("")) in strings:
                return True
    if manifest:
        for call in calls:
            if isinstance(call.func, ast.Attribute) and call.func.attr in ("write_text", "write_bytes", "open"):
                literals = {n.value for n in ast.walk(call.func.value)
                            if isinstance(n, ast.Constant) and isinstance(n.value, str)}
                if manifest in literals and (call.func.attr != "open" or any(
                        isinstance(n, ast.Constant) and isinstance(n.value, str) and
                        any(mode in n.value for mode in ("w", "a", "x")) for n in call.args)):
                    return True
    return False


def figure_style_gate(run_dir: Path) -> GateResult:
    """Check the active result-PDF inventory and render-source title calls."""
    details: list[str] = []
    paths: set[Path] = set()
    active_figures: set[str] = set()
    manifest_path = run_dir / "phase_b_figures.json"
    if not manifest_path.exists():
        manifest_path = run_dir / "phase_a_figures.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        if not isinstance(manifest, list) or not manifest:
            raise ValueError("expected a nonempty list")
        for name in manifest:
            if not isinstance(name, str):
                raise ValueError("figure paths must be strings")
            path = run_dir / name
            if (not name.startswith("figures/") or path.is_symlink() or
                not path.resolve().is_relative_to((run_dir / "figures").resolve()) or
                not path.resolve().is_relative_to(run_dir.resolve())):
                raise ValueError("figure path must stay within run/figures/: " + name)
            if path.suffix.lower() not in (".png", ".pdf"):
                raise ValueError("expected a PDF or PNG figure: " + name)
            # Also inspect PDFs paired with legacy PNG-only manifests.
            pdf = path.with_suffix(".pdf")
            if pdf.is_symlink() or not pdf.resolve().is_relative_to((run_dir / "figures").resolve()) or not pdf.resolve().is_relative_to(run_dir.resolve()):
                raise ValueError("PDF path escapes run/figures/: " + name)
            paths.add(pdf)
            active_figures.add(name)
    except (OSError, ValueError) as exc:
        details.append(manifest_path.name + ": " + str(exc))
    for path in sorted(paths):
        relative = path.relative_to(run_dir).as_posix()
        try:
            fonts = _ieee_pdf_fonts(path)
            if not fonts:
                details.append(relative + ": no embedded fonts found")
            for name, embedded in fonts:
                if not _is_ieee_font(name) or not embedded:
                    details.append(f"{relative}: font {name} must be embedded Times/Computer Modern")
        except Exception as exc:
            details.append(f"{relative}: cannot inspect PDF fonts: {exc}")
    tex = (run_dir / "main.tex").read_text(encoding="utf-8-sig") if (run_dir / "main.tex").exists() else ""
    tex = re.sub(r"(?<!\\)%[^\n]*", "", tex)
    included = set(re.findall(r"\\includegraphics\*?(?:\s*\[[^\]]*\])?\s*\{([^}]+)\}", tex))
    targets = active_figures | included
    attributed: set[str] = set()
    inspected: list[str] = []
    scripts = sorted((run_dir / "sim").rglob("*.py"))
    if not scripts:
        details.append("sim/: no render source available for title inspection")
    for script in scripts:
        relative = script.relative_to(run_dir).as_posix()
        if (script.is_symlink() or not script.resolve().is_relative_to(run_dir.resolve()) or
            not script.resolve().is_relative_to((run_dir / "sim").resolve())):
            details.append(relative + ": source path escapes run directory")
            continue
        try:
            source = script.read_text()
            matches = {figure for figure in targets if _render_source_matches(
                source, figure, manifest_path.name if figure in active_figures else None,
                analysis=_paper_profile(run_dir)[0] == "analysis")}
            if not matches:
                continue
            attributed.update(matches)
            inspected.append(relative)
            for line in _figure_title_calls(source):
                details.append(f"{relative}:{line}: axes titles are forbidden; put the message in the caption")
        except (OSError, SyntaxError, UnicodeError) as exc:
            details.append(relative + ": cannot inspect render source: " + str(exc))
    for figure in sorted(targets - attributed):
        details.append(f"cannot attribute {figure} to a render source")
    return GateResult("figure_style", not details,
                      f"{len(paths)} result PDFs checked for IEEE fonts; title sources inspected: " + (", ".join(inspected) or "none"),
                      tuple(details))


def evidence_gate(run_dir: Path) -> GateResult:
    try:
        from tools.evidence import gate_status
    except ImportError:  # Same package/script fallback as _v2_interval_macro_names.
        from evidence import gate_status
    status = gate_status(run_dir)
    details = list(status["failures"])
    if status["added_sim_files"]:
        details.append("Post-verification sim/ additions: " + ", ".join(status["added_sim_files"]))
    return GateResult("evidence", status["passed"], "orchestrator-verified research evidence" if status["passed"]
                      else "evidence verification absent or stale", tuple(details))


def run_gates(run_dir: Path, *, read_only: bool = False) -> list[GateResult]:
    if not run_dir.is_dir():
        detail = (f"Run directory does not exist: {run_dir}",)
        return [
            GateResult(name, False, "run directory is invalid", detail)
            for name in GATE_NAMES
        ]
    gates = (
        build_gate,
        number_tracing_gate,
        style_lint_gate,
        simulation_results_gate,
        figure_style_gate,
        references_gate,
        evidence_gate,
    )
    results: list[GateResult] = []
    for gate in gates:
        try:
            results.append(gate(run_dir, read_only=True) if gate is build_gate and read_only else gate(run_dir))
        except Exception as exc:  # A broken artifact must fail, not abort, the sweep.
            results.append(
                GateResult(
                    gate.__name__.removesuffix("_gate"),
                    False,
                    "gate raised an unexpected error",
                    (f"{type(exc).__name__}: {exc}",),
                )
            )
    return results


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path, help="paper run directory")
    parser.add_argument("--read-only", action="store_true",
                        help="compile in a temporary copy without publishing build products")
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="emit one machine-readable JSON object",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    run_dir = args.run_dir.expanduser().resolve()
    results = run_gates(run_dir, read_only=args.read_only)
    ok = all(result.ok for result in results)
    if args.as_json:
        print(
            json.dumps(
                {
                    "ok": ok,
                    "run_dir": str(run_dir),
                    "gates": [result.as_dict() for result in results],
                },
                ensure_ascii=False,
                sort_keys=True,
            )
        )
    else:
        for result in results:
            status = "PASS" if result.ok else "FAIL"
            print(f"{status} {result.name}: {result.summary}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
