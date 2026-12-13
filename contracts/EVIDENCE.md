<!-- contract-version: 1.1.2 -->
# Deterministic evidence interface — v1.1.2

This interface is shared by design and analysis. These are data contracts,
not manuscript wording. No LLM participates in registration or E1–E5.

## Before registration

All computational inputs and dependencies owned by this study must live under
sim/. Use the pinned executor Python, no downloads, no external files. The
broker first commits the sim/ prerequisites (excluding protocol.json), then
commits protocol.json alone. The latter commit is the complete reproducible
tree. Do not change registered sim/ files except through a new registration.
Prepare render and results.tex generation scripts before registration too.

sim/protocol.json uses these keys (other descriptive keys are welcome):

```json
{
  "evaluation_points": [{"id": "p1", "parameters": {"snr_db": 10}, "group": "snr"}],
  "evaluation_seeds": [100, 101],
  "development_seeds": [1, 2],
  "verdict_rules": [{"id": "accuracy", "statistic": "$.error", "comparison": "<=", "threshold": 0.01}],
  "combine": "all",
  "result_macro_paths": {"Rerror": "$.error"}
}
```

Seeds are distinct nonnegative integers. Point IDs are distinct nonempty
strings. Optional group names identify the point groups used in spot sampling;
without a group each point is its own group. With k at least the group count,
one unit is selected uniformly within each group and the remainder uniformly
without replacement from all other units. Otherwise k units are selected
uniformly from the complete population. Sampling occurs only after the results
commit, with an os.urandom seed recorded before re-execution.

JSON paths are simple paths such as $.analysis_validation[0].max_error or
RFC 6901 JSON pointers such as /analysis_validation/0/max_error. No expressions,
wildcards or Python evaluation. Comparisons are <, <=, > and >= against finite
numeric thresholds. A rule outcome is true when its comparison holds; overall
combines the outcomes with all or any. False is a valid scientific result,
not a framework failure, when the recorded outcome agrees.

result_macro_paths binds every results.tex macro name (without the backslash)
to its source statistic. Macro names are ASCII letters only (no digits, no underscores): a LaTeX control word cannot contain them, and the broker rejects the whole registration if one name does.
Render macro values with at most 15 significant digits (Python format(x, '.15g')), in plain decimal or e-notation; the verifier accepts a rendering that rounds the stored value or denotes the same double, and nothing else.
Aggregation must output these source values, including
any physical parameters/counts quoted by macros, at full stored precision.
Do not use duplicate numerical values as an implicit provenance mapping.

## Protocol v2 — new studies under contract v1.1

The preceding minimal example is the legacy v1 schema, retained for replay,
fault injection and the offline smoke fixture. New studies whose copied
contracts carry contract-version: 1.1 (including 1.1.2) must register protocol_version: 2.
All additions below are enforced only for that version; missing/legacy
versions keep their original checks and binary verdict.

For protocol_version 2, every new Phase B result macro must be bound in
research/phase_b_macro_bindings.json, the official record (not scratch/), as
a JSON object mapping macro names without backslashes to JSON path strings,
for example {"PBEffect": "$.gain_causal.value"}. Do not use nested objects
containing path/value metadata and do not replace a registered Phase A binding.
The gate checks each binding with macro_bindings_check against results.tex
and the unchanged results.json. Only a value-verified binding to a registered
verdict statistic, oracle_statistic or interval endpoint qualifies for the
figure-paragraph number-cap exemption. A different path qualifies only when
its resolved parent object is deeply equal to the registered path's parent
and its leaf key is identical (value, ci95_low or ci95_high); equal scalar
values alone do not establish provenance. Invalid bindings remain counted
and are identified by name in style_lint details. Legacy v1 checks are unchanged.

