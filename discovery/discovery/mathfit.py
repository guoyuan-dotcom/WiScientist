"""Make display equations fit a narrow column.

The skeleton writer tends to put a whole relation — or two relations joined by
\\qquad — on one display line. In a 3.1-inch column that overflows into the
neighbouring text. This module estimates the typeset width of a LaTeX math
string (in em) and, when it would not fit, rewrites the display as an
`aligned`/`gathered` block broken at top-level relation and binary-operator
signs. A last-resort scale-down is applied by latex.py from the pdflatex log.
"""
from __future__ import annotations

import re

COLUMN_EM = 21.0          # 3.1 in at 10 pt ≈ 22.3 em; keep a margin

_SPACING = {"\\,": 0.17, "\\:": 0.22, "\\;": 0.28, "\\!": 0.0, "\\ ": 0.33, "\\quad": 1.0, "\\qquad": 2.0}
_ZERO = {"left", "right", "big", "Big", "bigg", "Bigg", "bigl", "bigr", "Bigl", "Bigr", "biggl", "biggr",
         "displaystyle", "textstyle", "scriptstyle", "nonumber", "notag", "limits", "nolimits", "mathstrut",
         "phantom", "vphantom", "hphantom", "label"}
_WRAP = {"mathbf", "mathcal", "boldsymbol", "mathrm", "mathbb", "mathsf", "mathit", "mathfrak", "text", "textrm",
         "textbf", "textit", "operatorname", "hat", "bar", "tilde", "vec", "widehat", "widetilde", "underline",
         "overline", "dot", "ddot", "mathring", "breve", "check", "acute", "grave", "bm"}
_BIGOPS = {"sum", "prod", "int", "iint", "oint", "max", "min", "argmax", "argmin", "sup", "inf", "lim", "limsup",
           "liminf", "bigcup", "bigcap", "coprod", "bigvee", "bigwedge"}
_RELATIONS = {"=", "le", "ge", "leq", "geq", "neq", "ne", "approx", "equiv", "sim", "simeq", "propto", "in",
              "subseteq", "subset", "supseteq", "triangleq", "coloneqq", "to", "rightarrow", "leftarrow",
              "mapsto", "ll", "gg", "succeq", "preceq", "leqslant", "geqslant", "<", ">"}
_BINOPS = {"+", "-", "pm", "mp", "times", "cdot", "otimes", "oplus", "cup", "cap", "setminus", "vee", "wedge"}


def _tok(s: str, i: int) -> str:
    """The control sequence starting at s[i] == '\\' (never empty)."""
    m = re.match(r"\\[A-Za-z]+|\\.", s[i:], flags=re.S)
    return m.group(0) if m else "\\"


def _read_group(s: str, i: int) -> tuple[str, int]:
    """s[i] == '{' -> (content, index after matching '}')."""
    depth, j = 0, i
    while j < len(s):
        if s[j] == "\\":
            j += 2
            continue
        if s[j] == "{":
            depth += 1
        elif s[j] == "}":
            depth -= 1
            if depth == 0:
                return s[i + 1:j], j + 1
        j += 1
    return s[i + 1:], len(s)


def _read_arg(s: str, i: int) -> tuple[str, int]:
    """Argument after a command or _/^: a braced group, a command, or one character."""
    while i < len(s) and s[i] == " ":
        i += 1
    if i >= len(s):
        return "", i
    if s[i] == "{":
        return _read_group(s, i)
    if s[i] == "\\":
        t = _tok(s, i)
        return t, i + len(t)
    return s[i], i + 1


