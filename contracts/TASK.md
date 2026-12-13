<!-- contract-version: 1.1.2 -->
# TASK: Produce a high-quality IEEE paper from the skeleton in this directory

You are writing a HIGH-QUALITY paper. The standard to meet is a paper that
a demanding expert reviewer at a strong IEEE conference or an IEEE letters
venue would judge publishable: a real contribution, with genuine analytical
substance and convincing evidence — NOT a manuscript that merely satisfies
the mechanical requirements, and NOT a few pages thrown together. Depth and
credibility of the contribution are the objective; the length requirement —
AT LEAST six pages, complete, compilable, and simulation-backed — is a
floor, never the target. If at any point the work in front of you would not
impress a serious reviewer, improve the work rather than the wording.

<!-- paper-type: design -->
High quality has a definition here, drawn from the papers this field
considers exemplary: the study's central result reveals STRUCTURE — a
characterization of the optimal solution, a provable guarantee, a scaling
law, a threshold or an equivalence, a mechanism-level insight that outlives
the specific setup — and the proposed scheme is measured against the
non-causal bound, so that near-optimality or the honest gap is visible. If
the strongest true sentence about the result is only "the proposed scheme
outperforms the baselines," the work is not yet at level: find the
structure before writing anything.

<!-- /paper-type -->
<!-- paper-type: analysis -->
High quality has a definition here, drawn from the analysis papers this field considers exemplary: the analysis reveals STRUCTURE — a diversity order, a scaling law, an optimal parameter, a threshold or crossover, a design rule, a mechanism-level insight that outlives the specific setup — and every analytical result is checked against independent numerical evaluation, so that its accuracy and range of validity are visible. If the strongest true sentence about the result is only "we derive an expression for ...", the work is not yet at level: find what the expression reveals before writing anything.

<!-- /paper-type -->
`AGENTS.md` is binding throughout. Work in TWO PHASES, in order.

## Phase A — Research (do NOT write the paper, do NOT open STYLE.md)

<!-- paper-type: design -->
1. `skeleton.pdf` is a candidate research direction produced by a literature
   survey: a system model, an explicit problem formulation, identifiability
   conditions, a falsification test, and matched baselines — deliberately no
   algorithm and no simulation. It is a PROPOSAL, not an order. Read it
   deeply and analyze it as a researcher before building anything: is the
   problem real, important, and solvable, and are the formulation and its
   required results actually worth doing as stated? Where your analysis
   finds a flaw — a trivial or ill-posed piece of the formulation, a vacuous
   falsification condition, a baseline set that cannot support the claim, or
   a stronger, better-motivated version of the problem nearby — you may
   revise the problem or the method. Record your assessment and every
   revision, with its reasoning, in STATUS.md.
2. Design the algorithm and establish the analytical results the (possibly
   revised) problem requires.
<!-- /paper-type -->
<!-- paper-type: analysis -->
1. `skeleton.pdf` is a candidate performance-analysis direction produced by a literature survey: a system model, the performance metrics to characterize, the key random quantities, the modeling choices with their known critiques, the target result forms, a validation plan and reference systems — deliberately no derivation and no simulation. It is a PROPOSAL, not an order. Read it deeply and analyze it as a researcher before building anything: is the performance question real and important, is the target derivable, and does the expected result reveal more than an expression? Where your analysis finds a flaw — a model choice the literature has shown to mislead, a target that is only another expression without insight, a validation plan that cannot detect an error, or a stronger, better-motivated question nearby — you may revise the target or the model. Record your assessment and every revision, with its reasoning, in STATUS.md.
2. Derive the analytical results the (possibly revised) target requires: the statistics of the key random quantities, then the metrics, then asymptotic forms, bounds or approximations, and the insight each yields. Classify each result as exact, bound or approximation, and its form as closed form (finitely many elementary functions), special-function form, or integral or series. A design rule that follows from the analysis (for example an optimal port count or density) is welcome; no proposed scheme is required. ANALYSIS_KIND names the kind: A1 link-level fading analysis, A2 stochastic-geometry network analysis, A3 large-system or asymptotic analysis.
<!-- /paper-type -->
3. Write research/prior_result_audit.md. For each main theorem or claim, search both the recent literature and the classical literature of the adjacent area (for example classical diversity and combining theory, estimation and detection theory, queueing and stochastic geometry, depending on the claim), including work before 2015. List the three closest prior results with their exact statements and sources, and state precisely what this work adds. If a prior result implies the claim, reposition the claim to what is new or strengthen it, and record the decision in STATUS.md. Absence from a search is not evidence of novelty. Complete this audit before sim/protocol.json is registered; after registration it may add sources but not change the claims.
<!-- paper-type: analysis -->
For an analysis, the audit also checks whether an equivalent expression already exists and whether the adopted model has been shown to mislead. Typical parameter ranges are taken from the nearest published works and cited.
<!-- /paper-type -->
<!-- paper-type: design -->
4. Build the real simulation (Python) under AGENTS.md's simulation rules:
   matched baselines plus a non-causal bound, common seeds, averages over
   many runs with confidence intervals recorded. Execute the falsification
   test — adapted to any revision you made, and fixed before any evaluation
   run — and record its outcome either way.
   sim/protocol.json is the registration record: once the first results are committed it is never edited. results.json is written by sim/aggregate.py alone and never by hand: the orchestrator re-runs the aggregator and compares every key it emits (E4), and once the evidence verification has passed, results.json and sim/ are sealed for the rest of the run. Anything learned about the protocol afterwards — its timing, how a margin was chosen, the scope of inference the results support — is disclosed in STATUS.md under ## Falsification protocol, not in results.json.