```json
{
  "protocol_version": 2,
  "runtime_design": {"max_development_unit_s": 10},
  "evaluation_points": [
    {"id": "low", "parameters": {"normalized_aging": 0.005}},
    {"id": "high", "parameters": {"normalized_aging": 0.5}}
  ],
  "evaluation_seeds": [100, 101],
  "development_seeds": [1, 2],
  "schemes": [
    {"id": "proposed", "role": "proposed"},
    {"id": "no_age", "role": "ablation", "removes": "aging label"},
    {"id": "fixed", "role": "baseline"},
    {"id": "causal", "role": "strongest_causal"},
    {"id": "future_bound", "role": "oracle", "information": "future channel at each decision"}
  ],
  "tuning": {
    "budget": {"draws": 4, "seeds": "development"},
    "grid": {"ridge": [0.01, 0.1, 1, 10]},
    "applies_to": ["proposed", "causal", "future_bound"]
  },
  "regime": [{
    "parameter": "normalized_aging", "parameter_key": "normalized_aging",
    "definition": "Doppler frequency times per-iteration delay",
    "predicted_crossover": 0.05, "basis": "ANALYSIS.md Prop. 2",
    "sweep": {"min": 0.005, "max": 0.5},
    "points": ["low", "high"], "bounded": false
  }],
  "verdict_rules": [
    {
      "id": "causal_gain", "kind": "comparative",
      "statistic": "$.gain_causal.value", "comparison": ">=", "threshold": 0.1,
      "threshold_basis": "practical",
      "basis_note": "Below 0.1 bit/s/Hz, extra CSI feedback is not worth enabling",
      "comparator": "causal",
      "interval": {"low": "$.gain_causal.ci95_low", "high": "$.gain_causal.ci95_high"},
      "oracle_statistic": "$.gain_oracle.value",
      "oracle_interval": {"low": "$.gain_oracle.ci95_low", "high": "$.gain_oracle.ci95_high"}
    },
    {
      "id": "different_decision", "kind": "engagement", "for_rule": "causal_gain",
      "comparator": "causal", "decision_key": "index",
      "statistic": "$.engagement.value", "comparison": ">=", "threshold": 0.05,
      "threshold_basis": "practical",
      "basis_note": "A decision changes on at least five percent of units to justify the extra sensing cost",
      "interval": {"low": "$.engagement.ci95_low", "high": "$.engagement.ci95_high"}
    },
    {"id": "effect_exists", "kind": "existence", "statistic": "$.gain_oracle.value",
     "comparison": ">", "threshold": 0,
     "interval": {"low": "$.gain_oracle.ci95_low", "high": "$.gain_oracle.ci95_high"}},
    {"id": "accuracy", "kind": "validation", "statistic": "$.error",
     "comparison": "<=", "threshold": 0.01},
    {"id": "error_bound", "kind": "bound", "statistic": "$.error",
     "comparison": "<=", "threshold": 1},
    {"id": "complete", "kind": "completeness", "statistic": "$.returned_fraction",
     "comparison": ">=", "threshold": 1}
  ],
  "combine": "all",
  "result_macro_paths": {
    "Rcausal": "$.gain_causal.value", "RcausalLow": "$.gain_causal.ci95_low",
    "RcausalHigh": "$.gain_causal.ci95_high", "Roracle": "$.gain_oracle.value",
    "RconfidenceLevel": "$.confidence_level"
  }
}
```

The v2 aggregator also outputs the confidence level in results.json, for example:

```json
{"confidence_level": 0.95}
```

This is an additional output field, not the complete results object. The
RconfidenceLevel binding above requires the results.tex generator to emit its
macro. In manuscript prose and captions, cite the confidence level through that
macro, never a typed literal such as 95 or 0.95. If presenting a percentage,
output and register a separate percent-valued statistic and macro; do not append
a percent sign to a fractional confidence_level.

This two-point block demonstrates the schema only; the scientific contract
still requires at least ten distinct experiments per curve and independent
seed-cluster 95% confidence intervals. All decisions used for engagement are
recorded per scheme in unit values; the aggregator computes the fraction of
units where the proposed decision differs from the registered comparator.