def width_em(s: str) -> float:
    """Rough typeset width of a math string in em (display style)."""
    if "\\\\" in s:
        lines = _split_top(s, ["\\\\"])
        if len(lines) > 1:
            return max(width_em(line) for line in lines)
    w, i, n = 0.0, 0, len(s)
    while i < n:
        c = s[i]
        if c == "\\":
            tok = _tok(s, i)
            i += len(tok)
            name = tok[1:]
            if tok in _SPACING:
                w += _SPACING[tok]
            elif name in _ZERO:
                if name in ("phantom", "hphantom", "vphantom", "label"):
                    _, i = _read_arg(s, i)
            elif name in _WRAP:
                arg, i = _read_arg(s, i)
                w += width_em(arg) if name not in ("text", "textrm", "textbf", "textit") else 0.5 * len(arg)
            elif name == "frac" or name == "dfrac" or name == "tfrac":
                a, i = _read_arg(s, i)
                b, i = _read_arg(s, i)
                w += max(width_em(a), width_em(b)) + 0.3
            elif name == "sqrt":
                a, i = _read_arg(s, i)
                w += width_em(a) + 0.9
            elif name in _BIGOPS:
                sub = sup = ""
                while i < n and s[i] in "_^":
                    if s[i] == "_":
                        sub, i = _read_arg(s, i + 1)
                    else:
                        sup, i = _read_arg(s, i + 1)
                w += max(1.3 if name in ("sum", "prod", "int", "bigcup", "bigcap") else 0.55 * len(name),
                         0.75 * width_em(sub), 0.75 * width_em(sup))
            elif name in _RELATIONS:
                w += 1.3
            elif name in _BINOPS:
                w += 1.1
            elif name in ("begin", "end"):
                _, i = _read_arg(s, i)
            elif name in ("cdots", "ldots", "dots", "vdots"):
                w += 1.2
            elif name in ("infty", "partial", "nabla", "forall", "exists", "emptyset"):
                w += 0.7
            elif name == "&":
                w += 0.9
            else:
                w += 0.65          # a Greek letter or a symbol
        elif c in "_^":
            arg, i = _read_arg(s, i + 1)
            w += 0.7 * width_em(arg)
        elif c == "{":
            arg, i = _read_group(s, i)
            w += width_em(arg)
        elif c == "&":
            i += 1
        elif c in "=<>":
            w += 1.3
            i += 1
        elif c in "+-":
            w += 1.1
            i += 1
        elif c in "()[]|":
            w += 0.4
            i += 1
        elif c in ",;:":
            w += 0.45
            i += 1
        elif c == " ":
            i += 1
        else:
            w += 0.55
            i += 1
    return w


def _split_top(s: str, seps: list[str]) -> list[str]:
    """Split s at top-level occurrences (outside braces and \\left..\\right) of any sep; drops the seps."""
    parts, depth, ldepth, i, start = [], 0, 0, 0, 0
    while i < len(s):
        c = s[i]
        if c == "\\":
            tok = _tok(s, i)
            if tok == "\\left":
                ldepth += 1
            elif tok == "\\right":
                ldepth -= 1
            if depth == 0 and ldepth == 0:
                hit = next((sp for sp in seps if s.startswith(sp, i)), None)
                if hit:
                    parts.append(s[start:i])
                    i += len(hit)
                    start = i
                    continue
            i += len(tok)
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
        elif depth == 0 and ldepth == 0:
            hit = next((sp for sp in seps if s.startswith(sp, i)), None)
            if hit:
                parts.append(s[start:i])
                i += len(hit)
                start = i
                continue
        i += 1
    parts.append(s[start:])
    return parts


_OPENERS = {"(", "[", "\\{", "\\lbrace", "\\langle", "\\lfloor", "\\lceil"}
_CLOSERS = {")", "]", "\\}", "\\rbrace", "\\rangle", "\\rfloor", "\\rceil"}
_SIZES = {"\\big", "\\Big", "\\bigg", "\\Bigg", "\\bigl", "\\bigr", "\\Bigl", "\\Bigr", "\\biggl", "\\biggr",
          "\\left", "\\right"}


def _top_level_positions(s: str) -> list[tuple[int, int, str, int]]:
    """(index, length, kind, paren_depth) of relation ('rel') and binary-operator ('bin') signs
    outside braces; paren_depth counts enclosing ( [ \\{ of any size."""
    out, depth, pdepth, i = [], 0, 0, 0
    while i < len(s):
        c = s[i]
        if c == "\\":
            tok = _tok(s, i)
            if tok in _SIZES:
                i += len(tok)
                continue                      # the delimiter that follows is counted below
            if tok in _OPENERS:
                pdepth += 1
            elif tok in _CLOSERS:
                pdepth = max(0, pdepth - 1)
            elif depth == 0 and tok[1:] in _RELATIONS and i > 0:
                out.append((i, len(tok), "rel", pdepth))
            elif depth == 0 and tok[1:] in _BINOPS and i > 0:
                out.append((i, len(tok), "bin", pdepth))
            i += len(tok)
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
        elif c in "([":
            pdepth += 1
        elif c in ")]":
            pdepth = max(0, pdepth - 1)
        elif depth == 0 and i > 0:
            if c in "=<>":
                out.append((i, 1, "rel", pdepth))
            elif c in "+-" and s[i - 1] not in "(=[{,^_" and s[max(0, i - 2):i] != "e^":
                out.append((i, 1, "bin", pdepth))
        i += 1
    return out


