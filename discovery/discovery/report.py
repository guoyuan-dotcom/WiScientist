"""Portfolio report: one table per topic, skeletons ordered by score."""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from .library import Library


def latest_scores(lib: Library) -> dict:
    out = {}
    for s in lib.load("scores"):
        if s.get("score") is None:
            continue
        out[s["skeleton"]] = s          # last one wins (append order)
    return out


def _crit(sc: dict) -> str:
    c = sc.get("criteria") or {}
    if not c:
        return "—"
    keys = ("real_problem", "model_level_difference", "insight_outcome", "model_realism") if "insight_outcome" in c else (
        "real_problem", "model_level_difference", "structural_outcome")
    return "/".join(str(c.get(k, "?")) for k in keys)


def _profile(s: dict) -> str:
    return s.get("paper_type", "design") + ("/" + s["analysis_kind"] if s.get("analysis_kind") else "")


def portfolio(lib: Library, topics: dict[str, str], out_path: Path) -> Path:
    scores = latest_scores(lib)
    latest = {}
    for s in lib.load("skeletons"):
        latest[s["id"]] = s            # append order: last wins
    skeletons = [s for s in latest.values() if s.get("ok")]
    by_topic = defaultdict(list)
    for s in skeletons:
        by_topic[s["topic"]].append(s)
    lines = ["# Discovery portfolio", ""]
    summ = lib.summary()
    lines.append(f"Library: {summ['sources']} context sources, {summ['papers']} papers, "
                 f"{summ['notes']} notes ({summ['notes_peer_reviewed_full']} peer-reviewed full-text), "
                 f"{summ['scenes']} scenes, {summ['cards']} cards, {len(skeletons)} skeletons, "
                 f"{len(scores)} scored.")
    lines.append("")
    lines.append("Score: one overall number per skeleton (0–10, one decimal; the P2 exemplar anchors at 8.0). "
                 "R/M/S: the scorer's three criterion marks — real problem / model-level difference from the "
                 "nearest works / structural outcome; analysis uses R/M/I/MR: real problem / model-level difference / "
                 "insight outcome / model realism. Type shows paper_type and analysis_kind. Evidence: `sionna` means site-specific ray-traced channels "
                 "are the intended evidence; `model` means a stochastic channel model suffices.")
    lines.append("")
    total_cost = 0.0
    for tid, kw in topics.items():
        rows = by_topic.get(tid, [])
        rows.sort(key=lambda s: -(scores.get(s["id"], {}).get("score") or 0))
        lines.append(f"## {tid} — {kw}")
        lines.append("")
        lines.append("| Rank | Score | Criteria | Skeleton | paper_type | analysis_kind | Evidence | Words | Reasons |")
        lines.append("|---:|---:|:---:|---|---|---|---|---:|---|")
        for i, s in enumerate(rows, 1):
            sc = scores.get(s["id"], {})
            ev = (s.get("evidence_level") or {}).get("mode", "?")
            reasons = " ".join(f"({k+1}) {r}" for k, r in enumerate(sc.get("reasons", [])))
            sid = s["id"].split(":", 1)[1]
            lines.append(f"| {i} | {sc.get('score', '—')} | {_crit(sc)} | **{sid}** {s.get('title', s['id'])} | "
                         f"{s.get('paper_type', 'design')} | {s.get('analysis_kind') or '—'} | {ev} | "
                         f"{s.get('word_count', '')} | {reasons} |")
            total_cost += (s.get("cost_usd") or 0) + (sc.get("cost_usd") or 0)
        n_sionna = sum(1 for s in rows if (s.get("evidence_level") or {}).get("mode") == "sionna")
        lines.append("")
        lines.append("Problem sentences (in rank order):")
        lines.append("")
        for s in rows:
            sid = s["id"].split(":", 1)[1]
            meta_path = lib.skeleton_dir(s["id"].replace(":", "_")) / "skeleton.json"
            sentence = ""
            if meta_path.exists():
                try:
                    sentence = json.loads(meta_path.read_text(encoding="utf-8")).get("problem_sentence", "")
                except json.JSONDecodeError:
                    sentence = ""
            sc = scores.get(s["id"], {})
            lines.append(f"- **{sid}** ({sc.get('score', '—')}): {sentence}")
        lines.append("")
        lines.append(f"Sionna-RT skeletons in this topic: {n_sionna} of {len(rows)}. "
                     f"PDFs: `library_v3/skeletons/sk_{tid}-NN/skeleton.pdf`.")
        lines.append("")
    lines.append(f"Recorded CLI cost for writing and scoring the skeletons above: ${total_cost:.2f}.")
    lines.append("")
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path


