"""Discovery stages: prompt assembly, executor call, ingestion into the library.

keyword -> context pass -> technical pass -> scenes + cards -> skeletons -> scores
Each stage runs in its own working directory under <runs>/<run_id>/<stage>/ and
leaves receipts there; ingestion copies validated records into the library.
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Optional

from . import executors
from .library import Library

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE.parent))
from tools.paper_types import compose_contract, validate_paper_type

PROMPTS = HERE / "prompts"
SPEC = HERE / "SKELETON_SPEC_v3.md"
EXEMPLAR = HERE / "exemplar" / "P2_skeleton_exemplar.txt"
ANALYSIS_EXEMPLAR = HERE / "exemplar" / "A1_skeleton_exemplar.txt"


def _exemplar_text(paper_type: str) -> str:
    path = ANALYSIS_EXEMPLAR if paper_type == "analysis" else EXEMPLAR
    return path.read_text(encoding="utf-8")


def _tpl(name: str, paper_type: str = "design") -> str:
    return compose_contract((PROMPTS / f"{name}.md").read_text(encoding="utf-8"), paper_type)


ANALYSIS_CARD_FIELDS = (
    "metrics", "key_random_quantities", "model_choices", "target_result_forms",
    "validation_plan", "typical_ranges", "reference_systems", "structural_question",
)
ANALYSIS_SKELETON_FIELDS = (
    "metrics", "reference_systems", "validation_plan", "model_choices",
    "insight_question", "typical_ranges",
)


def _require_fields(record: dict, fields: tuple[str, ...]) -> None:
    missing = [key for key in fields if not record.get(key)]
    if missing:
        raise ValueError(f"{record.get('id', 'analysis record')}: missing {', '.join(missing)}")


def _prompt_card(card: dict, paper_type: str) -> dict:
    # Metadata is recorded by the harness, not added to the frozen design prompt.
    if paper_type == "design":
        return {k: v for k, v in card.items() if k not in ("paper_type", "analysis_kind")}
    return card


def _fill(template: str, **kw) -> str:
    # templates use {name}; literal braces in JSON examples are doubled.
    out = template.replace("{{", "\x00").replace("}}", "\x01")
    for k, v in kw.items():
        out = out.replace("{" + k + "}", str(v))
    return out.replace("\x00", "{").replace("\x01", "}")


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def _tag(spec: executors.ExecutorSpec) -> str:
    return f"{spec.name}:{spec.model}"


# ---------------------------------------------------------------- reading
def context_pass(lib: Library, run_dir: Path, keyword: str, topic_id: str,
                 spec: executors.ExecutorSpec, n_sources: int = 8) -> dict:
    wd = run_dir / "context"
    wd.mkdir(parents=True, exist_ok=True)
    prompt = _fill(_tpl("context_pass"), keyword=keyword, topic_id=topic_id, workdir=executors.prompt_workdir(spec, wd),
                   n_sources=n_sources, executor_tag=_tag(spec), library_digest=lib.digest(keyword, topic_id))
    rspec = spec.with_(network=True, search=True, sandbox="workspace-write", timeout_s=max(spec.timeout_s, 5400))
    rc = executors.run(prompt, wd, rspec, stage="context_pass")
    rows = [r for r in read_jsonl(wd / "sources.jsonl") if r.get("id")]
    for r in rows:
        r.setdefault("topic", topic_id)
    added = lib.append_many("sources", rows)
    reused = _ingest_reuse(lib, wd, topic_id)
    return {"stage": "context_pass", "records": len(rows), "added": added, "reused": reused,
            "receipt": rc.stdout_path, "cost_usd": rc.cost_usd}


def technical_pass(lib: Library, run_dir: Path, keyword: str, topic_id: str,
                   spec: executors.ExecutorSpec, n_papers: int = 12) -> dict:
    wd = run_dir / "technical"
    wd.mkdir(parents=True, exist_ok=True)
    scenes = sorted({s for r in lib.for_topic("sources", topic_id) for s in r.get("scenes", [])})
    prompt = _fill(_tpl("technical_pass"), keyword=keyword, topic_id=topic_id, workdir=executors.prompt_workdir(spec, wd),
                   n_papers=n_papers, scene_list=", ".join(scenes) or "(none yet)", executor_tag=_tag(spec),
                   library_digest=lib.digest(keyword, topic_id))
    rspec = spec.with_(network=True, search=True, sandbox="workspace-write", timeout_s=max(spec.timeout_s, 5400))
    rc = executors.run(prompt, wd, rspec, stage="technical_pass")
    papers = [r for r in read_jsonl(wd / "papers.jsonl") if r.get("id")]
    notes = [r for r in read_jsonl(wd / "notes.jsonl") if r.get("id")]
    for r in papers:
        r.setdefault("topic", topic_id)
    for r in notes:
        r.setdefault("topic", topic_id)
    a1 = lib.append_many("papers", papers)
    a2 = lib.append_many("notes", notes)
    reused = _ingest_reuse(lib, wd, topic_id)
    return {"stage": "technical_pass", "papers": len(papers), "notes": len(notes),
            "added": a1 + a2, "reused": reused, "receipt": rc.stdout_path, "cost_usd": rc.cost_usd}


def _ingest_reuse(lib: Library, wd: Path, topic_id: str) -> int:
    """reuse.jsonl: {"collection": ..., "id": ...} lines naming existing records that belong to this topic too."""
    n = 0
    for r in read_jsonl(wd / "reuse.jsonl"):
        coll, rid = r.get("collection"), r.get("id")
        if coll in ("sources", "papers", "notes", "scenes") and rid in lib.ids(coll):
            n += int(lib.link(coll, rid, topic_id))
            if coll == "notes":                       # a reused note brings its paper record along
                pid = (next((x for x in lib.load("notes") if x["id"] == rid), {}).get("paper") or {}).get("id")
                if pid and pid in lib.ids("papers"):
                    lib.link("papers", pid, topic_id)
    return n


# ---------------------------------------------------------------- scenes & cards
def _dump_topic_inputs(lib: Library, topic_id: str, wd: Path) -> None:
    for coll in ("sources", "papers", "notes"):
        rows = lib.for_topic(coll, topic_id)
        (wd / f"{coll}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
                                          encoding="utf-8")


def scene_select(lib: Library, run_dir: Path, keyword: str, topic_id: str, spec: executors.ExecutorSpec,
                 n_cards: int = 10, max_per_scene: int = 3, sionna_min: int | None = None,
                 min_notes: int = 4, paper_type: str = "design") -> dict:
    if sionna_min is None:
        sionna_min = 0 if paper_type == "analysis" else 3
    wd = run_dir / "scenes"
    wd.mkdir(parents=True, exist_ok=True)
    _dump_topic_inputs(lib, topic_id, wd)
    prompt = _fill(_tpl("scene_select", paper_type), keyword=keyword, topic_id=topic_id, workdir=executors.prompt_workdir(spec, wd),
                   n_cards=n_cards, max_per_scene=max_per_scene, sionna_min=sionna_min, min_notes=min_notes,
                   prior_problems=lib.prior_problems(topic_id, include_same_topic=paper_type == "analysis"))
    rspec = spec.with_(network=True, search=True, sandbox="workspace-write")   # may read more before writing cards
    rc = executors.run(prompt, wd, rspec, stage="scene_select")
    scenes = [r for r in read_jsonl(wd / "scenes.jsonl") if r.get("id")]
    cards = [r for r in read_jsonl(wd / "cards.jsonl") if r.get("id")]
    for r in scenes + cards:
        r.setdefault("topic", topic_id)
    existing_cards = {c["id"]: c for c in lib.load("cards")}
    for card in cards:
        card["paper_type"] = paper_type
        validate_paper_type(paper_type, card.get("analysis_kind"))
        if paper_type == "analysis":
            _require_fields(card, ANALYSIS_CARD_FIELDS)
            card.pop("comparators", None)
        if card["id"] in existing_cards and existing_cards[card["id"]].get("paper_type", "design") != paper_type:
            raise ValueError(f"Card id already belongs to another paper type: {card['id']}")
    (wd / "cards.jsonl").write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in cards), encoding="utf-8")
    # deterministic check of the four criteria against the library, recorded next to the executor's judgment
    for s in scenes:
        s["library_evidence"] = lib.scene_evidence(topic_id, s["id"])
    lib.append_many("scenes", scenes)
    lib.append_many("cards", cards)
    return {"stage": "scene_select", "scenes": len(scenes), "cards": len(cards),
            "sionna_cards": sum(1 for c in cards if c.get("evidence_level", {}).get("mode") == "sionna"),
            "receipt": rc.stdout_path, "cost_usd": rc.cost_usd}


# ---------------------------------------------------------------- skeletons
def _notes_block(lib: Library, topic_id: str, card: dict) -> str:
    notes = lib.notes_for_topic(topic_id)
    wanted = {n.get("note") for n in card.get("nearest", []) if isinstance(n, dict)}
    # nearest first, then the rest
    notes.sort(key=lambda n: (n["id"] not in wanted, n["id"]))
    parts = []
    for n in notes:
        parts.append(json.dumps(n, ensure_ascii=False))
    return "\n".join(parts)


def _sources_block(lib: Library, topic_id: str) -> str:
    return "\n".join(json.dumps(s, ensure_ascii=False) for s in lib.for_topic("sources", topic_id))


def write_skeleton(lib: Library, run_dir: Path, topic_id: str, card: dict, spec: executors.ExecutorSpec,
                   skeleton_id: Optional[str] = None, reuse_existing: bool = True,
                   retarget_context: str = "(not a retarget)") -> dict:
    paper_type, analysis_kind = validate_paper_type(card.get("paper_type", "design"), card.get("analysis_kind"))
    skeleton_id = skeleton_id or ("sk:" + card["id"].split(":", 1)[1])
    wd = run_dir / "skeletons" / skeleton_id.replace(":", "_")
    wd.mkdir(parents=True, exist_ok=True)
    prompt = _fill(_tpl("skeleton_write", paper_type), card_id=card["id"], topic_id=topic_id, workdir=executors.prompt_workdir(spec, wd),
                   skeleton_id=skeleton_id, card_json=json.dumps(_prompt_card(card, paper_type), ensure_ascii=False, indent=1),
                   notes_block=_notes_block(lib, topic_id, card), sources_block=_sources_block(lib, topic_id),
                   exemplar_text=_exemplar_text(paper_type), retarget_context=retarget_context)
    (wd / "prompt.md").write_text(prompt, encoding="utf-8")
    existing = (wd / "skeleton.md").read_text(encoding="utf-8") if (wd / "skeleton.md").exists() else ""
    if reuse_existing and len(existing.split()) > 1200:
        rc = executors.Receipt(executor="reuse", model="", argv=[], started_at="", elapsed_s=0, returncode=0,
                               cost_usd=0.0, result_text="", stdout_path=str(wd / "skeleton.md"), stderr_path="", stage="skeleton_write")
    else:
        # writing needs the library block in the prompt only: files, no web
        wspec = spec.with_(network=False, search=False, sandbox="workspace-write",
                           allowed_tools="Read,Write,Edit", disallowed_tools="Bash,WebSearch,WebFetch",
                           timeout_s=min(spec.timeout_s, 2400))
        rc = executors.run(prompt, wd, wspec, stage="skeleton_write")
    md = (wd / "skeleton.md").read_text(encoding="utf-8") if (wd / "skeleton.md").exists() else ""
    meta = {}
    if (wd / "skeleton.json").exists():
        try:
            meta = json.loads((wd / "skeleton.json").read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            meta = {}
    words = len(re.sub(r"## References.*", "", md, flags=re.S).split())
    meta.update(id=skeleton_id, topic=topic_id, card=card["id"], paper_type=paper_type)
    if paper_type == "analysis":
        meta["analysis_kind"] = analysis_kind
        if md:
            _require_fields(meta, ANALYSIS_SKELETON_FIELDS)
    else:
        meta.pop("analysis_kind", None)
    if md:
        (wd / "skeleton.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    record = {"id": skeleton_id, "topic": topic_id, "card": card["id"], "title": meta.get("title") or _title(md),
              "paper_type": paper_type, "analysis_kind": analysis_kind,
              "evidence_level": meta.get("evidence_level") or card.get("evidence_level"),
              "word_count": words, "path_md": str(wd / "skeleton.md"), "path_json": str(wd / "skeleton.json"),
              "pointers_used": meta.get("pointers_used", []), "receipt": rc.stdout_path, "cost_usd": rc.cost_usd,
              "ok": bool(md)}
    # keep a copy in the library
    ld = lib.skeleton_dir(skeleton_id.replace(":", "_"))
    if md:
        (ld / "skeleton.md").write_text(md, encoding="utf-8")
    if meta:
        (ld / "skeleton.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    lib.append("skeletons", record, dedup=False)   # latest record for an id wins in reports
    return record


def attach_pdf(lib: Library, skeleton_id: str, pdf: Optional[Path]) -> Optional[Path]:
    """Copy a built PDF next to the library's copy of the skeleton."""
    if not pdf or not Path(pdf).exists():
        return None
    ld = lib.skeleton_dir(skeleton_id.replace(":", "_"))
    dst = ld / "skeleton.pdf"
    shutil.copyfile(pdf, dst)
    return dst


