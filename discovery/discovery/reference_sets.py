"""Metadata-only reference-set discovery. Never fetch a PDF or approve a set.

Crossref is used as the publisher-deposited metadata record, not as evidence
that a manuscript is freely redistributable. Legal manuscript links and genre
judgments are explicit candidate annotations, checked by the operator before
approval. Page classes mean short (4--6, ICC/GLOBECOM/WCL) and full (10--16),
not an assertion that every published article has exactly 6 or 13 pages.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]


def get_metadata(url):
    if not url.startswith("https://api.crossref.org/works"):
        raise ValueError("Reference discovery fetches Crossref JSON metadata only")
    request = urllib.request.Request(url, headers={"User-Agent": "WARA-reference-set/1.0", "Accept": "application/json"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=40) as response:
                if "json" not in response.headers.get("Content-Type", ""):
                    raise ValueError("Expected metadata JSON, not a downloadable paper")
                return json.load(response)["message"]
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 503) or attempt == 2:
                raise
            time.sleep(3 * (attempt + 1))


def plain(text):
    return html.unescape(re.sub("<[^>]+>", "", text))


def metadata_record(candidate, metadata, genre, pages):
    doi = metadata.get("DOI", "").lower()
    if doi != candidate["doi"].lower():
        raise ValueError("DOI identity mismatch")
    title = plain(metadata.get("title", [""])[0])
    venue = plain(metadata.get("container-title", [""])[0])
    match = re.fullmatch(r"(\d+)[–-](\d+)", metadata.get("page", ""))
    if not match:
        raise ValueError(f"Published page range is unavailable: {doi}")
    count = int(match[2]) - int(match[1]) + 1
    short_venue = ("Wireless Communications Letters" in venue or
                   bool(re.search(r"\bICC\b|GLOBECOM|Global Communications Conference", venue, re.I)))
    if "workshop" in venue.lower():
        short_venue = False
    if not (short_venue and 4 <= count <= 6 if pages == 6 else
            10 <= count <= 16 and metadata.get("type") == "journal-article"):
        raise ValueError(f"Wrong venue/page class: {title} ({venue}, {count} pages)")
    if candidate.get("genre") != genre or not candidate.get("genre_reason"):
        raise ValueError("Candidate needs an explicit genre judgment and reason")
    date = metadata.get("published", {}).get("date-parts", [[]])[0]
    if not date or date[0] > datetime.now(timezone.utc).year:
        raise ValueError("Missing or future publication record")
    manuscript = candidate.get("author_manuscript_url")
    if manuscript and not candidate.get("legal_basis"):
        raise ValueError("A manuscript link requires a legal-source explanation")
    return {
        "id": candidate.get("id", doi.replace("/", "_")),
        "title": title,
        "authors": [plain(" ".join((a.get("given", ""), a.get("family", "")))).strip()
                    for a in metadata.get("author", [])],
        "doi": doi, "venue": venue, "year": date[0],
        "volume": metadata.get("volume"), "issue": metadata.get("issue"),
        "pages": metadata["page"], "page_count": count, "page_class": pages,
        "genre": genre, "genre_reason": candidate["genre_reason"],
        "subdirection_reason": candidate.get("subdirection_reason", candidate["genre_reason"]),
        "publication_status": "published",
        "publisher_url": metadata.get("resource", {}).get("primary", {}).get("URL") or "https://doi.org/" + doi,
        "author_manuscript_url": manuscript,
        "legal_basis": candidate.get("legal_basis"),
        "manuscript_search": candidate.get("manuscript_search", []),
        "verification": {
            "method": "publisher-deposited Crossref metadata; operator-curated genre and legal-link annotations",
            "record_url": "https://api.crossref.org/works/" + doi,
            "institutional_records": candidate.get("institutional_records", []),
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "metadata_sha256": hashlib.sha256(json.dumps(metadata, sort_keys=True).encode()).hexdigest(),
        },
    }


def propose(library, topic, genre, pages, *, candidates=None, keyword=None, fetch=get_metadata):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", topic):
        raise ValueError("Unsafe topic ID")
    destination = Path(library) / "reference_sets" / f"{topic}_{genre}_{pages}.json"
    if destination.exists():
        raise ValueError(f"Reference set already exists; preserve it and its approval: {destination}")
    catalog = candidates or HERE / "reference_candidates" / f"{topic}_{genre}_{pages}.json"
    if Path(catalog).exists():
        proposal = json.loads(Path(catalog).read_text())
        pool = proposal["papers"]
        scope = proposal["subdirection"]
    else:
        scope = keyword
        if not scope:
            raise ValueError("Unknown topic: provide --keyword or --candidates metadata annotations")
        response = fetch("https://api.crossref.org/works?" + urllib.parse.urlencode({"query": scope, "rows": 100}))
        pool = []
        for m in response["items"]:
            abstract = plain(m.get("abstract", ""))
            text = plain(" ".join(m.get("title", []))) + " " + abstract
            analysis = bool(re.search(r"analysis|outage|diversity|capacity|asymptotic", text, re.I))
            design = bool(re.search(r"design|optimization|optimisation|algorithm", text, re.I))
            if (genre == "analysis" and analysis and not design) or (genre == "design" and design):
                pool.append({"doi": m["DOI"], "genre": genre, "_metadata": m,
                             "genre_reason": "Provisional metadata classification: " + text[:500],
                             "author_manuscript_url": None,
                             "manuscript_search": ["No legal link in publisher metadata; operator must check repositories."]})
    accepted, excluded = [], []
    seen = set()
    for candidate in pool:
        if candidate["doi"].lower() in seen:
            continue
        seen.add(candidate["doi"].lower())
        try:
            metadata = candidate.get("_metadata") or fetch("https://api.crossref.org/works/" + candidate["doi"])
            record = metadata_record(candidate, metadata, genre, pages)
            accepted.append(record)
        except (ValueError, OSError) as exc:
            excluded.append({"doi": candidate["doi"], "reason": str(exc)})
        if len(accepted) == 10:
            break
    if len(accepted) < 8:
        raise ValueError(f"Only {len(accepted)} eligible verified papers (need 8--10); exclusions: {excluded}")
    payload = {"schema_version": 1, "id": destination.stem, "topic": topic,
               "genre": genre, "page_class": pages, "subdirection": scope,
               "status": "proposed", "approved_by": None, "approved_at": None,
               "papers": accepted, "excluded": excluded,
               "selection_note": "Purposive, topic-matched placement set; not a random sample of the literature.",
               "downloads": [], "approval_instructions":
               "Operator verifies scope/genre and legal access, sets status=approved, approved_by and approved_at. "
               "Supply local_pdf and pdf_sha256 for each legally obtained PDF afterwards. No auto-download."}
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("x", encoding="utf-8") as out:
        json.dump(payload, out, ensure_ascii=False, indent=2)
        out.write("\n")
    return destination