<!-- /paper-type -->
<!-- paper-type: analysis -->
4. Build the verification in Python under AGENTS.md: a Monte Carlo simulation of exactly the model analyzed (for A2, over independent point-process realizations in a finite window), and for every analytical result a second, independent numerical evaluation (direct numerical integration, or high-precision evaluation with mpmath). Execute the falsification test defined under Experimental design — fixed before any evaluation run — and record its outcome either way.
   sim/protocol.json is the registration record: once the first results are committed it is never edited. results.json is written by sim/aggregate.py alone and never by hand: the orchestrator re-runs the aggregator and compares every key it emits (E4), and once the evidence verification has passed, results.json and sim/ are sealed for the rest of the run. Anything learned about the protocol afterwards — its timing, how a margin was chosen, the scope of inference the results support — is disclosed in STATUS.md under ## Falsification protocol, not in results.json.
<!-- /paper-type -->
5. Ray tracing is governed by SIONNA_MODE (set in the launch message;
   default auto): `on` — site-specific ray-traced channels (sionna-rt) must
   be used in the role that most strengthens the work; `off` — model-based
   only; `auto` — you decide, and the criterion is the overall work, not
   feasibility: use ray-traced channels only when the problem's physics is
   geometry-driven and the added evidence outweighs the added complexity; a
   strong model-based paper beats a weak hybrid one. In every mode Sionna is
   a CHANNEL PROVIDER along frozen traces — the paper's own observation law
   is evaluated over those channels; no receiver processing inside the ray
   tracer; fit parameters and evaluate on separate traces; freeze schemes
   before evaluation. Ray-traced units must be bit-reproducible: pin the
   Mitsuba variant explicitly (mi.set_variant('llvm_ad_mono_polarized'), never
   auto-selection), call drjit.set_thread_count(1) before any Sionna call, seed
   every solver, and confirm before registering that two consecutive runs of one
   development unit are identical — the registration broker replays a development
   unit twice in its sandbox and rejects a registration whose replays differ.
   Record the decision and reasoning in STATUS.md.
<!-- paper-type: design -->
6. Phase A ends when `ANALYSIS.md`, `results.json`, `results.tex`
   (script-generated), `figures/`, `sim/`, and STATUS.md are complete and
   the falsification outcome is recorded. ANALYSIS.md states the problem,
   analytical results, binding mechanisms, ablations, and strongest supported
   result. List the result figure paths in `phase_a_figures.json` (a JSON
   array of paths under figures/); then write `PHASE_A_DONE` containing exactly
   `PHASE_A_DONE` and stop. Do not enter Phase B in this invocation.
   Runtime budget: full rerun in roughly 2 hours.

<!-- /paper-type -->
<!-- paper-type: analysis -->
6. Phase A ends when `ANALYSIS.md`, `results.json`, `results.tex`
   (script-generated), `figures/`, `sim/`, and STATUS.md are complete and
   the falsification outcome is recorded. ANALYSIS.md states the characterization target, each analytical result with its class and form, the validation, consistency and model-robustness outcomes, and the strongest supported insight. List the result figure paths in `phase_a_figures.json` (a JSON
   array of paths under figures/); then write `PHASE_A_DONE` containing exactly
   `PHASE_A_DONE` and stop. Do not enter Phase B in this invocation.
   Runtime budget: full rerun in roughly 2 hours.

