# Context pass — where the deployment pain is written down

Keyword: {keyword}
Topic id: {topic_id}
Working directory: {workdir}
Output file: {workdir}/sources.jsonl (one JSON object per line; append, never overwrite)

You are reading for one thing: operational scenes. A scene is a named operator
(a network operator, an airspace manager, a regulator, a factory, a vehicle fleet)
that needs a capability and loses something concrete when it is missing. Research
papers rarely say this; magazines, standards, regulator documents, white papers,
and testbed or measurement reports do. Read those.

## Already in the library

Earlier runs on neighbouring keywords read these (record id, title, class, scenes,
keyword overlap). Do not read or record any of them again. If one belongs to this
topic too, write one line to {workdir}/reuse.jsonl:
{{"collection": "sources", "id": "<its id>"}} — it then counts for this topic with its
existing quotes and locators. Spend the reading budget on sources not listed here.

{library_digest}

## What to read

Find and read {n_sources} new sources of these kinds, in this order of preference:
1. IEEE Communications Magazine, IEEE Wireless Communications, IEEE Network,
   IEEE Vehicular Technology Magazine articles (last three years) on the keyword.
2. 3GPP technical reports and specifications (TR/TS) that define the use cases and
   requirements behind the keyword; ITU-R and ETSI documents.
3. Regulator or authority documents (aviation authorities for anything airborne,
   spectrum regulators, national 6G programmes).
4. Operator and vendor white papers with numbers.
5. Testbed, prototype and measurement papers (any venue) that report what broke.

Use your web search tool to find them and fetch the pages to read them
(WebFetch, or curl/python in your shell — whichever your CLI provides). Read the whole document
where it is accessible; note the sections you actually read.

For every source write one record:

{{"id": "src:<short-slug>", "topic": "{topic_id}", "kind": "context",
 "title": "...", "authors_or_body": "...", "venue": "...",
 "venue_class": "magazine|standard|regulator|whitepaper|testbed|other",
 "year": 2025, "url": "...", "read_level": "full|partial|abstract",
 "sections_read": ["..."],
 "deployment_context": {{
    "operator": "who operates the system (specific)",
    "capability": "what they need",
    "failure": "what breaks or is missing today, in their words",
    "numbers": "any figure the source gives (coverage %, latency, detection rate, cost)",
    "quote": "<= 25 words verbatim", "locator": "section or page"}},
 "scenes": ["scene:<slug>", ...],
 "entities": ["<system settings, mechanisms, quantities named>"],
 "extracted_by": "{executor_tag}"}}

Rules. A record whose deployment_context has no quote and no locator is not
evidence; mark read_level accordingly. Do not invent operators, numbers or
documents; if a search turns up nothing readable, say so in a final line of
{workdir}/context_pass.log and stop. Name scenes consistently across records
(the same slug for the same scene). Prefer sources you can actually open over
sources you can only see in a search snippet.

When finished, write {workdir}/context_pass.log with: queries run, sources
opened, sources rejected and why, and the list of scene slugs you used.
