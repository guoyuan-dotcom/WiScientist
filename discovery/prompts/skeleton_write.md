<!-- paper-type: design -->
# Write one research skeleton (SKELETON_SPEC v3)

Card: {card_id}
Topic id: {topic_id}
Working directory: {workdir}
Outputs: {workdir}/skeleton.md and {workdir}/skeleton.json

You are writing the opening of a ComSoc paper — the part before any algorithm —
for the problem on the card below. The reader is a wireless researcher who will
decide in ten minutes whether this problem is worth three hours of research.
Write it the way the exemplar reads: the first page puts the reader in a scene;
the problem grows out of the scene; the physical asymmetry is stated in one
paragraph so the reader sees why the difficulty exists; the nearest works are
compared as a reviewer would; the contribution is one continuous paragraph of
what the study will deliver.

## Inputs

### The card
{card_json}

### Library notes for this topic (the only permitted source of literature facts)
{notes_block}

### Context sources (the only permitted source of deployment facts)
{sources_block}

### The exemplar (how a skeleton reads; copy its moves, not its sentences or topic)
{exemplar_text}

## Structure of skeleton.md (use exactly these headings)

# <Title: 8–12 words, a ComSoc journal title — "<design object or result> for <system> [with/under <condition>]" or "<system>: <deliverable> and <deliverable>"; head noun from the field (design, optimization, placement, beamforming, channel estimation, detection, tracking, handover, performance analysis, capacity characterization, feasibility condition); the system by its standard name (movable-antenna, pinching-antenna, near-field XL-MIMO, networked ISAC, cellular-connected UAV); no metaphor, no question, no When/Where/Which/How clause, no scene or city name, at most one colon — e.g. "Illuminator Placement for Elevation Observability in Multistatic ISAC over Urban Air Corridors", "Movable-Antenna Placement with Site-Specific Channels: A Movement-Cost Equivalence Condition">

## Abstract
One paragraph, 120–160 words: field value in one sentence; the operational
problem; what a solution changes; the structural question aimed at; the
evidence level. No gains, no method names.

## I. Operational Problem
One or two paragraphs. Scene first. In <system>, <operator> needs <capability>,
but <mechanism> causes <consequence>; who operates such a system and what
breaks for them, with the context sources cited as [src:...]. Then the
evidence that the literature struggles: cite two or more full-text
peer-reviewed notes whose authors state the limitation, as [note:...].
Inferences are written as inferences.

## II. System Model
The physical scene as Fig. 1 would show it: who transmits, who receives, what
is observed, what is known at decision time and by whom, which resource is
limited. The received-signal relation and the nuisance structure in the
paper's own notation, displayed with $$...$$ and every symbol bound in the
text ("... is given by ..., where ..."). Assumptions stated positively and
traced to how the nearest works model the same setting. No derivations.

## III. Problem Formulation
Decision variables and domains; what is fixed and known when the decision is
made; the objective as a quantity the reader recognizes; each constraint with
the physical requirement it encodes; then (P1) displayed. One paragraph on why
the nearest works do not already solve it, at model level (which of
likelihood, nuisance structure, information chronology or feasible set
differs). No solution method.

## IV. Nearest Works
A markdown table: Work | Task | Information used | Measure and result | Leaves for this problem | Locator.
Two to four rows, each from a note. Below it, two or three sentences that
answer "how does this differ from [n]?".

## V. Comparators
The strongest ordinary method, one or two same-problem baselines, one
non-causal bound; one sentence each with its information and resources.

## VI. Structural Target and Evidence Level
The characterization, exact condition, threshold or equivalence the problem
could yield, as a question, with the adjacent result in the notes that makes
it plausible. The evidence level: model-based simulation, or site-specific
ray-traced channels (Sionna RT) with the reason geometry matters and the kind
of scene, or measurement the system does not have. One sentence on whether
the study fits a three-hour compute budget.

## References
Numbered list, IEEE style, from the paper records only (published venue when
one exists; never a URL or arXiv id for a published work).

## Rules
- Every sentence about the literature or about deployment carries a pointer
  [note:...] or [src:...]. Textbook physics needs none.