_RELATION_SEPS = [",\\qquad", ".\\qquad", ";\\qquad", "\\qquad", ",\\quad", "\\quad\\text{and}\\quad",
                  "\\quad\\text{ and }\\quad", "\\quad \\text{and} \\quad"]
_ST_SEPS = ["\\quad\\text{subject to}\\quad", "\\quad \\text{subject to}\\quad", "\\quad\\text{s.t.}\\quad",
            "\\quad \\text{s.t.}\\quad", "\\quad\\mathrm{s.t.}\\quad", "\\quad \\mathrm{s.t.}\\quad",
            "\\text{subject to}", "\\text{s.t.}", "\\mathrm{s.t.}", "\\quad"]


def _strip_spacing(s: str) -> str:
    s = re.sub(r"^(\\[,;:! ]|\\quad|\\qquad|\s)+", "", s)
    s = re.sub(r"(\\[,;:! ]|\\quad|\\qquad|\s)+$", "", s)
    return s


def _cuts(rest: str, max_level: int) -> list:
    return [p for p in _top_level_positions(rest) if p[0] > 0 and p[3] <= max_level]


def _chunk(rest: str, budget_first: float, budget_rest: float, max_level: int):
    """Greedy rows for `rest`: the last cut (at paren depth <= max_level) that fits each budget.
    Returns a list of row strings without the leading '&', or None if some row cannot be cut."""
    rows, budget = [], budget_first
    while True:
        rest = _strip_spacing(rest)
        if not rest or width_em(rest) <= budget:
            rows.append(rest)
            return rows
        fitting = [p for p in _cuts(rest, max_level) if width_em(rest[:p[0]]) <= budget]
        if not fitting:
            return None
        cut = fitting[-1]
        rows.append(_strip_spacing(rest[:cut[0]]))
        rest = rest[cut[0]:]
        budget = budget_rest


def _break_relation(piece: str, max_em: float) -> list[str]:
    """Break one relation into aligned rows.

    Layout A:  lhs &= a         Layout B:  &lhs =            (when the first rhs term is long)
               &\\quad + b                 &\\qquad a
               &\\quad + c                 &\\qquad + b
    Cuts are taken outside parentheses when possible; \\left/\\right become \\Big when a cut
    inside them is unavoidable, since \\left..\\right cannot straddle a line break."""
    piece = _strip_spacing(piece)
    if width_em(piece) <= max_em:
        return ["&" + piece]
    rels = [p for p in _top_level_positions(piece) if p[2] == "rel" and p[3] == 0]
    lhs, sign, rhs = "", "", piece
    if rels and width_em(piece[:rels[0][0]]) <= max_em * 0.6:
        r = rels[0]
        lhs, sign, rhs = _strip_spacing(piece[:r[0]]), piece[r[0]:r[0] + r[1]], piece[r[0] + r[1]:]
    for level in (0, 1, 99):
        if level > 0 and "\\left" in piece:
            rhs = re.sub(r"\\left\s*\.|\\right\s*\.", "", rhs)
            rhs = re.sub(r"\\(left|right)\s*", r"\\Big", rhs)
        if lhs:
            rows = _chunk(rhs, max_em - width_em(lhs + sign), max_em - 1.5, level)     # layout A
            if rows is not None:
                return [lhs + " &" + sign + rows[0]] + ["&\\quad " + r for r in rows[1:]]
            rows = _chunk(rhs, max_em - 2.5, max_em - 2.5, level)                     # layout B
            if rows is not None:
                return ["&" + lhs + " " + sign] + ["&\\qquad " + r for r in rows]
        else:
            rows = _chunk(rhs, max_em, max_em - 1.5, level)
            if rows is not None:
                return ["&" + rows[0]] + ["&\\quad " + r for r in rows[1:]]
    return ["&" + piece]                       # nothing to cut: the log-based scale-down will handle it