def _title(md: str) -> str:
    for line in md.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return ""


def retarget_skeleton(lib: Library, run_dir: Path, skeleton_id: str,
                      analysis_kind: str, spec: executors.ExecutorSpec,
                      pdf_style: str = "article") -> dict:
    """Write a new analysis skeleton using the source records, never its old paths.

    Library-local copies are authoritative: imported indexes can contain paths
    from another machine. Refuse existing targets rather than overwriting them.
    No context/technical/scene executor calls are made by this operation.
    """
    from . import latex, report
    validate_paper_type("analysis", analysis_kind)
    if not re.fullmatch(r"sk:[A-Za-z0-9_-]+", skeleton_id):
        raise ValueError("Expected a skeleton id such as sk:T2-04")
    latest = {s["id"]: s for s in lib.load("skeletons")}
    if skeleton_id not in latest:
        raise ValueError(f"Unknown skeleton: {skeleton_id}")
    new_id = skeleton_id + "a"
    target = lib.root / "skeletons" / new_id.replace(":", "_")
    if new_id in latest or target.exists() or (run_dir / "skeletons" / new_id.replace(":", "_")).exists():
        raise ValueError(f"Retarget destination already exists: {new_id}")
    source_dir = lib.root / "skeletons" / skeleton_id.replace(":", "_")
    source_md = (source_dir / "skeleton.md").read_text(encoding="utf-8")
    source_meta = json.loads((source_dir / "skeleton.json").read_text(encoding="utf-8"))
    source = latest[skeleton_id]
    card_id = source_meta.get("card") or source["card"]
    cards = {c["id"]: c for c in lib.load("cards")}
    if card_id not in cards:
        raise ValueError(f"Missing source card: {card_id}")
    card = {**cards[card_id], "paper_type": "analysis", "analysis_kind": analysis_kind}
    card["reference_systems"] = card.pop("comparators", card.get("reference_systems", []))
    scene_id = source_meta.get("scene") or card.get("scene")
    scenes = {s["id"]: s for s in lib.load("scenes")}
    if scene_id not in scenes:
        raise ValueError(f"Missing source scene: {scene_id}")
    if latex.pandoc_binary() is None:
        raise ValueError("retarget PDF prerequisite missing: pandoc")
    for tool in ("pdflatex", "pdfunite"):
        if not shutil.which(tool):
            raise ValueError(f"retarget PDF prerequisite missing: {tool}")
    topic = source["topic"]
    run_dir.mkdir(parents=True, exist_ok=True)
    metadata = {"id": f"run:{run_dir.name}", "topic": topic, "paper_type": "analysis",
                "analysis_kind": analysis_kind, "source_skeleton": skeleton_id,
                "skeleton": new_id, "executor": spec.name, "model": spec.model,
                "state": "writing", "stages": []}

    def save():
        (run_dir / "run.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=1), encoding="utf-8")

    save()
    context = json.dumps({"source_skeleton": source_meta, "scene": scenes[scene_id]}, ensure_ascii=False, indent=1)
    context += "\n\n### Source skeleton (reframe, do not edit)\n" + source_md
    rec = write_skeleton(lib, run_dir, topic, card, spec, skeleton_id=new_id,
                         reuse_existing=False, retarget_context=context)
    if not rec["ok"]:
        raise ValueError(f"Retarget writer did not produce {new_id}")
    metadata.update(state="scoring", stages=["skeleton_write"])
    save()
    score = score_skeleton(lib, run_dir, new_id, spec)
    if score.get("score") is None:
        raise ValueError(f"Retarget scorer did not return a score for {new_id}")
    pdf = latex.build_pdf(Path(rec["path_md"]), library_root=lib.root, style=pdf_style)
    if pdf is None:
        raise ValueError(f"Retarget PDF build failed: {new_id}")
    library_pdf = attach_pdf(lib, new_id, pdf)
    topics = {s["topic"]: s["topic"] for s in latest.values()}
    for r in lib.load("runs"):
        if r.get("topic") and r.get("keyword"):
            topics[r["topic"]] = r["keyword"]
    report.portfolio(lib, topics, lib.root / "portfolio.md")
    bundle = report.bundle(lib, topic, topics[topic], lib.root / "bundles")
    if bundle is None:
        raise ValueError(f"Retarget ranked bundle build failed: {topic}")
    metadata.update(state="complete", stages=["skeleton_write", "score", "pdf", "report"],
                    cost_usd=(rec.get("cost_usd") or 0) + (score.get("cost_usd") or 0),
                    pdf=str(library_pdf), bundle=str(bundle))
    save()
    lib.append("runs", metadata)
    return metadata


# ---------------------------------------------------------------- scoring
def score_skeleton(lib: Library, run_dir: Path, skeleton_id: str, spec: executors.ExecutorSpec) -> dict:
    ld = lib.skeleton_dir(skeleton_id.replace(":", "_"))
    md = (ld / "skeleton.md").read_text(encoding="utf-8")
    wd = run_dir / "scores" / skeleton_id.replace(":", "_")
    wd.mkdir(parents=True, exist_ok=True)
    meta = json.loads((ld / "skeleton.json").read_text(encoding="utf-8")) if (ld / "skeleton.json").exists() else {}
    paper_type, analysis_kind = validate_paper_type(meta.get("paper_type", "design"), meta.get("analysis_kind"))
    prompt = _fill(_tpl("score", paper_type), skeleton_id=skeleton_id, skeleton_md=md,
                   exemplar_text=_exemplar_text(paper_type))
    sspec = spec.with_(network=False, search=False, sandbox="read-only",
                       allowed_tools="", disallowed_tools="Bash,Write,Edit,WebSearch,WebFetch",
                       max_turns=3, max_budget_usd=min(spec.max_budget_usd, 2.0), timeout_s=min(spec.timeout_s, 900))
    rc = executors.run(prompt, wd, sspec, stage="score")
    parsed = _extract_json(rc.result_text)
    rec = {"id": f"score:{skeleton_id}:{int(time.time())}", "skeleton": skeleton_id,
           "paper_type": paper_type, "analysis_kind": analysis_kind,
           "score": parsed.get("score"), "criteria": parsed.get("criteria"), "reasons": parsed.get("reasons", []),
           "reads_as_paper": parsed.get("reads_as_paper"), "sionna_justified": parsed.get("sionna_justified"),
           "scorer": _tag(sspec), "receipt": rc.stdout_path, "cost_usd": rc.cost_usd}
    if paper_type == "analysis":
        rec["model_realism"] = parsed.get("model_realism", (parsed.get("criteria") or {}).get("model_realism"))
    lib.append("scores", rec)
    return rec


def _extract_json(text: str) -> dict:
    """Parse the scorer's JSON; tolerate fences, a missing ']' after reasons, and fall back to regex."""
    m = re.search(r"\{.*\}", text, flags=re.S)
    if not m:
        return {}
    raw = m.group(0)
    candidates = [raw, raw.split("```")[0],
                  re.sub(r'"\s*,\s*"reads_as_paper"', '"], "reads_as_paper"', raw, count=1)
                  if '"reasons": [' in raw and '"], "reads_as_paper"' not in raw and '"],\n "reads_as_paper"' not in raw else raw]
    for c in candidates:
        try:
            obj = json.loads(c)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            continue
    # regex fallback: score, reasons (quoted strings inside the reasons array), flags
    out: dict = {}
    ms = re.search(r'"score"\s*:\s*(\d+(?:\.\d+)?)', raw)
    if ms:
        out["score"] = float(ms.group(1)) if "." in ms.group(1) else int(ms.group(1))
    mr = re.search(r'"reasons"\s*:\s*\[(.*?)(?:\]|,\s*"reads_as_paper")', raw, flags=re.S)
    if mr:
        out["reasons"] = re.findall(r'"((?:[^"\\]|\\.)*)"', mr.group(1))
    mc = re.search(r'"criteria"\s*:\s*\{([^}]*)\}', raw)
    if mc:
        out["criteria"] = {k: int(v) for k, v in re.findall(r'"(\w+)"\s*:\s*(\d+)', mc.group(1))}
    mp = re.search(r'"reads_as_paper"\s*:\s*(true|false)', raw)
    if mp:
        out["reads_as_paper"] = mp.group(1) == "true"
    mj = re.search(r'"sionna_justified"\s*:\s*"((?:[^"\\]|\\.)*)"', raw)
    if mj:
        out["sionna_justified"] = mj.group(1)
    return out


def reparse_scores(lib: Library, run_dir: Path) -> list[dict]:
    """Re-read scorer receipts for skeletons whose recorded score is null; append corrected records (no CLI call)."""
    latest = {}
    for s in lib.load("scores"):
        latest[s["skeleton"]] = s
    fixed = []
    for sk_id, rec in latest.items():
        if rec.get("score") is not None:
            continue
        rpath = Path(rec.get("receipt") or "")
        if not rpath.exists():
            continue
        try:
            obj = json.loads(rpath.read_text(encoding="utf-8"))
            text = obj.get("result") or ""
        except json.JSONDecodeError:
            text = rpath.read_text(encoding="utf-8")
        parsed = _extract_json(text)
        if parsed.get("score") is None:
            continue
        new = {**rec, "id": f"score:{sk_id}:{int(time.time())}", "score": parsed.get("score"),
               "criteria": parsed.get("criteria"), "reasons": parsed.get("reasons", []), "reads_as_paper": parsed.get("reads_as_paper"),
               "sionna_justified": parsed.get("sionna_justified"), "cost_usd": 0.0, "reparsed_from": rec["id"]}
        if rec.get("paper_type") == "analysis":
            new["model_realism"] = parsed.get("model_realism", (parsed.get("criteria") or {}).get("model_realism"))
        lib.append("scores", new)
        fixed.append(new)
    return fixed



_SMALL = {"a", "an", "the", "and", "or", "nor", "but", "for", "in", "on", "at", "to", "by", "of", "with", "under",
          "over", "via", "from", "as", "versus", "vs", "into", "onto", "per", "than"}


def title_case(t: str) -> str:
    """IEEE title case: capitalize every word except short function words; keep acronyms; capitalize after a colon."""
    def cap1(part: str) -> str:
        if not part or part.isupper() or any(ch.isdigit() for ch in part) or (len(part) > 1 and part[1:].lower() != part[1:]):
            return part                   # ISAC, 3D, mmWave, CRLB, eVTOL
        return part[:1].upper() + part[1:]

    def cap(w: str) -> str:
        return "-".join(cap1(part) for part in w.split("-"))
    words = t.strip().split()
    out = []
    for k, w in enumerate(words):
        core = w.strip("(),.;:")
        first = k == 0 or (k > 0 and words[k - 1].endswith(":")) or w.startswith("(")
        if core.lower() in _SMALL and not first:
            out.append(w.lower())
        else:
            out.append(w.replace(core, cap(core), 1) if core else w)
    return " ".join(out)


# ---------------------------------------------------------------- retitle
def _abstract_of(md: str) -> str:
    m = re.search(r"^## Abstract\s*\n(.*?)(?=^## )", md, flags=re.S | re.M)
    return m.group(1).strip() if m else ""


def retitle_topic(lib: Library, run_dir: Path, topic_id: str, spec: executors.ExecutorSpec,
                  only: Optional[list] = None) -> list[dict]:
    """One executor call per topic: rewrite every skeleton title in ComSoc style.

    The old title is kept in skeleton.json as `title_original`; skeleton.md's first
    line, the library copy and a fresh library record are updated. PDFs are not rebuilt
    here (the caller does that)."""
    latest = {}
    for s in lib.load("skeletons"):
        latest[s["id"]] = s
    sks = [s for s in latest.values() if s.get("topic") == topic_id and s.get("ok")]
    if only:
        sks = [s for s in sks if s["id"] in only]
    if not sks:
        return []
    block = []
    for s in sks:
        ld = lib.skeleton_dir(s["id"].replace(":", "_"))
        md = (ld / "skeleton.md").read_text(encoding="utf-8")
        meta = {}
        if (ld / "skeleton.json").exists():
            try:
                meta = json.loads((ld / "skeleton.json").read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                meta = {}
        block.append(json.dumps({"id": s["id"], "current_title": s.get("title", ""),
                                 "problem_sentence": meta.get("problem_sentence", ""),
                                 "abstract": _abstract_of(md)}, ensure_ascii=False))
    wd = run_dir / "retitle"
    wd.mkdir(parents=True, exist_ok=True)
    prompt = _fill(_tpl("retitle"), topic_id=topic_id, skeleton_block="\n".join(block))
    (wd / "prompt.md").write_text(prompt, encoding="utf-8")
    rspec = spec.with_(network=False, search=False, sandbox="read-only", allowed_tools="",
                       disallowed_tools="Bash,Write,Edit,WebSearch,WebFetch", max_turns=3,
                       max_budget_usd=min(spec.max_budget_usd, 2.0), timeout_s=min(spec.timeout_s, 900))
    rc = executors.run(prompt, wd, rspec, stage="retitle")
    parsed = _extract_json(rc.result_text)
    new_titles = {t.get("id"): title_case((t.get("title") or "").strip()) for t in parsed.get("titles", []) if isinstance(t, dict)}
    out = []
    for s in sks:
        title = new_titles.get(s["id"])
        if not title or title == s.get("title"):
            continue
        sid = s["id"].replace(":", "_")
        for d in (lib.skeleton_dir(sid), Path(s.get("path_md", "")).parent):
            md_path = d / "skeleton.md"
            if not md_path.exists():
                continue
            lines = md_path.read_text(encoding="utf-8").split("\n")
            for k, line in enumerate(lines):
                if line.startswith("# "):
                    lines[k] = "# " + title
                    break
            md_path.write_text("\n".join(lines), encoding="utf-8")
            jp = d / "skeleton.json"
            if jp.exists():
                try:
                    meta = json.loads(jp.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    meta = {}
                meta.setdefault("title_original", meta.get("title") or s.get("title"))
                meta["title"] = title
                jp.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        rec = {**s, "title": title, "title_original": s.get("title"), "retitle_receipt": rc.stdout_path}
        lib.append("skeletons", rec, dedup=False)
        out.append({"id": s["id"], "old": s.get("title"), "new": title, "cost_usd": rc.cost_usd})
    return out