- No algorithm, no simulation, no pre-registered test, no identifiability
  theorem, no numerical gain, no "must"/"shall" requirement language, no
  hypotheses H1–H3, no resource ledger.
- Declarative sentences; citation-led voice ("The authors in [n] ...").
- Abbreviations defined at first use. Bold matrices, bold lowercase vectors.
- Display equations are typeset in a 3.1-inch column: at most about 45
  characters of math per line. One relation per `$$ ... $$`; never join two
  relations with `\qquad` on one line — write "A and B are given by ... and
  ..., respectively" with two displays. Break a longer relation with
  `\begin{aligned} lhs &= a \\ &\quad + b \end{aligned}` at an `=` or a
  `+`; write an optimisation problem as an `aligned` block with the objective
  on the first row and each constraint on its own row after `\text{s.t.}`.
- Two to three pages when typeset: roughly 1400–2000 words excluding references.

Also write skeleton.json:
{{"id": "{skeleton_id}", "topic": "{topic_id}", "card": "{card_id}", "title": "...",
 "problem_sentence": "...", "scene": "scene:<slug>",
 "evidence_level": {{"mode": "model|sionna", "reason": "...", "scene_type": "..."}},
 "nearest": ["note:..."], "comparators": ["..."], "structural_question": "...",
 "references": ["<paper ids>"], "pointers_used": ["note:...", "src:..."],
 "word_count": 0}}

Before you finish, read your skeleton next to the exemplar. If the first page
does not put the reader in a scene, or a paragraph reads as a list of
requirements, rewrite it. Then stop.
<!-- /paper-type -->
<!-- paper-type: analysis -->
# Write one research skeleton (SKELETON_SPEC v3)

Card: {card_id}
Topic id: {topic_id}
Working directory: {workdir}
Outputs: {workdir}/skeleton.md and {workdir}/skeleton.json

You are writing the opening of a ComSoc paper — the part before any algorithm —
for the problem on the card below. The reader is a wireless researcher who will
decide in ten minutes whether this problem is worth three hours of research.
Write it the way the exemplar reads: the first page puts the reader in a scene;
the problem grows out of the scene; the physical asymmetry is stated in one
paragraph so the reader sees why the difficulty exists; the nearest works are
compared as a reviewer would; the contribution is one continuous paragraph of
what the study will deliver.

## Inputs

### The card
{card_json}

### Library notes for this topic (the only permitted source of literature facts)
{notes_block}

### Context sources (the only permitted source of deployment facts)
{sources_block}

### Retarget context (when supplied)
{retarget_context}
Reuse the source card, scene, notes and sources. Reframe the performance question
for the requested analysis_kind, deriving the analysis metadata from these records.
Do not invent new literature facts. The supplied source files are read-only context.

### The exemplar (how a skeleton reads; copy its moves, not its sentences or topic)
{exemplar_text}

Use the same exemplar for voice and scene moves; follow the analysis sections
below, not the exemplar's design structure. A1 is link-level fading analysis,
A2 stochastic-geometry network analysis, A3 large-system or asymptotic analysis.
The card's analysis_kind is fixed for this skeleton.

## Structure of skeleton.md (use exactly these headings)

# <Title: 8–12 words, a ComSoc journal title — "<design object or result> for <system> [with/under <condition>]" or "<system>: <deliverable> and <deliverable>"; head noun is an analysis noun (outage analysis, coverage analysis, diversity analysis, capacity characterization, performance analysis); the system by its standard name (movable-antenna, pinching-antenna, near-field XL-MIMO, networked ISAC, cellular-connected UAV); no metaphor, no question, no When/Where/Which/How clause, no scene or city name, at most one colon>

## Abstract
One paragraph, 120–160 words: field value in one sentence; the operational
problem; what a solution changes; the structural question aimed at; the
evidence level. No gains, no method names.

## I. Operational Problem
One or two paragraphs. Scene first. In <system>, <operator> needs <capability>,
but <mechanism> causes <consequence>; who operates such a system and what
breaks for them, with the context sources cited as [src:...]. Then the
evidence that the literature struggles: cite two or more full-text
peer-reviewed notes whose authors state the limitation, as [note:...].
Inferences are written as inferences.

