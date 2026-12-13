"""The library: what the system has read, verified and done.

Append-only JSONL collections under one root:

  sources.jsonl   context sources (magazines, standards, regulators, white papers,
                  testbed and measurement reports) with deployment-context notes
  papers.jsonl    resolved bibliographic records (published venue, class, aliases)
  notes.jsonl     structured reading notes, one per fully read work (the claims)
  scenes.jsonl    candidate operational scenes with their four-criteria evidence
  cards.jsonl     candidate problem cards written from the notes
  skeletons.jsonl skeleton records (id, topic, card, paths, sionna, score)
  scores.jsonl    one score per skeleton with three reasons
  runs.jsonl      discovery runs: keyword, stages, receipts, cost
  links.jsonl     (collection, record id, topic): a record read for one topic that a
                  later run reused for another; the record itself is never duplicated

Records are never rewritten; corrections are new records that cite the old id
(`supersedes`). Only notes with read_level == "full" count as problem evidence.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Iterable, Optional

COLLECTIONS = ("sources", "papers", "notes", "scenes", "cards", "skeletons", "scores", "runs", "links")

_STOP = set("a an the of for in on with and or to via by from under over at as is are toward towards based aided "
            "enabled assisted using low high new novel systems system network networks communication communications "
            "wireless".split())

VENUE_CLASSES = ("transactions", "letters", "journal", "conference", "magazine",
                 "standard", "regulator", "whitepaper", "testbed", "preprint", "other")


def _slug(text: str, n: int = 48) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s[:n] or "x"


class Library:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "skeletons").mkdir(exist_ok=True)
        for c in COLLECTIONS:
            p = self.root / f"{c}.jsonl"
            if not p.exists():
                p.write_text("", encoding="utf-8")

    # ---- storage -------------------------------------------------------
    def path(self, collection: str) -> Path:
        if collection not in COLLECTIONS:
            raise ValueError(collection)
        return self.root / f"{collection}.jsonl"

    def load(self, collection: str) -> list[dict]:
        rows = []
        for line in self.path(collection).read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                rows.append(json.loads(line))
        return rows

    def ids(self, collection: str) -> set:
        return {r.get("id") for r in self.load(collection)}

    def append(self, collection: str, record: dict, dedup: bool = True) -> bool:
        """Append one record; returns False when an identical id already exists.

        When the id exists and the new record carries a topic, the existing record is
        linked to that topic instead (the library never stores a work twice)."""
        if "id" not in record:
            raise ValueError("record needs an id")
        if dedup and record["id"] in self.ids(collection):
            if record.get("topic") and collection in ("sources", "papers", "notes", "scenes", "cards"):
                self.link(collection, record["id"], record["topic"])
            return False
        record.setdefault("added_at", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        with self.path(collection).open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        return True

    def append_many(self, collection: str, records: Iterable[dict]) -> int:
        return sum(1 for r in records if self.append(collection, r))

    # ---- reuse across runs ---------------------------------------------
    def link(self, collection: str, rec_id: str, topic: str) -> bool:
        """Mark a record as belonging to a topic as well (append-only)."""
        lid = f"link:{collection}:{rec_id}:{topic}"
        if lid in self.ids("links"):
            return False
        return self.append("links", {"id": lid, "collection": collection, "record": rec_id, "topic": topic}, dedup=False)

    def linked_ids(self, collection: str, topic: str) -> set:
        return {l["record"] for l in self.load("links") if l.get("collection") == collection and l.get("topic") == topic}

    def for_topic(self, collection: str, topic: str) -> list[dict]:
        """Records read for this topic or linked to it by a later run."""
        linked = self.linked_ids(collection, topic)
        return [r for r in self.load(collection) if r.get("topic") == topic or r.get("id") in linked]

    @staticmethod
    def _tokens(text: str) -> set:
        return {t for t in re.findall(r"[a-z0-9][a-z0-9\-]+", (text or "").lower()) if t not in _STOP and len(t) > 2}

    def relevant(self, collection: str, keyword: str, limit: int = 40, exclude_topic: Optional[str] = None) -> list[tuple[float, dict]]:
        """Records whose title/entities/scenes/setting overlap the keyword, best first (token overlap)."""
        kw = self._tokens(keyword)
        if not kw:
            return []
        out = []
        for r in self.load(collection):
            if exclude_topic and r.get("topic") == exclude_topic:
                continue
            text = " ".join([str(r.get("title", "")), " ".join(r.get("entities", []) or []),
                             " ".join(r.get("scenes", []) or []), str(r.get("setting", "")),
                             str((r.get("paper") or {}).get("title", "")), str(r.get("one_sentence", "")),
                             str(r.get("problem", ""))])
            score = len(kw & self._tokens(text)) / len(kw)
            if score > 0:
                out.append((round(score, 2), r))
        out.sort(key=lambda x: -x[0])
        return out[:limit]

    def digest(self, keyword: str, topic: str, limit: int = 40) -> str:
        """What earlier runs already read that looks relevant to this keyword — for the reading prompts."""
        lines = []
        for coll, label in (("sources", "context source"), ("notes", "reading note")):
            for score, r in self.relevant(coll, keyword, limit=limit, exclude_topic=topic):
                if coll == "notes":
                    p = r.get("paper") or {}
                    lines.append(f'{{"collection": "notes", "id": "{r["id"]}", "title": {json.dumps(p.get("title", ""))}, '
                                 f'"read_level": "{p.get("read_level", "")}", "peer_reviewed": {str(bool(p.get("peer_reviewed"))).lower()}, '
                                 f'"topics": {json.dumps(sorted({r.get("topic")} | {l["topic"] for l in self.load("links") if l.get("record") == r["id"]}))}, '
                                 f'"scenes": {json.dumps(r.get("scenes", []))}, "overlap": {score}}}')
                else:
                    lines.append(f'{{"collection": "sources", "id": "{r["id"]}", "title": {json.dumps(r.get("title", ""))}, '
                                 f'"venue_class": "{r.get("venue_class", "")}", "scenes": {json.dumps(r.get("scenes", []))}, "overlap": {score}}}')
        return "\n".join(lines) if lines else "(nothing relevant yet)"

    def prior_problems(self, topic: str, include_same_topic: bool = False) -> str:
        """Prior problems; analysis also includes same-topic and retargeted skeletons."""
        latest = {}
        for s in self.load("skeletons"):
            latest[s["id"]] = s
        lines = []
        listed_skeletons = set()
        for c in self.load("cards"):
            if c.get("topic") == topic and not include_same_topic:
                continue
            sk = latest.get("sk:" + c["id"].split(":", 1)[1])
            if sk:
                listed_skeletons.add(sk["id"])
            lines.append(json.dumps({"card": c["id"], "scene": c.get("scene"), "problem": c.get("problem", ""),
                                     "skeleton_title": (sk or {}).get("title", "")}, ensure_ascii=False))
        if include_same_topic:
            # Retargets keep the source card id and may have no dedicated card.
            for sid, sk in latest.items():
                if sid not in listed_skeletons:
                    lines.append(json.dumps({"card": sk.get("card"), "skeleton": sid,
                                             "scene": sk.get("scene"),
                                             "problem": sk.get("problem_sentence") or sk.get("problem", ""),
                                             "skeleton_title": sk.get("title", "")}, ensure_ascii=False))
        return "\n".join(lines) if lines else "(none)"

    # ---- identity ------------------------------------------------------
    @staticmethod
    def paper_key(rec: dict) -> str:
        """Stable key: DOI, else arXiv id, else slug(title)+year."""
        doi = (rec.get("doi") or "").lower().strip()
        if doi:
            return "doi:" + doi
        arx = (rec.get("arxiv") or "").lower().strip()
        if arx:
            return "arxiv:" + re.sub(r"v\d+$", "", arx)
        return f"title:{_slug(rec.get('title', ''))}-{rec.get('year', '')}"

    def find_paper(self, key_or_alias: str) -> Optional[dict]:
        k = key_or_alias.lower()
        for p in self.load("papers"):
            if p.get("id", "").lower() == k or k in [a.lower() for a in p.get("aliases", [])]:
                return p
        return None

    # ---- evidence queries ---------------------------------------------
    def notes_for_topic(self, topic: str, full_only: bool = False) -> list[dict]:
        rows = self.for_topic("notes", topic)
        if full_only:
            rows = [n for n in rows if n.get("paper", {}).get("read_level") == "full"]
        return rows

    def notes_by_entity(self, entity: str, topic: Optional[str] = None) -> list[dict]:
        e = entity.lower()
        out = []
        for n in self.load("notes"):
            if topic and n.get("topic") != topic:
                continue
            if any(e == x.lower() for x in n.get("entities", [])):
                out.append(n)
        return out

    def recurring_limitations(self, topic: str, min_papers: int = 2) -> dict:
        """Entity -> list of (paper id, limitation text) when >= min_papers full-text
        peer-reviewed notes state a limitation on the same entity."""
        acc: dict[str, list] = {}
        for n in self.notes_for_topic(topic, full_only=True):
            if not n.get("paper", {}).get("peer_reviewed"):
                continue
            for ent in n.get("entities", []):
                for lim in n.get("limitations", []) + n.get("open_problems", []):
                    acc.setdefault(ent.lower(), []).append((n["id"], lim.get("text", "")))
        return {e: v for e, v in acc.items() if len({pid for pid, _ in v}) >= min_papers}

    def scene_evidence(self, topic: str, scene_id: str) -> dict:
        """The four criteria of SKELETON_SPEC v3 §scene selection, from records."""
        sources = [s for s in self.for_topic("sources", topic) if scene_id in s.get("scenes", [])]
        notes = [n for n in self.notes_for_topic(topic, full_only=True) if scene_id in n.get("scenes", [])]
        peer = [n for n in notes if n.get("paper", {}).get("peer_reviewed")]
        return {
            "named_operator_sources": len([s for s in sources if s.get("deployment_context", {}).get("operator")]),
            "peer_reviewed_full_notes": len(peer),
            "structural_results": sum(len(n.get("structural_results", [])) for n in notes),
            "limitations": sum(len(n.get("limitations", [])) for n in notes),
        }

    # ---- skeleton storage ---------------------------------------------
    def skeleton_dir(self, skeleton_id: str) -> Path:
        d = self.root / "skeletons" / skeleton_id
        d.mkdir(parents=True, exist_ok=True)
        return d

    def summary(self) -> dict:
        out = {c: len(self.load(c)) for c in COLLECTIONS}
        notes = self.load("notes")
        out["notes_full"] = sum(1 for n in notes if n.get("paper", {}).get("read_level") == "full")
        out["notes_peer_reviewed_full"] = sum(1 for n in notes if n.get("paper", {}).get("read_level") == "full"
                                             and n.get("paper", {}).get("peer_reviewed"))
        return out


def pointer_check(lib: "Library") -> dict:
    """Invariant 1 of SKELETON_SPEC v3: every pointer in every skeleton body resolves to a library record."""
    import re
    idx = set()
    for coll in ("papers", "sources", "notes"):
        for r in lib.load(coll):
            idx.add(r.get("id"))
            idx.update(r.get("aliases") or [])
            if r.get("doi"):
                idx.add("doi:" + r["doi"])
            if r.get("arxiv"):
                idx.add("arxiv:" + r["arxiv"])
    ptr = r"(?:note:|src:|arxiv:|doi:|title:)[^\s\[\]\(\),;]+"
    out = {}
    for d in sorted((lib.root / "skeletons").glob("sk_*")):
        md = d / "skeleton.md"
        if not md.exists():
            continue
        body = md.read_text(encoding="utf-8").split("## References")[0]
        found = set(re.findall(ptr, body))
        bad = sorted(p for p in found
                     if not ({p, re.sub(r"^note:", "", p), "note:" + re.sub(r"^note:", "", p)} & idx))
        out[d.name] = {"pointers": len(found), "unresolved": bad}
    return out