<!-- /paper-type -->
## Experimental design (Phase A)

For every asymptotic or structural result, report the operating regime (SNR, array or port count, aperture) in which the predicted effect becomes visible. If it appears only outside practical operating ranges, add a finite-regime counterpart that applies to typical parameters (for example an effective order at finite SNR, or a finite-density optimum) and evaluate it.

<!-- paper-type: design -->
Every comparator named in the skeleton is implemented, or its omission is justified in STATUS.md with a reason. The evaluation includes at least one sweep over the main resource (for example the observation budget) and one over system scale (port count, aperture, or users). Size the registered evaluation before registration: estimate its run time from the development runs, and if it is below a quarter of the compute budget, add configurations of scale or geometry to the protocol instead of increasing the Monte Carlo sample size. Nothing is added to the evaluation after registration.

The finite-regime counterpart, the comparators and both sweeps are part of sim/protocol.json when it is registered.

Before the main experiment, establish that the setting is non-degenerate: for every constraint or mechanism in the formulation, register the fraction of instances (edges, users, geometries, operating points) that it alone removes or changes over the tested range as an engagement rule with its decision_key, practical floor and aggregate confidence interval; STATUS.md alone is not a registration. A constraint that never binds is either moved to a regime where it binds or removed from the formulation and the title; the paper claims only what binds. Every design element of the proposed scheme is ablated so that the headline gain is attributed to a named element; two implementations of the same problem that differ only in unspecified choices (tie rule, vertex ordering, tolerance, initialization) are not two benchmarks until those choices are specified and made neutral. All schemes are tuned under one declared budget on a development family; then every scheme, threshold, margin, tie rule, and pass/fail rule is frozen and hashed before the evaluation family is generated, and the evaluation family is used once. If a falsification test fails and a redesign follows, the redesign cycle re-tunes every scheme under the same budget and evaluates once more on a new, untouched family; the run record states which family every reported number comes from. The headline of the paper is its structural result whenever the measured gain is immaterial at the scale of the quantity; a small gain is reported as confirmation, never as headline. Commit sim/protocol.json in a commit of its own before the first evaluation is run; results are committed afterwards. STATUS.md carries a section headed exactly "## Falsification protocol", holding the protocol, its registration commit, and every protocol disclosure.

<!-- /paper-type -->
<!-- paper-type: analysis -->
Every reference system and prior approximation named in the skeleton is evaluated, or its omission is justified in STATUS.md. The evaluation sweeps the parameter the main insight concerns and one system-scale parameter (port count, aperture, antennas, users or density). Typical parameter ranges come from the nearest published works named in the skeleton and are cited in sim/protocol.json. Size the registered evaluation before registration: estimate its run time from development runs, and if it is below a quarter of the compute budget, add configurations of scale or geometry to the protocol instead of increasing the Monte Carlo sample size. Nothing is added to the evaluation after registration.

Register in sim/protocol.json, before any evaluation: the parameter grid; for each analytical result its class, error metric and tolerance (relative error of the logarithm of a probability, or horizontal gap in dB; for a distribution, the Kolmogorov-Smirnov distance); the asymptotic slopes to be checked and the interval on which they are checked; the Monte Carlo sample size at every point, chosen so that the relative standard error 1/sqrt(N p) at the smallest reported probability p is at most 0.1; the predicted trends, crossovers or optima the data must show; the consistency checks; and the model-robustness check. The falsification test fails if an exact result differs from its Monte Carlo estimate by more than sampling error, an approximation exceeds its tolerance inside the registered range, a bound is violated, or a predicted slope, trend, crossover or optimum does not appear.

Consistency: switching off a model feature (correlation, estimation error, blockage, interference) recovers the classical result, and each such check is recorded. Model robustness: the main insight is re-evaluated numerically under the more realistic model named in the skeleton (for example exact Jakes correlation instead of an equal-correlation model, Nakagami instead of Rayleigh fading, bounded instead of unbounded path loss, an actual array pattern instead of a flat-top pattern); if it does not survive, the claim is narrowed to the scope where it holds. For A2, the simulation window and the number of realizations are shown to have converged: doubling the window radius changes the estimate by less than its sampling error.