Every v2 rule has kind comparative, existence, validation, bound,
completeness, engagement or (analysis studies only) prediction. Design studies
register structural claims as kind: existence; kind: prediction is rejected.
Comparative rules require a schemes id as
comparator, a nonempty basis_note and threshold_basis skeleton, practical or
pilot. For skeleton, quote the skeleton's explicit number; for practical,
name the design decision the minimum effect changes. For pilot, also record
pilot: {"value": ..., "ci_low": ..., "ci_high": ..., "seeds": [...]} using a
nonempty subset of development_seeds; ci_low <= value <= ci_high and
threshold <= ci_high. These statements are research duties, not permission
to manufacture a threshold source.

Comparative, existence and engagement rules require interval.low/high JSON
paths. Aggregation writes finite endpoints enclosing the finite statistic.
The sign and interval determine effect_class: a resolvable expected-direction
effect is material if the comparison passes, otherwise small; an interval
containing zero is null; an entirely opposite-direction interval is adverse.
For < or <= rules the expected direction is negative. Other kinds use pass/fail.
The binary all/any overall stays unchanged. outcome_class selects the first
applicable class: incomplete (completeness fails), validation_failed (validation
or bound fails), not_engaged (engagement fails), material_true (overall true),
prediction_false (an analysis study's prediction fails; never a design outcome),
small_effect (a nonempty set of failed comparative rules is all small),
adverse (a failed comparative rule is adverse), otherwise null.

A design containing comparative rules requires the registered regime, exactly
one proposed scheme, at least one strongest_causal scheme, exactly one oracle
with information, and one shared tuning budget/grid on development seeds.
tuning.applies_to includes the proposed and every strongest_causal scheme.
Ablations name what they remove. Each comparative rule has a matching
engagement comparator and decision_key, a practical fraction floor, and an
interval; optional for_rule selects a particular comparative rule with that
comparator. An engagement interval is within [0, 1]. Regime parameters have a
definition, model basis, finite predicted crossover strictly inside the sweep,
and registered point ids. parameter_key reads point.parameters directly;
alternatively derived_from names finite input keys and the derived value is
recorded under point.parameters[parameter], not computed from an arbitrary
expression by the verifier. Point values lie in sweep and straddle crossover.
An unbounded parameter spans at least a decade with positive sweep.min.
For bounded parameters, feasible: {"min": ..., "max": ...} declares the entire
feasible interval covered by the sweep, or bounded_note explains the coverage.
Analysis retains its registered trends/crossovers and validation rules and is
exempt from the design-only regime, engagement, three-arm and tuning checks.

For comparative design rules, statistic names gain_causal (proposed minus the
strongest causal comparator); oracle_statistic names gain_oracle (oracle minus
that comparator). Both aggregates have confidence intervals. oracle_interval
provides explicit paths; if omitted, ci95_low/ci95_high siblings of the
oracle_statistic value are used. verdict() records oracle_value and its
effect_class, and a per-rule attribution: mechanism_null, mechanism_small or
mechanism_adverse when the oracle effect is null, small or adverse, respectively;
causal_gap if the oracle is material but the causal effect is small, null or
adverse (with gap = oracle minus causal); causal_material if both effects are
material. Every comparative rule with oracle_statistic has a non-null attribution.
The top-level attribution object maps rule ids to these labels; each causal_gap
rule retains its numeric gap.

Generate falsification_outcome with the same registered binary outcomes.
The controller writes the canonical v2 verdict including interpretive fields;
replay compares overall and each rule's id/outcome, not effect_class.
Never call a bound "genie" in manuscript prose: give its information set a
descriptive name.

## Registration diagnostics and structural predictions (v1.1.2)

Registration reports all independently checkable errors in one numbered list,
in document order, naming the top-level field, rule, scheme or regime parameter.
Unreadable structures are diagnosed and their dependent checks explicitly skipped.
The broker allows five rejected requests before stopping, and records their
messages and request hashes in ledger.json; fix the whole list on each retry.

Every v2 protocol requires runtime_design.max_development_unit_s: a finite
nonnegative number no greater than 40 seconds, measured on the slowest
development unit. This leaves headroom under the 120-second unit deadline.
The complete v2 protocol block above is validated verbatim by the test suite;
its illustrative timings and threshold justifications are not study evidence.

Only analysis protocols may register kind: prediction. Design protocols retain
kind: existence for structural claims, including its required interval.
A prediction rule in an analysis study tests a structural property of aggregates: trend, slope,
crossover, optimum, threshold, ordering or transfer. It has the usual id,
statistic, comparison and threshold. An estimated prediction also requires
interval.low/high; an exact, non-estimated result explicitly sets estimated:
false. Validation is reserved for analytical-versus-numerical accuracy and
model-consistency checks, not for a predicted structural finding. Every entry
in analysis_validation (or the preregistration analysis_results list) has its
own kind: validation max_error rule with its registered tolerance.
In analysis protocols, predictions, predicted_trends, predicted_crossovers,
predicted_optima and predicted_slopes are lists whose entries explicitly
identify a prediction rule: {"description": "...", "rule": "<rule id>"},
or the rule id alone. Free-text predictions without such links are rejected.
A prediction that does not hold is a finding, not an inaccuracy of the analysis.

## Unit and aggregation commands

```
python sim/evaluate_point.py --point p1 --seed 100
python sim/aggregate.py --units evaluation_units.json --output aggregated.json
```

One unit prints exactly one JSON object, with no logging on stdout:

```json
{"point": "p1", "seed": 100, "status": "ok", "values": {"error": 0.001}}
```

Failure labels are nonempty strings in status; failed units are retained with
their values. The entry point must accept both development and evaluation
seeds, run single-threaded without network and terminate in 120 seconds.
It must not edit any sim/ file. Progress logging belongs on stderr.

For protocol v2 under this contract, sim/run.py retains diagnostics on every
non-ok unit, outside values: elapsed_s is finite nonnegative elapsed seconds;
error is an object with nonempty type (exception class), nonempty message,
and stderr (the last at most 20 lines, an empty string if there was no stderr).
Truncate the entire UTF-8 JSON error object to at most 4096 bytes, retaining
the type and message and the tail of stderr. Do not replace the error by an
empty values object. E1 rejects missing or malformed diagnostics. This does
not change legacy v1 unit records or the scientific values used for replay.

```json
{"point": "p1", "seed": 100, "status": "execution_failure", "values": {}, "attempts": 1, "elapsed_s": 2.4, "error": {"type": "RuntimeError", "message": "solver did not return", "stderr": "solver: iteration limit"}}
```

A driver can use the following self-contained diagnostic helper (no change
to the evaluator's scientific values). Call it in the exception handler with
the caught exception, elapsed wall seconds and captured subprocess stderr.

```python
def failure_record(exc, elapsed_s, stderr=""):
    import json
    error = {"type": type(exc).__name__[:1000],
             "message": (str(exc) or type(exc).__name__)[:1000],
             "stderr": "\n".join(str(stderr).splitlines()[-20:])[-4096:]}
    while len(json.dumps(error, ensure_ascii=False).encode("utf-8")) > 4096:
        key = "stderr" if error["stderr"] else "message"
        error[key] = error[key][1:] if key == "stderr" else error[key][:-1]
    return {"error": error, "elapsed_s": elapsed_s}
```

For protocol v2, sim/run.py first attempts every registered unit, waits for
all workers and their subprocesses to finish, then re-executes only the units
whose subprocess time limit expired, once each, serially, with no other work
of the study running. Terminate the expired process group before retrying.
A second time-limit expiry is a non-return, retained in the same unit slot.
Do not retry solver non-returns or other failures that are not deadline expiries.
Every final evaluation unit carries attempts: 1 or 2; a retried unit also
carries first_attempt_elapsed_s (finite, nonnegative seconds). Use status:
"timeout" for a twice-expired unit. E1 rejects time-limit records without
attempts == 2. Successful retries keep their attempts/timing metadata, but
these metadata do not enter scientific values or replay value comparisons.
The orchestrator retries a timed-out v2 unit replay once serially, respecting
the total evidence budget; it does not retry failed solvers or aggregations.
Legacy v1 unit records and replay behavior remain unchanged. Verification
uses the copied contract version: older v1.1 receipts are not retroactively
required to contain v1.1.2 registration fields or attempts metadata.

The aggregation input is a JSON array of unit objects. The output is a JSON
object containing all aggregate statistics/parameters used in results.json,
but no evaluation_units, previous_evaluation or falsification_outcome. It may
read the registered protocol; it cannot read the claimed results.json, which
is removed from its clean replay tree. It must use unit values to aggregate.
Both commands execute in isolated temporary directories using the pinned
executor venv, not the harness venv. No host credentials or run directory are
visible. On unsupported hosts the verification fails closed.

## Results and redesign

results.json contains the aggregator's output fields plus registration_commit
(from the receipt), evaluation_units, and falsification_outcome:

```json
{
  "error": 0.001,
  "registration_commit": "<receipt commit_hash>",
  "evaluation_units": [{"point": "p1", "seed": 100, "status": "ok", "values": {"error": 0.001}},
                       {"point": "p1", "seed": 101, "status": "ok", "values": {"error": 0.001}}],
  "falsification_outcome": {
    "rules": [{"id": "accuracy", "statistic": "$.error", "comparison": "<=", "threshold": 0.01,
               "value": 0.001, "outcome": true}],
    "combine": "all", "overall": true
  },
  "previous_evaluation": []
}
```

For a redesign keep the preceding family's results.json intact until the new
registration request. After the preflight passes, the broker checkpoints that
preceding results.json before committing the new prerequisites/protocol. The
new evaluation seeds must be disjoint from all earlier development/evaluation
families. In the final results.json, previous_evaluation is an ordered array
with one object per preceding receipt: registration_commit and evaluation_units.
Earlier units must match their historical committed bytes/values, not rewritten
recollections. The new/current units remain under evaluation_units. Every
registration is replayed from its own tree.

For analysis, every analysis_validation entry's max_error has a registered
tolerance rule (< or <= with the entry's tolerance). For every successful
unit, values.analytical and values.monte_carlo are objects keyed by the
analysis_validation label. Aggregation derives the validation statistics from
these paired values. Include all labels and both numerical values.

For A2, protocol v2 registration requires window_convergence_plan: distinct
positive finite radii to compare and an equal-length positive realizations
array specifying the realizations at each radius. The minimal shape is:

```json
{"window_convergence_plan": {"radii": [10, 20], "realizations": [1000, 1000]}}
```

The A2 results.json field window_convergence has two accepted forms:
(a) a flat object with radii, realizations and estimates arrays of equal
length (at least two finite values; radii and realizations positive);
(b) a nonempty list of per-point objects, each naming point, radii (at least
two positive finite values), realizations (a positive count common to the
radii, or an equal-length positive array), and estimates (one numeric value
or {value: number} object per radius, or a mapping from scheme to per-radius
{value: number} objects). Named per-radius estimates may include an additional
full-sphere reference. Alternatively, a two-radius per-point object has
small and large estimates (numbers or {value: number}) and a difference
object containing value. Intervals and a pass flag may also be recorded.
Every per-point record covers the planned radii. E4 checks the record before
Phase B; the Phase B simulation_results gate repeats the syntactic check.
The following results fragment validates verbatim against the plan above:

```json
{"window_convergence": [{"point": "p1", "radii": [10, 20], "realizations": 1000, "small": 0.8, "large": 0.801, "difference": {"value": 0.001, "ci95_low": -0.002, "ci95_high": 0.004}}]}
```

## Controller-only products

verdict.json, evidence_report.md and ledger.json are orchestrator-owned.
E1–E5 run immediately after the Phase A results commit. Any verification
failure commits evidence_failed and stops without executor repair. Only an
operator can decide what follows. Once verified, results.json, unit records
and sim/ are hash-bound by the evidence gate. results.tex may change formatting,
but each macro must still report its registered, re-aggregated source value.
Writing forks inherit
and re-check the same evidence record; they cannot manufacture a new pass.
