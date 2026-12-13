# Technical pass — read the peer-reviewed literature in full

Keyword: {keyword}
Topic id: {topic_id}
Scenes found so far (from the context pass): {scene_list}
Working directory: {workdir}
Output files: {workdir}/papers.jsonl and {workdir}/notes.jsonl (append, one JSON object per line)

## Already in the library

Earlier runs read these works in full (note id, title, read level, topics, scenes,
keyword overlap). Do not read or record any of them again. If one is an anchor or
a nearest work for this topic, write one line to {workdir}/reuse.jsonl:
{{"collection": "notes", "id": "<note id>"}} — its note then counts for this topic
with its existing quotes and locators, and its paper record comes along. Spend the
{n_papers} full reads on works not listed here (their reference lists are still
worth following).

{library_digest}

## What to read

Find the anchors: the most cited peer-reviewed works of the last five years on
the keyword (IEEE Transactions, JSAC, TWC, TSP, TCOM, TVT, WCL/CL, ICC, GLOBECOM,
WCNC, ICASSP) plus the two or three classics they all cite. Use your web search tool; where a
work has an arXiv version, open its arXiv HTML page (WebFetch, or curl in your
shell) and read the
whole paper; otherwise read what the publisher page exposes and mark read_level.
Follow the reference lists of the anchors one hop for the works that matter to a
scene. Read {n_papers} works in full.

For every work write a paper record and a note record.

Paper record:
{{"id": "<doi:... | arxiv:... | title:slug-year>", "title": "...", "authors": ["..."],
 "venue": "IEEE Trans. Wireless Commun.", "venue_class": "transactions|letters|journal|conference|preprint",
 "year": 2024, "month": "Apr.", "volume": "23", "number": "4", "pages": "1234--1248",
 "doi": "...", "arxiv": "...", "url": "...", "aliases": ["arxiv:...", "doi:..."],
 "peer_reviewed": true, "read_level": "full|abstract|metadata", "topic": "{topic_id}"}}

Note record (the claims; every item carries a locator and a short quote):
{{"id": "note:<paper id>", "topic": "{topic_id}", "kind": "technical",
 "paper": {{"id": "<paper id>", "title": "...", "venue_class": "...", "year": 2024,
           "peer_reviewed": true, "read_level": "full"}},
 "scenes": ["scene:<slug>", ...],
 "entities": ["<system setting>", "<mechanism>", "<quantity>", ...],
 "setting": "one sentence: who transmits, who receives, what is observed, what is known when",
 "information_assumptions": "what the method assumes known (CSI, positions, covariance, ...)",
 "method_idea": "the key idea in two sentences, no acronym stacks",
 "measure_result": "the performance measure and the headline result with its condition",
 "limitations": [{{"text": "...", "quote": "<= 25 words", "locator": "Sec. V / p. 7"}}],
 "open_problems": [{{"text": "...", "quote": "...", "locator": "..."}}],
 "baselines": ["what it compares against and what information each baseline has"],
 "structural_results": [{{"text": "a characterization, exact condition, threshold or equivalence", "locator": "Thm. 1"}}],
 "geometry_driven": true,
 "extracted_by": "{executor_tag}"}}

Rules. Limitations and open problems are what the authors say, not what you
infer; inferences go into a separate field "inferred": ["..."]. read_level
"full" only when you read the body; a note from an abstract is marked "abstract"
and its limitations list stays empty. Assign each note to the scenes it
concerns; add new scene slugs if the literature reveals a scene the context pass
missed. Set geometry_driven true when the result depends on site-specific
propagation (blockage, multipath, near-field geometry, antenna position along a
structure), which is where ray-traced channels would change the evidence.

When finished write {workdir}/technical_pass.log: queries, works opened, works
rejected and why, and any scene slugs added.