## II. System Model
The physical scene as Fig. 1 would show it: who transmits, who receives, what
is observed, what is known at decision time and by whom, which resource is
limited. The received-signal relation and the nuisance structure in the
paper's own notation, displayed with $$...$$ and every symbol bound in the
text ("... is given by ..., where ..."). Assumptions stated positively and
traced to how the nearest works model the same setting. No derivations.

Add one paragraph on the model choices, each traced to how the nearest works
model it and to any known critique [note:...].

## III. Performance Characterization Target
The metrics displayed as equations; the key random quantities; the target result forms (exact, bound or approximation; closed form, special-function form, or integral or series); the analytical obstacle (the dependence, correlation or interference structure that makes the metric hard) and, at model level, why the nearest works do not already give it. No derivation.

## IV. Nearest Works
A markdown table: Work | Model assumptions | Metric and result form | Leaves for this question | Locator; two to four rows, each from a note; below it, two or three sentences that answer 'how does this differ from [n]?'.

## V. Reference Systems and Validation
The reference systems (for example a fixed antenna, selection or maximal-ratio combining, a regular grid deployment, a prior approximation) with their resources; the validation plan (a Monte Carlo simulation of exactly the analyzed model, a second independent numerical evaluation of every result, and for A2 a window-convergence check); the typical parameter ranges, each from a nearest work [note:...].

## VI. Insight Target and Evidence Level
The order, scaling law, optimum, crossover or design rule the analysis could reveal, as a question, with the adjacent result in the notes that makes it plausible; the more realistic model under which the insight must be re-checked; the evidence level (model-based unless geometry decides the answer); one sentence on whether the study fits the compute budget.

## References
Numbered list, IEEE style, from the paper records only (published venue when
one exists; never a URL or arXiv id for a published work).

## Rules
- No derivation, no simulation.
- Every sentence about the literature or about deployment carries a pointer
  [note:...] or [src:...]. Textbook physics needs none.
- No algorithm, no simulation, no pre-registered test, no identifiability
  theorem, no numerical gain, no "must"/"shall" requirement language, no
  hypotheses H1–H3, no resource ledger.
- Declarative sentences; citation-led voice ("The authors in [n] ...").
- Abbreviations defined at first use. Bold matrices, bold lowercase vectors.
- Display equations are typeset in a 3.1-inch column: at most about 45
  characters of math per line. One relation per `$$ ... $$`; never join two
  relations with `\qquad` on one line — write "A and B are given by ... and
  ..., respectively" with two displays. Break a longer relation with
  `\begin{aligned} lhs &= a \\ &\quad + b \end{aligned}` at an `=` or a
  `+`; write an optimisation problem as an `aligned` block with the objective
  on the first row and each constraint on its own row after `\text{s.t.}`.
- Two to three pages when typeset: roughly 1400–2000 words excluding references.

Also write skeleton.json:
{{"id": "{skeleton_id}", "topic": "{topic_id}", "card": "{card_id}", "title": "...",
 "paper_type": "analysis", "analysis_kind": "<the card analysis_kind>",
 "problem_sentence": "...", "scene": "scene:<slug>",
 "evidence_level": {{"mode": "model|sionna", "reason": "...", "scene_type": "..."}},
 "nearest": ["note:..."], "metrics": ["..."], "reference_systems": ["..."],
 "key_random_quantities": ["..."], "target_result_forms": ["..."],
 "validation_plan": ["..."], "model_choices": [{{"choice": "...", "nearest_modeling": "... [note:...]", "known_critique": "... [note:...]"}}],
 "insight_question": "...", "typical_ranges": [{{"parameter": "...", "range": "...", "source": "note:..."}}],
 "references": ["<paper ids>"], "pointers_used": ["note:...", "src:..."],
 "word_count": 0}}

Before you finish, read your skeleton next to the exemplar. If the first page
does not put the reader in a scene, or a paragraph reads as a list of
requirements, rewrite it. Then stop.
<!-- /paper-type -->
