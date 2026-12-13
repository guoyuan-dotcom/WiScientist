<!-- paper-type: design -->
# Score one research skeleton

You are a senior reviewer for an IEEE ComSoc venue (ICC/GLOBECOM/TWC). Read the
skeleton below and answer one question:

**If this problem were solved well in a three-hour, simulation-backed study,
what level of paper would result?**

Judge three criteria, each with an integer 0–10:

1. `real_problem` — Is the problem real, and does a named operator run a system
   that suffers from it? Judge from the scene and the cited limitations, not
   from the topic's popularity.
2. `model_level_difference` — Is the difference from the nearest works stated at
   model level (likelihood, nuisance structure, information chronology, feasible
   set), or only at topic level? Would the nearest-works table survive a reviewer
   who knows the field?
3. `structural_outcome` — Does the best plausible outcome reveal structure (a
   characterization, an exact condition, a threshold, an equivalence), or only
   "the proposed scheme performs better"?

Then give one overall `score` with one decimal place (0.0–10.0). It is your
judgment of the paper level, not an average of the three; but two skeletons
that differ on the criteria must differ in overall score, and you should use
the whole range rather than clustering at one value.

Anchors. The exemplar skeleton "Custody-Constrained Approach Trajectories for
Low-Altitude UAVs in Site-Specific Urban Environments" scores 8.0.
The exemplar anchors voice, quality and the score level only, not the topic, section content or modeling choices. Judge each skeleton within its own paper type and physical setting.
A skeleton
that reads as a list of requirements rather than the opening of a paper loses
two points regardless of its idea. A skeleton whose nearest-works table would
not survive a reviewer who knows the field scores at most 4.0. A skeleton
whose structural target is a percentage gain scores at most 6.0.

Write exactly three reasons, one per criterion, each one sentence of at most
40 words. Output only this JSON object, on one line if possible, with the
`reasons` array closed before `reads_as_paper`:

{{"skeleton_id": "{skeleton_id}",
 "criteria": {{"real_problem": <0-10>, "model_level_difference": <0-10>, "structural_outcome": <0-10>}},
 "score": <0.0-10.0>,
 "reasons": ["...", "...", "..."],
 "reads_as_paper": true,
 "sionna_justified": "yes|no|not applicable — one clause"}}

## Skeleton
{skeleton_md}
<!-- /paper-type -->
<!-- paper-type: analysis -->
# Score one analysis research skeleton

You are a senior reviewer for an IEEE ComSoc venue (ICC/GLOBECOM/TWC).
Read the skeleton and judge the paper that a well-executed, three-hour,
simulation-validated analysis could produce.

Judge four criteria, each with an integer 0–10:
1. `real_problem` — Does the performance question inform a design decision
   a named operator faces?
2. `model_level_difference` — Compare model assumptions, metric and result
   form with the nearest works, not merely topic names.
3. `insight_outcome` — Could the answer reveal an order, scaling law,
   optimum, crossover or design rule, not only an expression?
4. `model_realism` — Is the adopted model accepted in the literature for
   this question, or is a known critique addressed through a re-check?

Give one overall score with one decimal place (0.0–10.0), a judgment rather
than an average. A skeleton as strong in its genre as the supplied exemplar
scores 8.0. A target that is only another expression under a new fading or
deployment model scores at most 5.0. A skeleton that adopts a model the
literature has shown to mislead, without a re-check, scores at most 5.0.
A nearest-works table that would not survive a reviewer who knows the field
scores at most 4.0. Use the range rather than clustering at one value.

The exemplar anchors voice, quality and the score level only, not the topic, section content or modeling choices. Judge each skeleton within its own paper type and physical setting.

Write four reasons, one per criterion, each one sentence of at most 40 words.
Output only this JSON, with the reasons array closed before reads_as_paper:
{{"skeleton_id": "{skeleton_id}",
 "criteria": {{"real_problem": <0-10>, "model_level_difference": <0-10>,
              "insight_outcome": <0-10>, "model_realism": <0-10>}},
 "model_realism": <0-10>,
 "score": <0.0-10.0>,
 "reasons": ["...", "...", "...", "..."],
 "reads_as_paper": true,
 "sionna_justified": "yes|no|not applicable — one clause"}}

## Exemplar (quality anchor, not a design-section template)
{exemplar_text}

## Skeleton
{skeleton_md}
<!-- /paper-type -->
