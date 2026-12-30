"""Typeset skeleton.md as a PDF.

Default style "article": the look of the P2 exemplar skeleton (article class,
two columns, Computer Modern, numbered sections, [n] bibliography). Style
"ieee" gives an IEEEtran conference layout instead. Uses pandoc for the body
(markdown -> LaTeX fragments). If pandoc or pdflatex is missing, returns None
and leaves skeleton.md as the deliverable.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

from . import mathfit

HEAD_IEEE = r"""\documentclass[conference]{IEEEtran}
\usepackage{amsmath,amssymb,bm,booktabs,array,longtable,calc,graphicx}
\usepackage[T1]{fontenc}
\usepackage{cite}
\usepackage[utf8]{inputenc}
\let\jmath\relax\newcommand{\jmath}{\mathit{j}}
\let\amalg\relax\newcommand{\amalg}{\mathrm{II}}
\let\coprod\relax\newcommand{\coprod}{\mathrm{II}}
"""

# the look of the P2 exemplar skeleton: article class, two columns, Computer Modern, numbered sections
HEAD_ARTICLE = r"""\documentclass[10pt,twocolumn]{article}
\usepackage[letterpaper,margin=1in]{geometry}
\usepackage{amsmath,amssymb,bm,booktabs,array,longtable,calc,graphicx}
\usepackage[utf8]{inputenc}
\setlength{\columnsep}{0.3in}
\setlength{\parskip}{0pt}
"""

UNICODE_TABLE = r"""
\DeclareUnicodeCharacter{2212}{\ensuremath{-}}
\DeclareUnicodeCharacter{2265}{\ensuremath{\geq}}
\DeclareUnicodeCharacter{2264}{\ensuremath{\leq}}
\DeclareUnicodeCharacter{00D7}{\ensuremath{\times}}
\DeclareUnicodeCharacter{2192}{\ensuremath{\rightarrow}}
\DeclareUnicodeCharacter{2190}{\ensuremath{\leftarrow}}
\DeclareUnicodeCharacter{2194}{\ensuremath{\leftrightarrow}}
\DeclareUnicodeCharacter{00B1}{\ensuremath{\pm}}
\DeclareUnicodeCharacter{2248}{\ensuremath{\approx}}
\DeclareUnicodeCharacter{221E}{\ensuremath{\infty}}
\DeclareUnicodeCharacter{00B7}{\ensuremath{\cdot}}
\DeclareUnicodeCharacter{22C5}{\ensuremath{\cdot}}
\DeclareUnicodeCharacter{00B0}{\ensuremath{^\circ}}
\DeclareUnicodeCharacter{00B5}{\ensuremath{\mu}}
\DeclareUnicodeCharacter{2208}{\ensuremath{\in}}
\DeclareUnicodeCharacter{2209}{\ensuremath{\notin}}
\DeclareUnicodeCharacter{2286}{\ensuremath{\subseteq}}
\DeclareUnicodeCharacter{2282}{\ensuremath{\subset}}
\DeclareUnicodeCharacter{221A}{\ensuremath{\surd}}
\DeclareUnicodeCharacter{2211}{\ensuremath{\sum}}
\DeclareUnicodeCharacter{220F}{\ensuremath{\prod}}
\DeclareUnicodeCharacter{222B}{\ensuremath{\int}}
\DeclareUnicodeCharacter{2202}{\ensuremath{\partial}}
\DeclareUnicodeCharacter{2207}{\ensuremath{\nabla}}
\DeclareUnicodeCharacter{223C}{\ensuremath{\sim}}
\DeclareUnicodeCharacter{2243}{\ensuremath{\simeq}}
\DeclareUnicodeCharacter{2245}{\ensuremath{\cong}}
\DeclareUnicodeCharacter{2260}{\ensuremath{\neq}}
\DeclareUnicodeCharacter{2261}{\ensuremath{\equiv}}
\DeclareUnicodeCharacter{221D}{\ensuremath{\propto}}
\DeclareUnicodeCharacter{2032}{\ensuremath{^{\prime}}}
\DeclareUnicodeCharacter{2033}{\ensuremath{^{\prime\prime}}}
\DeclareUnicodeCharacter{2026}{\ensuremath{\ldots}}
\DeclareUnicodeCharacter{22EF}{\ensuremath{\cdots}}
\DeclareUnicodeCharacter{2200}{\ensuremath{\forall}}
\DeclareUnicodeCharacter{2203}{\ensuremath{\exists}}
\DeclareUnicodeCharacter{2205}{\ensuremath{\emptyset}}
\DeclareUnicodeCharacter{2229}{\ensuremath{\cap}}
\DeclareUnicodeCharacter{222A}{\ensuremath{\cup}}
\DeclareUnicodeCharacter{2227}{\ensuremath{\wedge}}
\DeclareUnicodeCharacter{2228}{\ensuremath{\vee}}
\DeclareUnicodeCharacter{2225}{\ensuremath{\parallel}}
\DeclareUnicodeCharacter{22A5}{\ensuremath{\perp}}
\DeclareUnicodeCharacter{2220}{\ensuremath{\angle}}
\DeclareUnicodeCharacter{2295}{\ensuremath{\oplus}}
\DeclareUnicodeCharacter{2297}{\ensuremath{\otimes}}
\DeclareUnicodeCharacter{27E8}{\ensuremath{\langle}}
\DeclareUnicodeCharacter{27E9}{\ensuremath{\rangle}}
\DeclareUnicodeCharacter{2016}{\ensuremath{\|}}
\DeclareUnicodeCharacter{03B1}{\ensuremath{\alpha}}
\DeclareUnicodeCharacter{03B2}{\ensuremath{\beta}}
\DeclareUnicodeCharacter{03B3}{\ensuremath{\gamma}}
\DeclareUnicodeCharacter{03B4}{\ensuremath{\delta}}
\DeclareUnicodeCharacter{03B5}{\ensuremath{\varepsilon}}
\DeclareUnicodeCharacter{03B6}{\ensuremath{\zeta}}
\DeclareUnicodeCharacter{03B7}{\ensuremath{\eta}}
\DeclareUnicodeCharacter{03B8}{\ensuremath{\theta}}
\DeclareUnicodeCharacter{03B9}{\ensuremath{\iota}}
\DeclareUnicodeCharacter{03BA}{\ensuremath{\kappa}}
\DeclareUnicodeCharacter{03BB}{\ensuremath{\lambda}}
\DeclareUnicodeCharacter{03BC}{\ensuremath{\mu}}
\DeclareUnicodeCharacter{03BD}{\ensuremath{\nu}}
\DeclareUnicodeCharacter{03BE}{\ensuremath{\xi}}
\DeclareUnicodeCharacter{03C0}{\ensuremath{\pi}}
\DeclareUnicodeCharacter{03C1}{\ensuremath{\rho}}
\DeclareUnicodeCharacter{03C3}{\ensuremath{\sigma}}
\DeclareUnicodeCharacter{03C4}{\ensuremath{\tau}}
\DeclareUnicodeCharacter{03C5}{\ensuremath{\upsilon}}
\DeclareUnicodeCharacter{03C6}{\ensuremath{\varphi}}
\DeclareUnicodeCharacter{03C7}{\ensuremath{\chi}}
\DeclareUnicodeCharacter{03C8}{\ensuremath{\psi}}
\DeclareUnicodeCharacter{03C9}{\ensuremath{\omega}}
\DeclareUnicodeCharacter{0393}{\ensuremath{\Gamma}}
\DeclareUnicodeCharacter{0394}{\ensuremath{\Delta}}
\DeclareUnicodeCharacter{0398}{\ensuremath{\Theta}}
\DeclareUnicodeCharacter{039B}{\ensuremath{\Lambda}}
\DeclareUnicodeCharacter{039E}{\ensuremath{\Xi}}
\DeclareUnicodeCharacter{03A0}{\ensuremath{\Pi}}
\DeclareUnicodeCharacter{03A3}{\ensuremath{\Sigma}}
\DeclareUnicodeCharacter{03A6}{\ensuremath{\Phi}}
\DeclareUnicodeCharacter{03A8}{\ensuremath{\Psi}}
\DeclareUnicodeCharacter{03A9}{\ensuremath{\Omega}}
\DeclareUnicodeCharacter{2113}{\ensuremath{\ell}}
\DeclareUnicodeCharacter{210F}{\ensuremath{\hbar}}
\DeclareUnicodeCharacter{211C}{\ensuremath{\Re}}
\DeclareUnicodeCharacter{2111}{\ensuremath{\Im}}
\DeclareUnicodeCharacter{2124}{\ensuremath{\mathbb{Z}}}
\DeclareUnicodeCharacter{211D}{\ensuremath{\mathbb{R}}}
\DeclareUnicodeCharacter{2102}{\ensuremath{\mathbb{C}}}
\DeclareUnicodeCharacter{2115}{\ensuremath{\mathbb{N}}}
\DeclareUnicodeCharacter{2070}{\ensuremath{^{0}}}
\DeclareUnicodeCharacter{00B9}{\ensuremath{^{1}}}
\DeclareUnicodeCharacter{00B2}{\ensuremath{^{2}}}
\DeclareUnicodeCharacter{00B3}{\ensuremath{^{3}}}
\DeclareUnicodeCharacter{2074}{\ensuremath{^{4}}}
\DeclareUnicodeCharacter{2080}{\ensuremath{_{0}}}
\DeclareUnicodeCharacter{2081}{\ensuremath{_{1}}}
\DeclareUnicodeCharacter{2082}{\ensuremath{_{2}}}
\DeclareUnicodeCharacter{2083}{\ensuremath{_{3}}}
\DeclareUnicodeCharacter{2099}{\ensuremath{_{n}}}
\DeclareUnicodeCharacter{1D62}{\ensuremath{_{i}}}
\DeclareUnicodeCharacter{2009}{\ensuremath{\,}}
\DeclareUnicodeCharacter{200A}{\ensuremath{\,}}
\DeclareUnicodeCharacter{202F}{\ensuremath{~}}
\DeclareUnicodeCharacter{2A7E}{\ensuremath{\geqslant}}
\DeclareUnicodeCharacter{2A7D}{\ensuremath{\leqslant}}
\DeclareUnicodeCharacter{00A0}{\ensuremath{~}}
\DeclareUnicodeCharacter{2217}{\ensuremath{*}}
\DeclareUnicodeCharacter{2605}{\ensuremath{\star}}
\DeclareUnicodeCharacter{22C6}{\ensuremath{\star}}
\providecommand{\tightlist}{\setlength{\itemsep}{0pt}\setlength{\parskip}{0pt}}
\providecommand{\pandocbounded}[1]{#1}
\begin{document}
"""

PREAMBLES = {"article": HEAD_ARTICLE + UNICODE_TABLE, "ieee": HEAD_IEEE + UNICODE_TABLE}
PREAMBLE = PREAMBLES["article"]



# ---------------------------------------------------------------- references
_PTR = r"(?:note:|src:|arxiv:|doi:|title:)[^\s\[\]\(\),;]+"


def _initials(name: str) -> str:
    name = name.strip()
    if not name or "," in name or len(name.split()) == 1:
        return name
    parts = name.split()
    last = parts[-1]
    def _ini(p: str) -> str:
        if p.endswith(".") and len(p) <= 3:
            return p
        return "-".join(q[0] + "." for q in p.split("-") if q)   # "Kai-Kit" -> "K.-K."
    first = " ".join(_ini(p) for p in parts[:-1] if p)
    return f"{first} {last}"


def _authors(names) -> str:
    if isinstance(names, str):
        names = [n.strip() for n in re.split(r",|\band\b", names) if n.strip()]
    names = [_initials(n) for n in names if n]
    if not names:
        return ""
    if len(names) > 6:
        return names[0] + " et al."
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]} and {names[1]}"
    return ", ".join(names[:-1]) + ", and " + names[-1]


_VENUE_ABBR = [
    ("IEEE Transactions on Wireless Communications", "IEEE Trans. Wireless Commun."),
    ("IEEE Transactions on Communications", "IEEE Trans. Commun."),
    ("IEEE Transactions on Signal Processing", "IEEE Trans. Signal Process."),
    ("IEEE Transactions on Vehicular Technology", "IEEE Trans. Veh. Technol."),
    ("IEEE Journal on Selected Areas in Communications", "IEEE J. Sel. Areas Commun."),
    ("IEEE Journal of Selected Topics in Signal Processing", "IEEE J. Sel. Topics Signal Process."),
    ("IEEE Wireless Communications Letters", "IEEE Wireless Commun. Lett."),
    ("IEEE Communications Letters", "IEEE Commun. Lett."),
    ("IEEE Communications Magazine", "IEEE Commun. Mag."),
    ("IEEE Wireless Communications", "IEEE Wireless Commun."),
    ("IEEE Vehicular Technology Magazine", "IEEE Veh. Technol. Mag."),
    ("IEEE Network", "IEEE Netw."),
    ("IEEE Internet of Things Journal", "IEEE Internet Things J."),
    ("IEEE Open Journal of the Communications Society", "IEEE Open J. Commun. Soc."),
    ("IEEE Communications Surveys & Tutorials", "IEEE Commun. Surveys Tuts."),
    ("IEEE Communications Surveys and Tutorials", "IEEE Commun. Surveys Tuts."),
    ("Proceedings of the IEEE", "Proc. IEEE"),
]


def _clean_venue(venue: str) -> str:
    v = re.sub(r"\([^)]*\)", "", venue or "")           # drop parentheticals
    v = re.split(r";", v)[0]                            # drop "; preprint arXiv:..."
    v = re.sub(r"\s+", " ", v).strip(" ,")
    for long, short in _VENUE_ABBR:
        if v.lower() == long.lower():
            return short
    return v


def _writer_title(text: str) -> str:
    """The title as the writer quoted it (already sentence case), if present."""
    m = re.search(r"[\"“]([^\"”]+?),?[\"”]", text or "")
    return m.group(1).strip().rstrip(",") if m else ""


def _ieee_entry(rec: dict, kind: str, writer_text: str = "") -> Optional[str]:
    """Format a library record as an IEEE reference; None when the record is too thin."""
    title = _writer_title(writer_text) or (rec.get("title") or "").strip()
    title = title.rstrip(".").rstrip(",")
    if not title:
        return None
    year = rec.get("year") or ""
    if kind == "paper":
        au = _authors(rec.get("authors") or [])
        venue = _clean_venue(rec.get("venue") or "")
        vc = rec.get("venue_class") or ""
        arx = rec.get("arxiv") or (rec.get("id", "").split("arxiv:")[-1] if "arxiv:" in rec.get("id", "") else "")
        head = (au + ", " if au else "") + f"\"{title},\" "
        if venue.lower().startswith("arxiv"):
            vc = "preprint"
        if vc in ("transactions", "journal", "letters") and rec.get("volume"):
            tail = f"*{venue}*, vol. {rec['volume']}"
            if rec.get("number"):
                tail += f", no. {rec['number']}"
            if rec.get("pages"):
                pg = str(rec["pages"]).replace("--", "–")
                tail += f", pp. {pg}" if ("–" in pg or "-" in pg) else f", Art. no. {pg}"
            tail += f", {rec['month']} {year}." if rec.get("month") else f", {year}."
            return head + tail
        if vc == "conference":
            v = re.sub(r"\b" + re.escape(str(year)) + r"\b\s*", "", venue).strip(" ,") if year else venue
            v = v if v.lower().startswith("proc") else "Proc. " + v
            return head + f"in *{v}*, {year}."
        if vc in ("transactions", "journal", "letters") and venue:
            return head + f"*{venue}*, {year}."   # early access: no volume yet
        if arx:
            return head + f"{year}, arXiv:{arx}."
        return head + f"{venue}, {year}." if venue else None
    # context source
    body_txt = re.sub(r"\s+,", ",", re.sub(r"\([^)]*\)", "", rec.get("authors_or_body") or "")).strip()
    vc = rec.get("venue_class") or ""
    if vc in ("standard", "regulator", "whitepaper") or len(body_txt.split(",")) == 1 and len(body_txt.split()) > 3:
        au = body_txt                                        # an organisation, not a name list
    else:
        au = _authors(body_txt)
    venue = _clean_venue(rec.get("venue") or "")
    head = (au + ", " if au else "") + f"\"{title},\" "
    m_arx = re.search(r"arXiv\D{0,12}(\d{4}\.\d{4,5})", (rec.get("venue") or "") + " " + (rec.get("url") or ""))
    if venue.lower().startswith("arxiv") and m_arx:
        return head + f"{year}, arXiv:{m_arx.group(1)}."
    if venue:
        return head + f"*{venue}*, {year}."
    return head + f"{year}."


def _load_library_index(library_root: Optional[Path]) -> dict:
    """pointer -> (kind, record) for every paper alias and source id."""
    idx: dict = {}
    if not library_root or not library_root.exists():
        return idx
    import json
    for coll, kind in (("papers", "paper"), ("sources", "source")):
        f = library_root / f"{coll}.jsonl"
        if not f.exists():
            continue
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            keys = {r.get("id")} | set(r.get("aliases") or [])
            if r.get("doi"):
                keys.add("doi:" + r["doi"])
            if r.get("arxiv"):
                keys.add("arxiv:" + r["arxiv"])
            for k in keys:
                if k:
                    idx.setdefault(k, (kind, r))
    return idx


def _norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (t or "").lower())


def _record_keys(kind: str, r: dict) -> set:
    keys = {r.get("id")} | set(r.get("aliases") or [])
    if r.get("doi"):
        keys.add("doi:" + r["doi"])
    if r.get("arxiv"):
        keys.add("arxiv:" + r["arxiv"])
    keys = {k for k in keys if k}
    if kind == "paper":
        keys |= {"note:" + k for k in list(keys)}
    return keys


def _match_entry(text: str, ptr: Optional[str], idx: dict, by_title: dict):
    """Find the library record behind a writer's reference entry."""
    if ptr:
        bare = re.sub(r"^note:", "", ptr)
        hit = idx.get(bare) or idx.get(ptr)
        if hit:
            return hit
    m = re.search(r"arXiv[: ]?(\d{4}\.\d{4,5})", text or "")
    if m and idx.get("arxiv:" + m.group(1)):
        return idx["arxiv:" + m.group(1)]
    m = re.search(r"(10\.\d{4,}/[^\s,;)]+)", text or "")
    if m and idx.get("doi:" + m.group(1).rstrip(".")):
        return idx["doi:" + m.group(1).rstrip(".")]
    wt = _norm_title(_writer_title(text))
    if wt and wt in by_title:
        return by_title[wt]
    if len(wt) >= 25:
        for k, v in by_title.items():
            if k.startswith(wt) or wt.startswith(k):
                return v
    return None


def resolve_references(md: str, library_root: Optional[Path] = None) -> str:
    """Turn [note:...]/[src:...] pointers into [n] and rebuild the reference list.

    skeleton.md keeps the pointers (traceability); only the typeset copy is renumbered.
    Reference entries are re-formatted IEEE-style from library metadata when available,
    otherwise the writer's entry is kept with its pointer trailer removed.
    """
    m = re.search(r"^## References\s*\n(.*)$", md, flags=re.S | re.M)
    if not m:
        return md
    body, refs = md[: m.start()], m.group(1)
    idx = _load_library_index(library_root)
    by_title = {}
    for kind_rec in idx.values():
        by_title.setdefault(_norm_title(kind_rec[1].get("title")), kind_rec)

    entries = []          # dicts: n, text, ptr, rec
    ptr2n: dict = {}
    for em in re.finditer(r"^\[(\d+)\]\s*(.*?)(?=^\[\d+\]|\Z)", refs, flags=re.S | re.M):
        n, text = int(em.group(1)), em.group(2).strip()
        pm = re.search(r"\((" + _PTR + r")\)\s*$", text)
        ptr = pm.group(1) if pm else None
        if pm:
            text = text[: pm.start()].strip()
        rec = _match_entry(text, ptr, idx, by_title)
        entries.append({"n": n, "text": text, "ptr": ptr, "rec": rec})
        keys = set()
        if ptr:
            bare = re.sub(r"^note:", "", ptr)
            keys |= {ptr, bare, "note:" + bare}
        if rec:
            keys |= _record_keys(rec[0], rec[1])
        for k in keys:
            ptr2n.setdefault(k, n)

    # pointers cited in the body but absent from the list are appended
    next_n = max([e["n"] for e in entries], default=0) + 1
    for cm in re.finditer(r"\[(" + _PTR + r"(?:\s*[,;]\s*" + _PTR + r")*)\]", body):
        for ptr in re.split(r"\s*[,;]\s*", cm.group(1)):
            if ptr in ptr2n:
                continue
            bare = re.sub(r"^note:", "", ptr)
            rec = idx.get(bare) or idx.get(ptr)
            entries.append({"n": next_n, "text": bare, "ptr": ptr, "rec": rec})
            keys = {ptr, bare, "note:" + bare} | (_record_keys(rec[0], rec[1]) if rec else set())
            for k in keys:
                ptr2n.setdefault(k, next_n)
            next_n += 1

    def _cite(match):
        inner = match.group(1)
        parts = [p.strip() for p in re.split(r"\s*[,;]\s*", inner) if p.strip()]
        if not any(p in ptr2n for p in parts):
            return match.group(0)
        nums, locs = [], []
        for p in parts:
            if p in ptr2n:
                if ptr2n[p] not in nums:
                    nums.append(ptr2n[p])
            elif re.fullmatch(r"\d+", p):
                continue                            # the writer's own number next to a pointer: the pointer decides
            else:
                locs.append(p)                      # a locator such as "Sec. II-B" or "Table I"
        if locs and len(nums) == 1:
            return f"[{nums[0]}, {', '.join(locs)}]"
        return ", ".join(f"[{n}]" for n in sorted(nums)) + (f" ({', '.join(locs)})" if locs else "")

    body = re.sub(r"\[([^\[\]]*?(?:note:|src:|arxiv:|doi:|title:)[^\[\]]*)\]", _cite, body)
    # bare pointers in prose or table cells
    body = re.sub(r"(?<![\w/\[:])(" + _PTR + r")(?![\w/\]])",
                  lambda mm: f"[{ptr2n[mm.group(1)]}]" if mm.group(1) in ptr2n else mm.group(0), body)
    out = []
    for e in sorted(entries, key=lambda e: e["n"]):
        formatted = _ieee_entry(e["rec"][1], e["rec"][0], e["text"]) if e["rec"] else None
        out.append(f"[{e['n']}] {formatted or e['text']}")
    return body.rstrip() + "\n\n## References\n\n" + "\n\n".join(out) + "\n"


def _split(md: str) -> tuple[str, str, str]:
    """title, abstract, body (without the abstract and title)."""
    title = ""
    lines = md.splitlines()
    rest = []
    for line in lines:
        if not title and line.startswith("# "):
            title = line[2:].strip()
            continue
        rest.append(line)
    text = "\n".join(rest)
    abstract = ""
    m = re.search(r"^## Abstract\s*\n(.*?)(?=^## )", text, flags=re.S | re.M)
    if m:
        abstract = m.group(1).strip()
        text = text[: m.start()] + text[m.end():]
    return title, abstract, text


def pandoc_binary() -> str | None:
    """Prefer PATH; optionally use the binary installed in this Python's venv.

    No automatic downloads and no PATH/global environment mutation.
    """
    on_path = shutil.which("pandoc")
    if on_path:
        return on_path
    from importlib.util import find_spec
    package = find_spec("pypandoc")
    if package and package.origin:
        binary = Path(package.origin).parent / "files" / ("pandoc.exe" if os.name == "nt" else "pandoc")
        if binary.is_file() and os.access(binary, os.X_OK):
            return str(binary)
    return None


def _pandoc(md: str) -> str:
    binary = pandoc_binary()
    if binary is None:
        raise RuntimeError("Pandoc missing. Run `uv sync --locked` in the WiScientist directory.")
    proc = subprocess.run([binary, "-f", "markdown+tex_math_single_backslash", "-t", "latex", "--wrap=none", "--shift-heading-level-by=-1"],
                          input=md, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr[:2000])
    return proc.stdout


def _demote(tex: str) -> str:
    # drop pandoc's hypertarget wrappers (no hyperref in the preamble) and the
    # manual "I. " numbering so IEEEtran numbers sections itself.
    tex = re.sub(r"\\hypertarget\{[^}]*\}\{%\n", "", tex)
    tex = re.sub(r"\\label\{[^}]*\}\}", "", tex)
    tex = re.sub(r"\\(section|subsection)\{([IVX]+)\.\s+", r"\\\1{", tex)
    tex = re.sub(r"\\subsection\{([A-Z])\.\s+", r"\\subsection{", tex)
    tex = tex.replace("\\section{References}", "\\section*{References}")
    # two-column class: longtable is not allowed; use a plain tabular in a table* float
    tex = re.sub(r"\\begin\{longtable\}\[\]\{(.*?)\}", r"\\begin{table*}[!t]\\centering\\footnotesize\\begin{tabular}{\1}", tex)
    tex = tex.replace("\\end{longtable}", "\\end{tabular}\\end{table*}")
    tex = re.sub(r"\\endhead\n", "", tex)
    tex = re.sub(r"\\endfirsthead\n", "", tex)
    tex = re.sub(r"\\endlastfoot\n", "", tex)
    tex = tex.replace("\\noalign{\\medskip}", "")
    # pandoc's column spec for pipe tables is >{\raggedright}p{(\columnwidth - n\tabcolsep) * \real{x}}
    tex = tex.replace("\\columnwidth", "\\textwidth")
    return tex


def _split_references(body_md: str) -> tuple[str, str]:
    """body without the reference list, and the reference list markdown ('' if none)."""
    m = re.search(r"^## References\s*\n", body_md, flags=re.M)
    if not m:
        return body_md, ""
    return body_md[: m.start()], body_md[m.end():]


def _bibliography(refs_md: str) -> str:
    """'[n] entry' paragraphs -> thebibliography (the P2 look: [n] labels, hanging indent)."""
    entries = [e.strip() for e in re.split(r"\n\s*\n", refs_md) if e.strip()]
    items = []
    for e in entries:
        m = re.match(r"^\[(\d+)\]\s*(.*)$", e, flags=re.S)
        if not m:
            continue
        n, text = m.group(1), m.group(2).replace("\n", " ")
        tex = _pandoc(text).strip()
        tex = re.sub(r"\\hypertarget\{[^}]*\}\{%\n", "", tex)
        items.append(f"\\bibitem{{ref{n}}} {tex}")
    if not items:
        return ""
    return "\\begin{thebibliography}{%d}\n" % max(len(items), 9) + "\n".join(items) + "\n\\end{thebibliography}\n"


def _display_blocks(text: str) -> list[tuple[int, int, int, int]]:
    """(start_offset, end_offset, start_line, end_line) of every \\[ ... \\] block (1-based lines)."""
    out = []
    for m in re.finditer(r"\\\[(.*?)\\\]", text, flags=re.S):
        out.append((m.start(), m.end(), text.count("\n", 0, m.start()) + 1, text.count("\n", 0, m.end()) + 1))
    return out


def _shrink_overfull_displays(tex_path: Path, log_path: Path, min_pt: float = 2.0) -> int:
    """Wrap every display block the log reports as overfull in \\resizebox{\\columnwidth}. Returns the count."""
    if not log_path.exists():
        return 0
    log = log_path.read_bytes().decode("utf-8", "replace").replace("\n", "")
    hits = set()
    for m in re.finditer(r"Overfull \\hbox \(([0-9.]+)pt too wide\) detected at line (\d+)", log):
        if float(m.group(1)) >= min_pt:
            hits.add(int(m.group(2)))
    if not hits:
        return 0
    text = tex_path.read_text(encoding="utf-8")
    blocks = _display_blocks(text)
    chosen = []
    for ln in sorted(hits):
        blk = next((b for b in blocks if b[3] == ln), None) or next((b for b in blocks if b[2] <= ln <= b[3]), None)
        if blk and blk not in chosen:
            chosen.append(blk)
    if not chosen:
        return 0
    for start, end, l0, l1 in sorted(chosen, reverse=True):      # from the end, so offsets stay valid
        inner = text[start + 2:end - 2].strip()
        if "\\resizebox" in inner or not inner:
            continue
        wrapped = "\\[\\resizebox{\\columnwidth}{!}{$\\displaystyle " + inner + "$}\\]"
        text = text[:start] + wrapped + text[end:]
    tex_path.write_text(text, encoding="utf-8")
    return len(chosen)


def build_pdf(skeleton_md_path: Path, out_dir: Optional[Path] = None,
              library_root: Optional[Path] = None, style: str = "article") -> Optional[Path]:
    """style: 'article' (the P2 exemplar look, default) or 'ieee' (IEEEtran conference)."""
    if not pandoc_binary() or (sys.platform != "linux" and not shutil.which("pdflatex")):
        return None
    out_dir = out_dir or skeleton_md_path.parent
    if library_root is None:
        from config_loader import discovery_root
        cand = discovery_root() / "library_v3"
        library_root = cand if cand.exists() else None
    md = skeleton_md_path.read_text(encoding="utf-8")
    md = resolve_references(md, library_root)
    md = mathfit.fit_markdown(md)          # break display equations that would overflow the column
    (out_dir / "skeleton_numbered.md").write_text(md, encoding="utf-8")
    title, abstract, body = _split(md)
    body, refs_md = _split_references(body)
    body_tex = _demote(_pandoc(body))
    abstract_tex = _pandoc(abstract) if abstract else ""
    bib_tex = _bibliography(refs_md)
    tex = PREAMBLES.get(style, PREAMBLE)
    safe_title = title.replace("&", "\\&").replace("%", "\\%")
    if style == "ieee":
        tex += "\\title{%s}\n\\author{\\IEEEauthorblockN{Anonymous}}\n\\maketitle\n" % safe_title
    else:
        tex += "\\title{%s}\n\\author{Anonymous}\n\\date{\\today}\n\\maketitle\n" % safe_title
    if abstract_tex:
        tex += "\\begin{abstract}\n" + abstract_tex + "\\end{abstract}\n"
    tex += body_tex + "\n" + bib_tex + "\\end{document}\n"
    (out_dir / "main.tex").write_text(tex, encoding="utf-8")
    # IEEEtran.cls: use a real one if on TEXMF, else fall back to a vendored shim next to this module
    shim = Path(__file__).resolve().parent.parent / "vendor_tex"
    env = None
    if shim.exists():
        import os
        env = dict(os.environ)
        env["TEXINPUTS"] = f"{shim}:" + env.get("TEXINPUTS", "")
    def _compile():
        if sys.platform == "linux":
            from runtime.linux import compile_discovery_tex
            return compile_discovery_tex(out_dir / "main.tex", timeout_s=300)
        for _ in range(2):
            subprocess.run(["pdflatex", "-interaction=nonstopmode", "-halt-on-error", "main.tex"],
                           cwd=str(out_dir), capture_output=True, timeout=300, env=env)  # bytes: TeX logs are not UTF-8
        return True
    if not _compile():
        return None
    # last resort for displays that still overflow: scale them to the column width and compile again
    if _shrink_overfull_displays(out_dir / "main.tex", out_dir / "main.log"):
        if not _compile():
            return None
    pdf = out_dir / "main.pdf"
    if not pdf.exists():
        return None
    final = out_dir / "skeleton.pdf"
    shutil.copyfile(pdf, final)
    return final