_ST_MARK = re.compile(r"\\(?:text|mathrm|textrm|operatorname|mathit)\s*\{\s*(?:subject\s+to|s\.t\.)\s*\}")


def _split_label(piece: str) -> tuple[str, str]:
    """'(P1)\\quad rest' -> ('(P1)', 'rest'); ('', piece) when there is no label."""
    m = re.match(r"^\s*(\(\s*(?:\\(?:mathrm|text|rm|textrm)\s*\{[^}]*\}|[A-Za-z0-9]+)\s*\)|\\text\{\([A-Za-z0-9]+\)\})"
                 r"\s*(?:\\qquad|\\quad|\\;|\\ |\s)*", piece)
    if m:
        return m.group(1), piece[m.end():]
    return "", piece


def _optimisation_rows(body: str, max_em: float) -> list[str] | None:
    """'(P1) min f  s.t.  c1, c2' -> aligned rows; None when the body is not an optimisation statement."""
    m = _ST_MARK.search(body)
    if not m:
        return None
    if body[:m.start()].count("{") != body[:m.start()].count("}"):
        return None                      # marker sits inside a group
    label, objective = _split_label(_strip_spacing(body[:m.start()]))
    constraints = _strip_spacing(body[m.end():])
    rows = []
    obj = (label + "\\quad " if label else "") + objective
    rows.extend(_break_relation(obj, max_em) if width_em(obj) > max_em else ["&" + obj])
    cons = [c for c in (_strip_spacing(x) for x in
                        _split_top(constraints, [",\\quad", ";\\quad", "\\quad", ",\\qquad", "\\qquad"])) if c]
    for k, c in enumerate(cons):
        lead = "&\\text{s.t.}\\quad " if k == 0 else "&\\phantom{\\text{s.t.}}\\quad "
        if width_em(c) <= max_em - 3:
            rows.append(lead + c)
        else:
            sub = _break_relation(c, max_em - 3)
            rows.append(lead + sub[0].lstrip("&"))
            rows.extend("&\\phantom{\\text{s.t.}}\\qquad " + r.lstrip("&").replace("\\quad ", "", 1) for r in sub[1:])
    return rows


def fit_display(tex: str, max_em: float = COLUMN_EM) -> str:
    """Return LaTeX for the inside of \\[ \\] that fits the column, or the input unchanged."""
    body = tex.strip()
    if not body or width_em(body) <= max_em:
        return tex
    if "\\begin{" in body or "\\\\" in body or "&" in body:
        return tex                       # already structured by the writer; the log-based scale-down covers it
    rows = _optimisation_rows(body, max_em)
    if rows:
        return "\\begin{aligned}\n" + " \\\\\n".join(rows) + "\n\\end{aligned}"
    pieces = [p for p in (_strip_spacing(x) for x in _split_top(body, _RELATION_SEPS)) if p]
    if len(pieces) > 1:
        label, first = _split_label(pieces[0])
        if label and not first:
            pieces = [label + "\\quad " + pieces[1]] + pieces[2:]
    if len(pieces) > 1 and all(width_em(p) <= max_em for p in pieces):
        return "\\begin{gathered}\n" + " \\\\\n".join(pieces) + "\n\\end{gathered}"
    rows = []
    for p in pieces:
        rows.extend(_break_relation(p, max_em))
    return "\\begin{aligned}\n" + " \\\\\n".join(rows) + "\n\\end{aligned}"


def fit_markdown(md: str, max_em: float = COLUMN_EM) -> str:
    """Apply fit_display to every $$...$$ block of a markdown document."""
    def repl(m):
        inner = m.group(1)
        fitted = fit_display(inner, max_em)
        return "$$" + fitted + "$$" if fitted is not inner else m.group(0)
    return re.sub(r"\$\$(.*?)\$\$", repl, md, flags=re.S)