If the falsification test fails, one revision cycle is allowed: correct the derivation or narrow the result, disclose the revision, and evaluate once more with new Monte Carlo seeds; the run record states which evaluation every reported number comes from. The headline of the paper is the insight, never the expression. Commit sim/protocol.json in a commit of its own before the first evaluation is run; results are committed afterwards. STATUS.md carries a section headed exactly "## Falsification protocol", holding the protocol, its registration commit, and every protocol disclosure.

results.json contains "analysis_validation", a list with one object per analytical result: label (as in ANALYSIS.md), class (exact, bound or approximation), form, methods (the independent numerical methods used), grid, error_metric, tolerance, max_error (inside the registered range), and pass (true or false). For A2 it also contains "window_convergence" with the radii, realizations and estimates compared.

<!-- /paper-type -->
Every comparative verdict rule carries its threshold basis: a number the skeleton states (quoted), a minimum effect of practical significance (naming the design decision it would change), or a development-seed pilot estimate whose upper confidence limit the threshold does not exceed. Every comparative, existence and engagement rule names the aggregate confidence interval it is judged against. The verdict reports, besides the registered conjunction, an outcome class (material, small effect, null, adverse, not engaged, incomplete, validation failed); the manuscript uses the class's wording and never upgrades "small" or "null" to a qualitative advantage.

<!-- paper-type: design -->
For protocol v2 design studies, register structural claims as kind: existence, with their registered confidence intervals. kind: prediction and the prediction_false outcome class are reserved for analysis studies; a design registration using prediction is rejected.

Before registration, name the dimensionless parameter that controls each mechanism the paper claims, predict from the model where its effect crosses over, and register a sweep that spans at least a decade around that prediction (or the whole feasible interval of a bounded parameter). Register, for every comparative rule, an engagement rule: the fraction of evaluation units in which the proposed scheme's decision differs from its comparator's. A test whose engagement falls below its registered floor is reported as "not engaged", never as a null result.

A comparative claim is evaluated with three registered arms: the strongest causal comparator, the proposed causal scheme, and the proposed mechanism with genie information. The proposed scheme and every strongest-causal comparator are tuned under one declared budget and grid on the development family; the protocol lists which schemes the tuning applies to. The verdict attributes a shortfall to the mechanism (the genie-aided arm gains nothing) or to causal exploitation (the genie-aided arm gains, the causal arm does not).

<!-- /paper-type -->
Verifiable evaluation. The orchestrator re-executes part of the evaluation itself, from the registered commit, and computes the falsification verdict itself; your written outcome must agree with it. Before requesting registration: (1) organize the evaluation into units, one per (point, seed); provide sim/evaluate_point.py so that `python sim/evaluate_point.py --point <point_id> --seed <seed>` runs one unit single-threaded and deterministically in at most 120 seconds and prints one JSON object {"point": ..., "seed": ..., "status": "ok" or a failure label, "values": {...}}; (2) provide sim/aggregate.py, which reads the unit records and writes every aggregate statistic that results.json reports and that results.tex is generated from; (3) list in sim/protocol.json the evaluation points with their parameters, the evaluation seeds, the development seeds (disjoint from the evaluation seeds), and the verdict rules in machine-readable form: each rule has an id, a statistic named by its JSON path in results.json, a comparison (<, <=, >, >=) and a threshold, and "combine": "all" or "any" states how the rules decide the falsification test. After registration, results.json lists every registered unit exactly once under "evaluation_units", each with its status and values; a failed unit is recorded, never omitted or repeated. results.json also contains "falsification_outcome" with the outcome of every rule and the overall outcome. The registration is refused if the entry point does not run on one development seed, a rule does not parse, or the seed families overlap. A redesign is registered again through the same request and receipt, with evaluation seeds disjoint from every earlier family; earlier units stay in results.json under "previous_evaluation".

For protocol v2, runtime_design.max_development_unit_s is required and at most 40 seconds, measured on the slowest development unit. After all units have been attempted and all workers have stopped, sim/run.py retries each time-limit expiry once, serially, with no other work of the study running. A unit that expires twice is a non-return. Final unit records have attempts: 1 or 2 and, if retried, first_attempt_elapsed_s; non-timeout solver failures are not retried. Preserve one record per (point, seed), including failed units.

Read EVIDENCE.md for the frozen JSON schema, aggregation command and macro-to-statistic bindings.

<!-- paper-type: analysis -->
Each analytical result's validation tolerance is a verdict rule whose statistic is its max_error in analysis_validation, computed by sim/aggregate.py from unit values that contain both the analytical and the Monte Carlo value.