# ---------------------------------------------------------------- per-topic bundles
_COVER_HEAD = r"""\documentclass[10pt]{article}
\usepackage[margin=2cm]{geometry}\usepackage{booktabs,array}\usepackage[utf8]{inputenc}
\DeclareUnicodeCharacter{2013}{--}\DeclareUnicodeCharacter{2014}{---}\DeclareUnicodeCharacter{2212}{$-$}
\setlength{\parindent}{0pt}
\begin{document}
"""


def _tex_escape(t: str) -> str:
    for a, b in (("\\", "\\textbackslash{}"), ("&", "\\&"), ("%", "\\%"), ("_", "\\_"), ("$", "\\$"), ("#", "\\#"), ("{", "\\{"), ("}", "\\}")):
        t = t.replace(a, b)
    return t


def bundle(lib: Library, topic: str, label: str, out_dir: Path) -> Path | None:
    """One PDF per topic: a ranking-table cover page followed by the ten skeleton PDFs in rank order."""
    import shutil
    import subprocess
    import sys
    if not shutil.which("pdfunite") or (sys.platform != "linux" and not shutil.which("pdflatex")):
        return None
    scores = latest_scores(lib)
    latest = {}
    for s in lib.load("skeletons"):
        latest[s["id"]] = s
    rows = sorted([s for s in latest.values() if s.get("ok") and s.get("topic") == topic],
                  key=lambda s: -(scores.get(s["id"], {}).get("score") or 0))
    if not rows:
        return None
    out_dir.mkdir(parents=True, exist_ok=True)
    tex = [_COVER_HEAD, r"\section*{%s: %s --- %d skeletons in rank order}" % (topic, _tex_escape(label), len(rows)),
           r"\small\setlength{\tabcolsep}{3pt}\begin{tabular}{rlrcll p{5.8cm}}\toprule Rank & ID & Score & Criteria & Type/kind & Evidence & Title\\\midrule"]
    pdfs = []
    for i, s in enumerate(rows, 1):
        sc = scores.get(s["id"], {})
        pdf = lib.skeleton_dir(s["id"].replace(":", "_")) / "skeleton.pdf"
        if not pdf.exists():
            continue
        tex.append(f"{i} & {s['id'].split(':')[1]} & {sc.get('score', '---')} & {_crit(sc)} & "
                   f"{_profile(s)} & "
                   f"{(s.get('evidence_level') or {}).get('mode', '?')} & {_tex_escape(s.get('title', ''))}\\\\[2pt]")
        pdfs.append(str(pdf))
    tex.append(r"\bottomrule\end{tabular}\par\vspace{1.5em}")
    tex.append(r"Score: overall 0--10 with one decimal (the P2 exemplar anchors at 8.0). R/M/S: real problem / "
               r"model-level difference from the nearest works / structural outcome. Analysis R/M/I/MR: real problem / "
               r"model-level difference / insight outcome / model realism. Type/kind: paper\_type / analysis\_kind. Evidence \emph{sionna}: "
               r"site-specific ray-traced channels are the intended evidence; \emph{model}: a stochastic channel "
               r"model suffices. Full reasons in \texttt{library\_v3/portfolio.md}. Each skeleton follows on its own "
               r"pages, in this order.")
    tex.append(r"\end{document}")
    cover = out_dir / f"{topic}_cover.tex"
    cover.write_text("\n".join(tex), encoding="utf-8")
    cover_pdf = out_dir / f"{topic}_cover.pdf"
    if sys.platform == "linux":
        from runtime.linux import compile_discovery_tex
        if not compile_discovery_tex(cover, timeout_s=120):
            return None
    else:
        r = subprocess.run(["pdflatex", "-interaction=nonstopmode", "-halt-on-error", cover.name],
                           cwd=str(out_dir), capture_output=True, timeout=120)
        if r.returncode or not cover_pdf.exists():
            return None
    merged = out_dir / f"{topic}_skeletons_ranked.pdf"
    subprocess.run(["pdfunite", str(cover_pdf), *pdfs, str(merged)], check=True, timeout=120)
    for ext in (".tex", ".aux", ".log", ".pdf"):
        p = out_dir / f"{topic}_cover{ext}"
        if p.exists():
            p.unlink()
    return merged
