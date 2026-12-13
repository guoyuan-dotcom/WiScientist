<!-- paper-type: design -->
# Scenes and candidate problems — written from the records, not from memory

Keyword: {keyword}
Topic id: {topic_id}
Working directory: {workdir}
Inputs: {workdir}/sources.jsonl, {workdir}/papers.jsonl, {workdir}/notes.jsonl
Outputs: {workdir}/scenes.jsonl and {workdir}/cards.jsonl

Read every record. Then do two things.

## 1. Scenes

For each scene slug that appears in the records, write one record and judge it
on four criteria, each answered with record ids:

{{"id": "scene:<slug>", "topic": "{topic_id}",
 "one_sentence": "In <system>, <operator> needs <capability>, but <mechanism> causes <consequence>.",
 "operator_named_in": ["src:..."],            criterion 1: a context source names the operator and the failure
 "peer_reviewed_full_notes": ["note:..."],    criterion 2: >= {min_notes} peer-reviewed full-text notes concern it
 "physical_asymmetry": "one paragraph: the mechanism conflict a reader sees at once (one-way vs two-way, causal vs non-causal, before vs after quantization, geometry vs statistics ...)",
 "not_treated_as_core": "which notes' limitations/open_problems show the mechanism is worked around rather than solved",
 "qualifies": true,
 "geometry_driven": true}}

A scene qualifies only when all four criteria hold. Do not manufacture a scene
to reach a count.

## 2. Candidate cards

From the qualifying scenes write exactly {n_cards} candidate problem cards,
at most {max_per_scene} per scene, and at least {sionna_min} of them
geometry-driven so that site-specific ray-traced channels (Sionna RT) are the
right evidence. Each card:

{{"id": "card:{topic_id}-<nn>", "topic": "{topic_id}", "scene": "scene:<slug>",
 "problem": "one sentence in the scene's terms",
 "mechanism": "the physical asymmetry or conflict this problem turns on, two sentences",
 "why_now": "what recent capability or evidence makes it addressable (record ids)",
 "nearest": [{{"note": "note:...", "leaves": "what it leaves for this problem"}}],
 "comparators": ["strongest ordinary method", "same-problem baseline", "non-causal bound"],
 "structural_question": "what characterization, condition, threshold or equivalence the problem could yield",
 "evidence_level": {{"mode": "model|sionna", "reason": "...", "scene_type": "urban|indoor|corridor|... (for sionna)"}},
 "novelty_risk": "the closest thing that might already solve it and why it does not (record ids)",
 "fits_three_hours": true}}

## Problems already proposed in earlier runs

These cards and skeletons exist from other topics. A new card must differ from
every one of them in mechanism or in the decision being designed; if a candidate
overlaps one, say so in scene_select.log and choose another. Reusing a scene slug
from an earlier run is fine when the records support it.

{prior_problems}

## Rules

Every field that states a fact about the literature cites record ids.
A card whose nearest works are not in notes.jsonl is not allowed; read more
first (web search + fetch) and append the notes. Do not write ten variants of
one problem; cards must differ in mechanism or in the decision being designed.
Prefer problems whose best outcome reveals structure over problems whose best
outcome is a percentage.

When finished write {workdir}/scene_select.log listing scenes judged, why the
non-qualifying ones failed, and the card ids.
<!-- /paper-type -->
<!-- paper-type: analysis -->
# Scenes and candidate problems — written from the records, not from memory

Keyword: {keyword}
Topic id: {topic_id}
Working directory: {workdir}
Inputs: {workdir}/sources.jsonl, {workdir}/papers.jsonl, {workdir}/notes.jsonl
Outputs: {workdir}/scenes.jsonl and {workdir}/cards.jsonl

Read every record. Then do two things.

## 1. Scenes

For each scene slug that appears in the records, write one record and judge it
on four criteria, each answered with record ids:

{{"id": "scene:<slug>", "topic": "{topic_id}",
 "one_sentence": "In <system>, <operator> needs <capability>, but <mechanism> causes <consequence>.",
 "operator_named_in": ["src:..."],            criterion 1: a context source names the operator and the failure
 "peer_reviewed_full_notes": ["note:..."],    criterion 2: >= {min_notes} peer-reviewed full-text notes concern it
 "physical_asymmetry": "one paragraph: the mechanism conflict a reader sees at once (one-way vs two-way, causal vs non-causal, before vs after quantization, geometry vs statistics ...)",
 "not_treated_as_core": "which notes' limitations/open_problems show the mechanism is worked around rather than solved",
 "qualifies": true,
 "geometry_driven": true}}

A scene qualifies only when all four criteria hold. Do not manufacture a scene
to reach a count.

## 2. Candidate cards

From the qualifying scenes write exactly {n_cards} candidate problem cards,
at most {max_per_scene} per scene, and at least {sionna_min} of them
geometry-driven so that site-specific ray-traced channels (Sionna RT) are the
right evidence. Each card:

{{"id": "card:{topic_id}-A<nn>", "topic": "{topic_id}", "paper_type": "analysis",
 "analysis_kind": "A1|A2|A3", "scene": "scene:<slug>",
 "problem": "one sentence in the scene's terms",
 "mechanism": "the physical asymmetry or conflict this problem turns on, two sentences",
 "why_now": "what recent capability or evidence makes it addressable (record ids)",
 "nearest": [{{"note": "note:...", "leaves": "what it leaves for this problem"}}],
 "reference_systems": ["each system and its information and resources"],
 "metrics": ["performance metrics"],
 "key_random_quantities": ["random quantities determining the metrics"],
 "model_choices": [{{"choice": "...", "nearest_modeling": "... [note:...]", "known_critique": "... [note:...] (or none found, not proof of validity)"}}],
 "target_result_forms": ["exact|bound|approximation; closed form|special-function form|integral|series"],
 "validation_plan": ["Monte Carlo of exactly the analyzed model", "second independent numerical evaluation of every result", "A2: window-convergence check"],
 "typical_ranges": [{{"parameter": "...", "range": "...", "source": "note:..."}}],
 "structural_question": "what order, scaling law, optimum, crossover or design rule the analysis could reveal",
 "evidence_level": {{"mode": "model|sionna", "reason": "...", "scene_type": "urban|indoor|corridor|... (for sionna)"}},
 "novelty_risk": "the closest thing that might already solve it and why it does not (record ids)",
 "fits_three_hours": true}}

## Problems already proposed in earlier runs

These cards and skeletons exist from other topics. A new card must differ from
every one of them in the performance question; if a candidate
overlaps one, say so in scene_select.log and choose another. Reusing a scene slug
from an earlier run is fine when the records support it.

{prior_problems}

## Rules

Every field that states a fact about the literature cites record ids.
A card whose nearest works are not in notes.jsonl is not allowed; read more
first (web search + fetch) and append the notes. Do not write ten variants of
one problem; cards must differ in the performance question.
Choose analysis_kind per card: A1 link-level fading analysis, A2 stochastic-geometry
network analysis, A3 large-system or asymptotic analysis. Use the -A id namespace
so existing design cards are not overwritten.
Prefer questions whose answer changes a design decision over questions whose
answer is only an expression. Model choices and typical parameter ranges are
traced to the nearest works with record ids, including known critiques.

When finished write {workdir}/scene_select.log listing scenes judged, why the
non-qualifying ones failed, and the card ids.
<!-- /paper-type -->