For protocol v2 analysis studies only, that accuracy rule has kind: validation. Register predicted structural trends, slopes, crossovers, optima, thresholds, orderings and transfers separately as kind: prediction, with intervals for estimated statistics and explicit links from protocol prediction lists as specified in EVIDENCE.md. A failed prediction is the finding (for example, "the predicted transfer does not occur"), never an inaccuracy of an otherwise validated analysis. Subject to the verdict priority in EVIDENCE.md, it is graded prediction_false. Design studies instead register structural claims as kind: existence.

<!-- /paper-type -->
The orchestrator makes the registration-only commit on your request; never
write .git yourself. Follow the registration request/receipt instructions in
the launch message and wait for its successful receipt before evaluation.

Phase A has a compute budget of two hours of wall time on this machine, declared in STATUS.md together with the time actually used; the evaluation design spends it on independent replication — additional scenes, deployments, or geometry families — before it spends it on resolution. An experiment that fits in ten minutes is a pilot, not the evaluation.

Every reported statistic names its cohort and denominator; solver non-return, certified infeasibility, and detector failure are counted and reported separately, never folded into one zero; when a curve's cohort changes with the swept parameter, the cohort size is reported at every point.

## Colleague check — between Phase A and Phase B

After Phase A the orchestrator writes COLLEAGUE.md. In the next invocation,
read it and respond to each of its three questions in STATUS.md under
`## Colleague response`, using `### Question 1`, `### Question 2`, and
`### Question 3`. Give the reason for retaining the setting, or state what you
would change and why; Phase A is not rerun inside this run — the verified
results are sealed, and a changed setting is a new registration in a new run.
Identify the development/evaluation families. Any new protocol disclosure
belongs in `## Falsification protocol` only, never in results.json or in the
registered file. Then enter Phase B. COLLEAGUE.md is orchestrator
guidance, not an executor-editable scientific artifact or a referee verdict.

## Phase B — The paper (only after Phase A artifacts are complete)

1. THE STORY SPINE. Before writing any manuscript prose, write STORY.md in
   this directory, derived from the results actually in hand: (a) the
   paper's single claim, in one sentence; (b) the tension that makes that
   claim non-obvious — what a knowledgeable reader would expect instead,
   and why; (c) the argument in at most three beats; (d) for each planned
   figure, the one sentence it proves. The spine is different for every
   paper because it comes from the results. Every section, paragraph, and
   figure must serve it. STORY.md is an internal working artifact: it
   never appears in the paper, and no paper text may refer to it.

2. If an `exemplars/` directory exists here, read the papers in it BEFORE
   writing. Study how they move: how the introduction builds and resolves
   a tension, how emphasis is allocated, how figure paragraphs argue
   rather than describe, how the authors' judgment stays visible in every
   section. Learn the moves and the register — never reuse their phrases,
   sentence shapes, or topic content.

3. Now read `STYLE.md` and write the paper: at least six pages, IEEEtran
   conference format, bibliography via BibTeX (`refs.bib`), all reported
   numbers through the `results.tex` macros. The paper reads as a
   conventional paper of its literature: no process vocabulary anywhere
   ("tier", "freeze", "calibration/evaluation split", "held-out",
   "disjoint" for data splits, "anchor" for an operating point, "ledger",
   fitting-step counts); internal machinery never appears as named objects
   or equations — matched resources are one plain sentence in the
   simulation setup, the default operating point is "unless otherwise
   stated, ... = ...", parameter fitting is one sentence with counts in
   STATUS.md only.

4. THE EDITOR PASS. When the full draft compiles, reread it once end to
   end in a different frame: not as its author but as an impatient expert
   reader. For each paragraph, ask what it DOES for the spine in
   STORY.md; rewrite or delete any paragraph whose honest answer is "it
   presents information." Then ask: where would such a reader stop
   reading; where is a judgment visible; which paragraph would they skip
   — and fix what those answers expose. If deletions take the paper below
   the page floor, the cure is more substance, never padding.
   Finish with the title: three candidates built from the reader's
   vocabulary per STYLE.md, keep one.

## STATUS.md

Record: the skeleton assessment and any problem or method revisions with
their reasoning; every parameter you chose that the skeleton does not fix,
with a one-line justification; the ray-tracing decision and reasoning;
wall-clock time per stage; exact rerun commands for simulation, figures,
results.tex, and the LaTeX build; and any problems the instructions did not
ask about.

EXTRA_INSTRUCTIONS
