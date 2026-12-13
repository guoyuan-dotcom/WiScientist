<!-- contract-version: 1.1.2 -->
# STYLE.md — read only at Phase B, with Phase A results in hand

For protocol v2 analysis studies only, a failed structural prediction is reported as the finding
(for example, "the predicted transfer does not occur"), never as an
inaccuracy of the analysis when analytical-versus-numerical validation holds.
Use the prediction_false classification without changing the binary verdict
or concealing any failed comparative rule. Design structural claims remain
kind: existence and never receive the prediction_false classification.

Write for a knowledgeable reader who has not participated in this project.
Use the verified literature and completed evidence to establish the paper's
value; do not assume that familiar terminology makes the argument clear.

## Contribution-first argument

The paper exists to communicate a useful contribution, not to display a completed
workflow or a catalogue of qualifications. Organize a short paper around one or
two advances that a reader can explain and reuse. Establish what was difficult
before, the decisive idea, what it enables, and why that consequence matters.
The abstract, contribution paragraph, main result discussion, and conclusion
must make this value unmistakable. Confidence comes from a specific supported
statement, not promotional adjectives or a demand to outperform everything.

## Think before rewriting

Write scratch/contribution_map.md before manuscript prose. For each advance,
record the reader's problem, established prior capability, our distinguishing
idea, exact theoretical or empirical evidence, useful consequence, and essential
scope. Map every section to an advance. Supporting mathematics, implementation,
and checks are parts of the argument, not additional contributions by default.
If the evidence supports a structural insight rather than superiority, make
that insight concrete and useful. Do not rename a routine observation as novelty.

<!-- paper-type: design -->
## Give comparisons a scientific role

Distinguish a directly comparable practical method, a mechanism ablation, an
expanded design architecture, and a proved performance bound. State the role
from the actual feasible set, information, resources, and implementation; an
unfavorable result is not a reason to relabel a comparator or exclude it.
Select comparisons by their relevance to the claim, not by whether we win.
A numerical gain must identify its comparator and metric. A claim of superiority
over comparable methods must survive the strongest relevant available comparison.
An ablation supports a mechanism claim, not a blanket state-of-the-art claim.

Do not make a method compete on optimal objective value with a design family
that contains it and then treat the expected ordering as the paper's failure.
Such a comparison can establish the value or cost of additional design freedom.
An implemented extension is not automatically an existing published algorithm
or a global bound. Equal performance is valuable when accompanied by a proved
or measured reduction in complexity, information, hardware, or another relevant
cost; never invent that reduction. Match physical budgets, decision-time
information, tuning effort, reliability requirements, and evaluation samples;
declare intentional design restrictions and optimize each comparator properly.

<!-- /paper-type -->
<!-- paper-type: analysis -->
## Give results and comparisons a scientific role

Say where each result is introduced whether it is exact, a bound or an approximation. Use "closed form" only for a finite combination of elementary functions, and call a special-function, integral or series expression what it is; "tractable" is not a claim of quality. A reference system with different hardware or information is interpreted as a tradeoff, not as a competitor to be beaten. A prior approximation is judged by its accuracy under the model it claims to describe. When a more realistic model changes a conclusion, the paper states the scope in which its insight holds.

<!-- /paper-type -->
## Put the contribution in the foreground

Open each contribution with what we establish or enable, explain the idea that
makes it possible, and give the supporting result at its actual strength.
Do not write a reviewer-response ledger or end every contribution with a list
of things the paper does not achieve. The abstract is a compact answer, the
Introduction makes that answer worth reading, and the conclusion tells the
reader what has been learned. They need not repeat every benchmark and caveat.

The prose explains the result, not an anticipated objection.

## Make the body earn the headline

Introduce the physical need before equations and the insight before an algorithm.
Before a proposition, state its purpose in declarative prose. Explain what each result lets the reader
decide. Results paragraphs lead with the important observation, quantify it on
the correct sample, and connect it to the design mechanism. Do not conflate a
gain over one sample set with reliability measured on another. Use natural
sentence-to-sentence reasoning, not an inventory of disconnected true facts.

After drafting, reread the entire paper as a colleague, without the checklist.
Could that reader name the advances, explain why the method helps, and find the
evidence? In scratch/reader_audit.md record the actual answer and the concrete
improvements to the argument. Follow the Claims principle in STYLE.md. Verify
separately that the confident wording has not changed the science. Passing
format, keyword, or build checks is not proof that the contribution is convincing.

## Reader-facing argument across the whole paper

Write for a researcher with the venue's general background, not a participant
in this project. Give the reader a physical picture, a reason to care, and a
continuous explanation of what is learned. Mathematical precision and readable
prose reinforce each other: explain the physical meaning of the mathematics
and use it to develop the argument. Follow the Claims principle in STYLE.md.

## State research problems in declarative prose

Use declarative sentences throughout the author-written manuscript, including
the abstract, main text, headings, captions and figure labels. Introduce the
research gap as a specific unresolved issue, the purpose of a design, or the
scope of the analysis. Use statements such as "This motivates the design of
...", "We therefore investigate ...", or "The following result characterizes
...", adapted to the actual argument. Direct or rhetorical questions and
question marks do not belong in this manuscript's prose.

Rewrite the sentence structure, not just its final punctuation. Preserve the
original uncertainty and claim strength: investigating a possibility does not
mean it has been established. The problem-to-solution progression remains;
its presentation is declarative. Questions may still guide internal planning
and scratch reader audits. Preserve the exact titles of cited works, including
their original punctuation; bibliography metadata is not our authored prose.
Check the rendered text as well as the source, including figure labels and
macro-generated text that a literal punctuation scan may not inspect.

## Decide what the paper is about

Build a short paper around one or two substantial contributions. Identify the
one sentence a reader should remember and the evidence that earns it. Use that
sentence to decide the function of every section. A routine derivation, solver,
implementation check, or favorable plot is not automatically another advance.
An important structural result need not be disguised as a numerical victory.

<!-- paper-type: design -->
Each section inherits a specific question and supplies something the next
section needs. The paper should move from the value of the system to a
consequential question, then to a formulation, a reasoned solution, and evidence.
Give each section a brief, content-specific opening, then fulfill that preview
through the technical development. Make the relationships visible in the prose.

<!-- /paper-type -->
<!-- paper-type: analysis -->
Each section inherits a specific question and supplies something the next section needs. The paper should move from the value of the system to a consequential performance question, then to the model and its metrics, the characterization and the insight it reveals, and its validation. Give each section a brief, content-specific opening, then fulfill that preview through the technical development. Make the relationships visible in the prose.

<!-- /paper-type -->
## Open each section with a short introduction

Every main-text section starts with an introductory paragraph immediately
after its section title and before its first subsection, equation or formal
result. Tell the reader what this section covers and how its main parts fit
together. For technical sections, usually one to three sentences are enough:
name the section's purpose, then outline the actual development in its order.
Connect that purpose to the preceding section when useful. This is a brief
orientation for the reader, not another contribution claim.

<!-- paper-type: design -->
Begin each technical section's opening with "In this section, we". For a model/formulation
section, for example: "In this section, we present the considered system model
and formulate the associated design problem. We first describe the signal
model and then introduce the performance metric and design constraints."
Adapt these contents and their order to what the section actually develops.
For a method section, preview the central solution idea and its main steps;
for a results section, identify the performance questions and comparisons.
Use familiar technical names, with detailed notation introduced afterwards.
<!-- /paper-type -->
<!-- paper-type: analysis -->
Begin each technical section's opening with "In this section, we". For a model/formulation
section, for example: "In this section, we present the considered system model and define the performance metrics. We first describe the signal model and then introduce the metrics that the next section characterizes."
Adapt these contents and their order to what the section actually develops.
For an analysis section, preview the key random quantities and the order of the results;
for a results section, identify the performance questions and comparisons.
Use familiar technical names, with detailed notation introduced afterwards.
<!-- /paper-type -->

<!-- paper-type: design -->
Apply the same orienting function to sections without subsections through
their first paragraph. The Introduction's existing background opening provides
its orientation while retaining the importance-first structure. The Conclusion's
single paragraph opens by identifying the work being concluded, then states
what was established. These sections do not need an extra meta-introduction.
In Simulation Results, put the short preview at the beginning of the existing
setup paragraph and continue directly into the setup within that same paragraph.
Introduce the benchmark schemes through the one licensed itemize list in the
Simulation Results program after the setup sentences. Follow that list with
one discussion paragraph per result figure. A brief section
introduction is required. The technical-section starter is fixed; the remainder
and sentence count follow the actual section. Abstract and References are not main-text sections for this rule.
<!-- /paper-type -->
<!-- paper-type: analysis -->
Apply the same orienting function to sections without subsections through
their first paragraph. The Introduction's existing background opening provides
its orientation while retaining the importance-first structure. The Conclusion's
single paragraph opens by identifying the work being concluded, then states
what was established. These sections do not need an extra meta-introduction.
In Numerical Results, put the short preview at the beginning of the setup paragraph and continue directly into the setup within that same paragraph. Introduce any reference systems through the one licensed itemize list of the Numerical Results program. Follow with one discussion paragraph per result figure. A brief section
introduction is required. The technical-section starter is fixed; the remainder
and sentence count follow the actual section. Abstract and References are not main-text sections for this rule.
<!-- /paper-type -->

During the reader pass, check the opening of every section: its location,
purpose, promised order and agreement with the content that follows. Preserve
this useful orientation when compressing; trim duplicated previews instead.

## Introduce the system before its notation

Explain who transmits, observes, and decides, what is known at each stage,
and which resources the designer controls. Describe the physical or decision
sequence before the detailed notation. Teach unfamiliar quantities when needed.
Do not expect terms such as local, operational, prospective, or causal to
replace a concrete explanation of what happens.

A consequential equation answers a question the prose has already raised.
Explain why the quantity is needed; write the equation; then interpret the
part of it that matters for the next step. Do not restate every algebraic term
in words.

For an optimization problem, first explain what should improve, what must
remain satisfactory, and why the variables interact. Afterwards identify the
specific obstacle and the insight used to remove it. A list of transformations
or method acronyms is not an explanation of the method.

## Make formal results earn their place

Theorem-like environments use IEEEtran's default style: declare them with \newtheorem only; never define or select a theorem style (\newtheoremstyle, \theoremstyle) and never load amsthm's styles. The rendered form is an italic heading with a colon ('Theorem 1:') followed by upright body text, as in IEEE Transactions.

Before any formal result, state the issue it resolves in declarative prose
and explain why the statement is needed now. A routine equivalence usually belongs in a derivation,
not in an independently advertised lemma. Reserve named statements for results
the reader needs to identify and reuse. Related boundary and local-behavior
results may be combined with their hypotheses clearly separated; never widen
one result by transferring assumptions from another.

After the statement and its appendix proof reference, translate the conclusion into a physical insight
or design decision and connect it to what follows. A useful chain is:
competing effects, precise question, formal answer, interpretation, consequence.
Do not manufacture a tradeoff where the evidence shows none. Complete proofs
and validity conditions remain intact; prose restructuring never substitutes
a suggestive explanation for a missing proof.

<!-- paper-type: analysis -->
In an analysis paper, Lemmas give the statistics of the key random quantities, Theorems give the metrics, and Corollaries give asymptotic forms, bounds or approximations. Each Theorem and Corollary is followed, after its proof reference, by a Remark numbered plainly ("Remark 1:") that states the insight: what the result shows about the system, which parameter governs it, and what it means for design.

<!-- /paper-type -->
Write the definitions first, in prose, each with its own numbered equation, and explain what each object measures. Then state the theorem with the claim only: a reader who has followed the definitions should be able to read the statement in one breath. Two displayed equations inside a statement are the most it should ever need; if more seem necessary, the definitions have not been written yet.

Place complete proofs of theorems, propositions and lemmas in labeled appendices
after the Conclusion and before References. Keep each formal statement and its
assumptions in the main text, preceded by its motivation and followed by its
physical interpretation or design implication. Immediately after the statement,
use a proof environment containing only the appendix reference:

```latex
\begin{proof}
See Appendix~\ref{app:result-proof} for the proof.
\end{proof}
```

Replace the example label with the corresponding appendix's actual label.
Use \appendices and a labeled \section for each proof appendix, naming the
theorem, proposition or lemma it proves through \ref. Every proof reference
must resolve to the corresponding complete proof in the same PDF, not to a
missing proof or an unprovided supplement. Moving a proof preserves its full
reasoning, assumptions, equations, equation labels and citations. Move rather
than duplicate the proof, and let LaTeX update numbering and cross-references.
In each appendix, start the derivation directly after the appendix heading as
ordinary paragraphs, without a proof environment or a repeated "Proof." lead-in.
The proof environment is used only for the main-text appendix reference.
Appendices count toward the existing 6--7-page total, including references.
In scratch/reader_audit.md, map each formal statement to its proof appendix
and check reference resolution and proof preservation after compilation.

For an algorithm, explain the key operation and why it helps before giving
the procedure. A small existing example or a figure can carry the explanation
through several steps. Differentiate the exact result, approximation, and
implemented stopping rule. Introduce each later component through the limitation
or need of the preceding one, rather than abruptly starting another technique.

## Let experiments answer the paper's question

For protocol v2, Results reports the comparative effect size and its registered
confidence interval, using verified macros for both endpoints. Match wording
to the verdict: material uses "materially"; small_effect uses "a small but
resolvable"; null uses "no measurable"; not_engaged uses "the mechanism did not
engage over the registered range". Never turn small or null into "outperforms"
or a qualitative advantage. An adverse comparison, incomplete evaluation, or
failed validation is stated plainly, without upgrading its evidence.

A false comparative conclusion interprets the per-rule attribution. For
causal_gap, state that the future-information variant gains the recorded
amount while the causal scheme falls short, so the shortfall is in causal
exploitation rather than in the mechanism. For mechanism_null, state that even
the future-information variant gains nothing measurable over the strongest
causal comparator; causal_material describes the supported causal gain. Use
the registered descriptive name for this information bound, never "genie" in
the manuscript. If attribution is null, give no unsupported mechanism diagnosis.


A results paragraph should tell the reader what comparison to examine,
what happens, why it happens, and what it means for the main claim. The
important interpretation should be easy to find among the supporting numbers.
Connect explanations to the actual model, proved structure, or measured
ablation; distinguish a plausible explanation from one established by evidence.

<!-- paper-type: design -->
Define baselines concretely and explain what information and design freedom
each has. Distinguish direct practical comparisons, mechanism ablations,
expanded architectures, and bounds, following the contribution-first program.
Keep the complete relevant evidence, including the strongest implemented
comparison that could change the claim. Assign secondary comparisons their
proper role rather than letting them displace the paper's demonstrated advance.
If a simpler method matches the proposed one, state the equality and explain
its implication without inventing an advantage. A bound and an
attained receiver result are different evidence. When a regime reverses a
ranking, identify the regime and explain the mechanism rather than hiding it.
<!-- /paper-type -->
<!-- paper-type: analysis -->
Define reference systems concretely and state what hardware, information and resources each has. Distinguish an exact result, a bound and an approximation, and judge a prior approximation by its accuracy. Keep the complete relevant evidence, including any regime where an approximation departs or a reference system is better. When a regime reverses a ranking or a trend, identify the regime and explain the mechanism rather than hiding it.
<!-- /paper-type -->

## Connect sentences and paragraphs naturally

Write authored manuscript prose without semicolons, including the Notations
paragraph, proofs, captions and table text. Give distinct assertions complete
sentences, carrying the established subject into the next point. Use "and"
for genuine coordination, or a causal or contrastive construction when that
is the relationship. Rebuild an overloaded sentence instead of mechanically
replacing its punctuation. Preserve mathematical punctuation, TeX spacing
commands such as \;, and the exact titles of cited works.

Carry familiar information into the next new point. Use stable subjects, clear
referents, and purposeful repetition of key terms. Use ordinary transitions
such as however, therefore, because, in contrast, in particular, first, and
to this end when they clarify the actual relationship. Do not ban familiar
connectives, insert one at every sentence, or use connector counts as a score.
If a premise is missing, write the premise. If two sentences are merely
adjacent topics, reorganize them.

Actively signal the relationship when it helps the reader follow the argument.
Choose the transition by its logical job across Abstract, Introduction, Model,
Method and Results:

- Addition: "Additionally" adds a related point; "Moreover" or "Furthermore"
  develops or strengthens the preceding argument.
- Consequence: "Hence", "Thus" or "Therefore" introduces a consequence that
  follows from an established premise, relation or result.
- Specification: "Specifically" makes a preceding general statement concrete;
  "In particular" highlights a relevant case or aspect. Use these idiomatic
  forms rather than "in specific".
- Contrast: "However", "Nevertheless" or "In contrast" identifies the actual
  limitation, change of direction or difference under discussion.
- Purpose or next step: "To this end", "Accordingly" or "With this model"
  connects the established need or setting to the action that follows.

Use the spelling "Additionally". Combine these signposts with shared subjects
and clear referents, varying sentence construction naturally. Their job is to
make the existing reasoning visible, not to supply a missing premise or imply
causality from mere sequence. In the reader pass, repair places where the
reader must guess the connection; retain an already-clear unmarked connection.

Vary sentence length. A string of short correct assertions can leave the reader
to do all the reasoning. Prefer concrete actors and verbs over chains of
abstract nouns. Explain what a design achieves before listing restrictions.
Review repeated sentence openings and predicates across each paragraph.
Vary the grammatical structure according to the scientific action or logical
relationship, not merely by substituting synonyms for a repeated verb.
State the demonstrated result with precise, direct verbs.
Compress repeated catalogs, summaries, and premature details before sacrificing
explanation. Do not use spacing or font tricks to compensate for weak editing.

## Perform a reader pass, not just a compliance pass

Read the entire paper in order. In scratch/reader_audit.md, give each section's
inherited question and takeaway; map the one or two contributions to the body;
identify each formal result's purpose, preceding motivation, and following
interpretation. Record concrete before/after passages from the Introduction,
model, method, and results, and inspect their sentence-to-sentence relations.
Use scratch/introduction_plan.md for the complete Introduction reverse outline.

Read again without the checklist: does this sound like a scientist explaining
a useful result to a colleague? A section can satisfy all its headings and
still fail that test. Mechanical checks establish preservation and build
integrity; they do not establish coherence, novelty, or publication readiness.

## Claims

State established results directly. Explain a problem's specific difficulty.
Foreground the one or two comparisons that matter. The paper argues for its
contribution: gains are claimed with definite verbs and attributed to their
mechanism, the way the field's strong papers do. State the demonstrated advance
in positive terms and explain why it matters.

<!-- paper-type: design -->
Scope statements, non-claims and evaluation bookkeeping belong to the research record (STATUS.md, ANALYSIS.md, results.json) and to reviewer responses, not to the manuscript. The manuscript states each assumption once, positively, at the point where it enables the model ('We assume the channel covariance R is known before port selection', 'The illuminator locations are fixed during each observation'). A sentence of the form 'X is not Y', 'without Y', 'rather than Y', 'is not simulated', 'no Y is performed, claimed or established' appears only when a reader would infer Y from the manuscript itself, and a list of what the paper does not do never appears. Evaluation protocol (trial counts, seeds, families, supplied or injected quantities, uniform draws) belongs in results.json and the research record, not in the manuscript. The Simulation Results setup states once how many independent realizations each plotted point averages.
<!-- /paper-type -->
<!-- paper-type: analysis -->
Scope statements, non-claims and evaluation bookkeeping belong to the research record (STATUS.md, ANALYSIS.md, results.json) and to reviewer responses, not to the manuscript. The manuscript states each assumption once, positively, at the point where it enables the model ('We assume the channel covariance R is known before port selection', 'The illuminator locations are fixed during each observation'). A sentence of the form 'X is not Y', 'without Y', 'rather than Y', 'is not simulated', 'no Y is performed, claimed or established' appears only when a reader would infer Y from the manuscript itself, and a list of what the paper does not do never appears. Evaluation protocol (trial counts, seeds, families, supplied or injected quantities, uniform draws) belongs in results.json and the research record, not in the manuscript. The Numerical Results setup states once how many independent realizations each plotted point averages.
<!-- /paper-type -->

The abstract and the contribution statement express the same main result,
foregrounding the decisive idea and its useful consequence. A numerical gain
names its metric and relevant comparator. Distinguish practical comparisons,
mechanism ablations, expanded architectures, and proved bounds. Structural or
explanatory results foreground the understanding they establish. A relaxation
used as a bound never replaces an implemented scheme in the comparison.
No sentence in the paper answers an anticipated reviewer or auditor
objection — a choice is stated and used, never defended.

## Title and names

The title is written last, from the reader's side of the page, and is
built only from vocabulary the reader already owns: every term in it is
established field usage, of the kind that appears in the titles and
abstracts of the cited literature. Nothing the paper itself introduces —
a defined quantity, a scheme name, a metric or constraint the paper
names — may appear in the title; those are defined inside the paper, not
announced outside it. The form is the field's own pattern — the design or
result, the system, and the distinguishing condition (as the exemplars
do: "... Policies for ... with ...", "...: Joint ... and ... Design", "...
via ..."), with "tradeoff", "design", "optimization", and "analysis" as
the licensed result nouns. Test: a knowledgeable reader must be able to
place the paper in a conference session from the title alone. Write three
candidates and keep the one that passes that test most plainly; never a
declarative sentence, never a metaphor.

Every scheme in the paper has a
short descriptive name, taught at first use and used identically in prose
and legends. A legend label is at most three words (for example "conditional risk", "power ranking", "future-pilot bound"); the full name and its information set are taught once in the benchmark list.
A scheme is never named by a bare common noun ("prediction",
"the rule"). No term appears in the abstract unless it is standard in the
field or defined where it appears.

## Introduction — importance, gap, and contribution

Write for a wireless-communications researcher who is new to this particular
topic. The Introduction teaches the setting and its research landscape before
presenting our answer. Its organizing subjects are the research technologies,
their useful capabilities and their unresolved connection; mathematical tools
support that answer later in the paper.

### Inputs and preparation

Read the research question, completed evidence, and relevant primary-source
passages from the verified literature. Do not change scientific content to repair the writing.
If an essential input is absent, do not invent a gap, citation, result, or completed
contribution. Distinguish the scope of previous work from a defect in it.

Prepare scratch/introduction_plan.md before prose. Identify the broad field,
the two principal technology strands and why they meet in this problem.
A third strand is introduced only when the paper genuinely rests on it, and
then receives its own literature paragraph before the joint gap.
A technology is a system capability or operating mechanism; an eigendecomposition,
relaxation or likelihood calculation is a mathematical tool used to study it.
Choose the two strands from the actual paper, not a fixed pair of buzzwords.
Map one or two substantial advances to body evidence. Then write
the question each paragraph inherits, its answer, and the next question that
answer creates.

### Paragraph 1: the field's importance, then the specific setting

The first sentence is a deliberate piece of writing: make it polished,
engaging and memorable (fancy), with a confident rhythm and a clear sense of
the field's importance. Preserve this broad-field entry rather than replacing
it with a bare problem definition. The paper's own contributions are developed
in the later contribution paragraph. Write three opening candidates in
scratch/opening_candidates.md, develop each in its complete first paragraph,
and keep the one that best combines force, natural progression and supported
significance. Use the approved STORY's actual field and source context, not a
stock grand claim pasted into every paper. Record the candidates and selection.

Give a complete background paragraph. Start with the larger role the field
plays in future wireless systems: the useful service or capability that makes
it worth studying. For a 6G-relevant problem, explain its connection to future
wireless networks using verified literature or an authoritative framework.
Make the importance tangible through the need it serves, rather than merely
calling it important. Use a confident, polished opening with a meaningful
subject and an informative verb.

Move progressively from the wider vision to the research technology, explain
what that technology brings, and then introduce the particular operating mode
or partner technology relevant here. End with the broad technical challenge
that makes the following literature necessary. Give the reader time to
understand this setting before introducing the paper's own solution.

For sentence variety, let capabilities, requirements, mechanisms and
consequences serve as subjects, with verbs such as integrates, supports,
requires, extends and links when accurate. Read the sequence aloud and repair
repetitive subject-can-verb constructions by stating the actual relationship.
A legitimate use of can remains legitimate; variety is a writing decision,
not a banned-word or connector-count test. A polished opening earns its force
from precise significance and a clear progression, not inflated adjectives.

### Paragraph 2: the first technology and its literature

Introduce the first key technology in a topic sentence that connects to the
background. Explain the capability the reader needs to understand, then
develop its research progress through relevant verified works, typically
six to ten per strand drawn from the library, so that the reader sees the
strand's progression rather than a sample. Group those works by what they
accomplish and how their capabilities relate. Give each
selected study enough explanation for the reader to know what was achieved;
connect the studies into a progression rather than a bibliography recital.

Close by synthesizing the remaining question or scope boundary relevant to
our problem. State what the cited work establishes first, and make the
remaining question specific to the present setting. A prior paper need not
be defective for its scope to leave room for a different research question.
Use that boundary to lead naturally to the second technology.
Express this boundary and the joint gap below in declarative sentences,
stating the unresolved design need rather than asking the reader a question.

### Paragraph 3: the second technology and the joint gap

Explain why the second technology matters to the capability just discussed.
Introduce its physical operation in accessible field language and review the
approaches that address it. Organize evidence around systems and mechanisms:
what they enable, which part of the problem they address, and what the reader
learns from their comparison. Use the relevant primary studies, including
the nearest capability, and credit their actual achievements.

Before closing the gap, bring the nearest work into an explicit comparison
in one or two sentences: its task, the information it uses, its performance
measure and its result, and the particular question it leaves for this paper.
A reviewer will ask how this paper differs from that work; answer it here.

Before drafting Paragraph 3, write in scratch/introduction_plan.md the one or two nearest works with their task, the information they use, their measure and result, and the question they leave. Paragraph 3 closes with that comparison in two or three sentences, so that the gap follows from it. The literature that supports the two strands is six to ten works each; when the library holds fewer verified works, search for more before writing rather than narrowing the literature.

Bring the two literature strands together at the end. Identify the particular
operational question left by their intersection, why answering it matters,
and what would change if it were answered. This closing gap should make the
next paragraph's proposed contribution feel necessary. A research gap follows
from the verified capabilities and scopes, not from a claim that nobody has
ever combined two topic names.

The background and both literature paragraphs stay at technology and physical
mechanism level. Place formal rank conditions, subspace constructions,
likelihood derivations and solver catalogs in the relevant body sections.
Preserve attribution there when moving a mathematical discussion out of the
Introduction. A brief method idea belongs in the contribution paragraph,
where its purpose has become clear.

### Paragraph 4: one connected contribution paragraph

<!-- paper-type: design -->
The contribution paragraph quotes at most two numbers — the headline advance
and its price. The following ordering also applies to the contribution paragraph.
The abstract first states the proposed scheme's demonstrated benefit with its number, then its price. A comparator's advantage is stated afterwards in words, never before the proposed benefit.
<!-- /paper-type -->
<!-- paper-type: analysis -->
The contribution paragraph states what is characterized, the analytical idea that makes the characterization possible, and the insight it reveals. It quotes at most two numbers.
<!-- /paper-type -->
Secondary comparisons are named without numbers or omitted on
both sides. The Conclusion follows the Conclusion program.

Highlight the strongest supported result. Write the contributions as one
continuous paragraph. Start by answering the gap just established:
"Motivated by the above discussion, ..." or a natural equivalent followed
immediately by what this work studies, establishes or proposes. The bridge
must refer to the actual preceding question, not operate as a decorative lead.

<!-- paper-type: design -->
For a short paper, normally develop one or two substantial contributions.
Explain our problem-specific response, the key idea that distinguishes it,
and the useful analytical or operational consequence. Briefly name a
mathematical tool only where it clarifies how the proposed method works.
Let the paragraph flow from problem to idea to achievement, with explicit
logical connections; supporting derivations remain parts of that argument.
<!-- /paper-type -->
<!-- paper-type: analysis -->
For a short paper, normally develop one or two substantial contributions.
Explain our problem-specific response, the key idea that distinguishes it,
and the useful analytical or operational consequence. Briefly name a
mathematical tool only where it clarifies how the analysis works.
Let the paragraph flow from problem to idea to achievement, with explicit
logical connections; supporting derivations remain parts of that argument.
<!-- /paper-type -->

If it is a structural law, a characterization, or a counterexample, foreground
the useful understanding or design choice it enables. End on the strongest
supported benefit. For a measured gain, identify the improved quantity,
relevant implemented comparator, using
verified macros for numerical results. For a structural result, state the
established consequence. A universal superiority claim still needs the
strongest relevant comparison; do not invent a compensating advantage.

Give the same scientific message as the abstract, with more explanation of
why it answers the literature gap and how its idea works. Write fresh prose
rather than copying the abstract's sentences. State the demonstrated gains
directly and explain their mechanism. Follow the Claims principle in STYLE.md.
Use scratch/contribution_map.md to align the claims
across the abstract, Introduction, body and conclusion.

### Final paragraph: Notations

After the contribution paragraph, close the Introduction with one compact
paragraph headed \textit{Notations:}, immediately before System Model.
The four argumentative paragraphs still develop the background, two technology
literatures and our contribution; this final paragraph gives the reader the
mathematical reading conventions needed for the body.

Select notation from the finished manuscript. Explain the recurring conventions
in a natural order: the letter styles and number spaces actually used, matrix
operations, norms and set operations, then probability distributions when
relevant. Define each operator with its operand and meaning. Match the body's
exact symbols, capitalization and typography. State and apply the global
convention: black bold uppercase matrices, black bold lowercase vectors, and
unbold scalars, following the Mathematical typography program. Choose other
conventions from those used in the body, keeping the paragraph useful and compact.

Introduce system-specific variables, dimensions, physical meanings and design
parameters where the model first uses them. This paragraph is a reading aid,
not a second system model or a catalog of every symbol. Before delivery, check
each stated convention against its actual use and confirm that the paragraph
remains the last part of the Introduction.

### Literature voice and citation placement

Use citation-led IEEE prose: "The authors in [n] ...", "The work in [n] ...",
or "The approach in [n] ...", implemented with the manuscript's citation
commands. Refer to the study, approach or achieved capability rather than
narrating author surnames. Vary these forms and their sentence subjects so
that attribution is clear without every sentence starting identically.

Place each citation beside the specific achievement it supports. Related
works may share a sentence when they support the same point; distinct
capabilities deserve their own explanation. Use accurate verbs such as
developed, demonstrated, characterized and evaluated. Verify both the
positive attribution and any claimed limitation against primary text.

### Coherence and reader pass

Use four argumentative paragraphs followed by one Notations paragraph:
background; first technology literature; second technology literature and
joint gap; one contribution paragraph; then mathematical reading conventions.
This is the requested editorial
architecture, not proof of writing quality. Allocate enough space to explain
the literature rather than squeezing it to fit a sentence or word quota.

Keep a recognizable subject across adjacent sentences. Start with what the
reader has just learned, add the next useful point, and explain its consequence.
In scratch/introduction_plan.md, inspect every adjacent
sentence pair: identify its relation and its shared concept.
If the relation requires an unstated premise, supply that premise or reorder
the sentences. An unexplained jump cannot be repaired by adding Furthermore.

Ordinary IEEE transitions, including "first", "second",
and "in this paper", are welcome. Use however for a real contrast, therefore
for a consequence, and specifically for an elaboration; do not
require one at every sentence, or treat connector counts as quality.
A connective exposes a relationship; it cannot manufacture causality.
When shortening, remove duplicated summaries and premature implementation detail
before cutting the reasons that connect its sentences.

Read the opening and contribution together, then reverse-outline all four
paragraphs: field value, first capability, second capability and joint gap,
our response and benefit. Check that a neighboring-field reader understands
the technology before meeting the tools, that the literature teaches rather
than lists, that the nearest work has been compared explicitly, and that the
contribution answers the same question it inherits.
Record exact source-to-claim and contribution-to-evidence pointers.

Compilation and contract checks are necessary but do not establish
coherence or reader interest. Readability judgments require reading the text, not keyword counts.
Deliver the prose in the manuscript and
keep the plan, evidence map, source checks, and editorial commentary
outside it. A fluent draft with an unsupported contribution is not finished.

## Structure

Floats: every figure and table is single-column and uses \begin{figure}[!t] or \begin{table}[!t] for top placement. Place the complete float in the source immediately after the paragraph that first refers to it. Use one panel per figure. A two-panel comparison becomes two single-column figures, within the result-figure limit, never a stacked or double-column figure*.

References: use BibTeX only, with refs.bib, \bibliographystyle{IEEEtran}, \bibliography{refs} and \cite{key} citations. Never write thebibliography by hand or type a reference number into manuscript prose.

When a work has a journal version, cite the journal version, not its conference or preprint version; the reference record names the journal version's publisher page.

Reference verification receipts must be written to
research/reference_verification.json as an object keyed by the BibTeX key.
Other files (including phase_b_references.json) do not activate gate exceptions.
For a published continuous-volume journal without issue numbering, retain the
journal citation and its actual volume/pages; omit the BibTeX number field.
Record issue_numbering: false (a JSON boolean), publication_status: "published",
the exact publisher title including diacritics, checked_on in YYYY-MM-DD form,
publisher_url pointing to the journal article's publisher page, and a sources
list containing that exact publisher_url. The record may also pin
venue_abbreviation. Verify the page; never infer absent issue numbering from a
failed search. This is not early access. Do not invent an issue or substitute a
conference/preprint version to bypass a missing-number finding.

Preprint and early-access citations require explicit publication-status receipts.
For a preprint with no published version found, use
@misc{key, author={...}, title={...}, howpublished={Preprint}, year={YYYY}}
in refs.bib, with no venue; the existing prohibitions on DOI, URL and arXiv
identifiers still apply. In research/reference_verification.json, the entry
keyed by key must contain title as a string matching the exact bibliographic
title, checked_on in YYYY-MM-DD form, and sources as a non-empty list of
HTTP(S) strings including the repository abstract page. It must also contain
publication_status: "preprint_only", published_version_found: false (a JSON
boolean), and searches as a non-empty list of non-empty strings. Each search
string states where and on what date the exact title was searched for a
published version, the exact-title query, and the result; verify those searches
before recording that no published version was found. For early access, use
the journal citation with author, title, abbreviated journal, year and
note={early access}, without assigned volume, number or pages. Its receipt
requires the same matching title, checked_on and non-empty HTTP(S) sources,
publication_status: "early_access", and publisher_acceptance_url as a string
pointing to the publisher acceptance page and appearing verbatim in sources;
it must not be an arXiv, bioRxiv or medRxiv link. A receipt marked
publication_status: "published" requires citing the published version instead
of a preprint or an early-access form. These are source-verification duties,
not permission to infer publication status from a failed search.

<!-- paper-type: design -->
Cite adopted models, established methods and published benchmark schemes at the point where they are used, so the reader can distinguish existing foundations from this paper's own assumptions, derivations and designs. In System Model, identify the source of an adopted signal, channel or statistical model when introducing it. In the design section, attribute borrowed algorithms, detectors and theoretical results beside the step that uses them. In Simulation Results, cite a published benchmark in its list item and a borrowed parameter or standard where it is introduced, describing any adaptation accurately. A comparison defined in this paper, an ablation or a bound uses its own definition or an internal equation reference, not an unrelated external citation. An Introduction citation does not replace technical attribution at the point of use. Support original results with this paper's derivation and evidence. The Conclusion summarizes those results and normally adds no citations. Choose citations by the content they support, not a per-section quota. Before finalizing, record the adopted content, supporting source passage and manuscript location in scratch/citation_audit.md, distinguishing a source's actual method from our adaptation.
<!-- /paper-type -->
<!-- paper-type: analysis -->
Cite adopted models, established methods and published reference systems and analytical approximations at the point where they are used, so the reader can distinguish existing foundations from this paper's own assumptions, derivations. In System Model, identify the source of an adopted signal, channel or statistical model when introducing it. In the analysis section, attribute borrowed analytical methods and theoretical results beside the step that uses them. In Numerical Results, cite each published reference system where it is introduced and a borrowed parameter or standard where it is introduced, describing any adaptation accurately. A comparison defined in this paper, an ablation or a bound uses its own definition or an internal equation reference, not an unrelated external citation. An Introduction citation does not replace technical attribution at the point of use. Support original results with this paper's derivation and evidence. The Conclusion summarizes those results and normally adds no citations. Choose citations by the content they support, not a per-section quota. Before finalizing, record the adopted content, supporting source passage and manuscript location in scratch/citation_audit.md, distinguishing a source's actual method from our adaptation.
<!-- /paper-type -->

Cross-references: write figures as Fig.~\ref{fig:label}, tables as Table~\ref{tab:label}, sections as Section~\ref{sec:label}, and equations as \eqref{eq:label}. Add a \label to every section and subsection. Use Fig., never Figure, in figure references. Let LaTeX resolve every cross-reference, never hard-code a number such as Section III or Fig. 2.

<!-- paper-type: design -->
Sections: Introduction; System Model and Problem Formulation; a section named after the proposed design, in the field's own vocabulary (for example 'Observation-Budgeted Port Selection Design' or 'Illuminator Placement for Elevation Observability'), never a generic label such as Method, Analysis or Proposed Solution; Simulation Results; Conclusion. The design section contains the proposed scheme, its analysis, its algorithm, the receiver or detector processing it relies on, and its complexity. Benchmark schemes follow the itemized-list program in Simulation Results. Subsection titles name technical content, not argumentative roles.

<!-- /paper-type -->
<!-- paper-type: analysis -->
Sections: Introduction; System Model, which ends by defining each performance metric as a numbered equation; a section named after the analyzed quantity in the field's own vocabulary (for example 'Outage Probability and Diversity Analysis' or 'Coverage and Rate Analysis'), never a bare 'Analysis' or 'Performance Analysis'; Numerical Results; Conclusion. The analysis section develops lemmas, theorems, corollaries and remarks as in the formal-results program. Reference systems follow the Numerical Results program. Subsection titles name technical content, not argumentative roles. For A2, the first figure may show one realization of the network model instead of a system schematic.

<!-- /paper-type -->
Present contributions as specified
in the Introduction program: one connected contribution paragraph after the
background and two technology-literature paragraphs.
Use connected prose for the main explanation. No result tables. Open each
section with the short introductory paragraph specified in the whole-paper
program: purpose and content order before the first subsection or equation.
"In this section, we ..." is welcome; a specific preview guides the reader.
Every lemma and
proposition needs a motivation before it and an interpretation afterwards.
Through the middle of a development, explain why the next step is useful,
so the reader can follow the reasoning. A paper is never a manual: a
sequence of operations with no reasons ("Define X. Substituting yields Y.
Algorithm 1 summarizes.") is a defect even when every operation is
correct. Results are numbered plainly ("Lemma 1:"), no parenthetical
titles. A simple system schematic is the first figure, referenced as `Fig.~\ref{fig:system}`. Acronyms:
expand at first use in the abstract and again at first use in the body,
short form thereafter, following the complete Abbreviations program below.
Conclusion: one paragraph of about eight to ten sentences, past tense, in this order. Open with 'This paper investigated/studied ...' naming the system and the practical challenge addressed. State what was proposed or established and the key idea that made it possible ('A ... was developed to ...', 'By exploiting ..., ...'). Then give the findings as separate sentences, each stating in words what was learned about the system, why it happens, and what it means for design ('Numerical results demonstrated that ...', 'The results also revealed that ...', 'Additionally, it was shown that ...'). Findings are trends, mechanisms and design implications, not values. The whole conclusion quotes at most two numbers: the headline advance and, optionally, its price; state the operating condition in words where possible. When the headline is a structural result, the conclusion may quote no number. Comparator values are not restated. End on the strongest supported takeaway, 'highlighting ...'. No new claims, no evaluation-protocol wording, no list of what was not done, no future-work sentence unless a specific extension follows from a result. The conclusion says the same thing as the abstract and the contribution paragraph, in fresh sentences.

<!-- paper-type: design -->
Benchmark schemes follow the itemized-list program in Simulation Results. Plotted quantities are named in words and refer to the body equation that defines the underlying quantity. The setup states once how many independent realizations each plotted point averages. Estimators, interval methods, calibration and tuning records, statistical uncertainty and sample accounting belong in results.json and the research record, not in the manuscript.

<!-- /paper-type -->
<!-- paper-type: analysis -->
Reference systems follow the Numerical Results program. Plotted quantities are named in words and refer to the body equation that defines the underlying quantity. The setup states once how many independent realizations each plotted point averages. Estimators, interval methods, calibration and tuning records, statistical uncertainty and sample accounting belong in results.json and the research record, not in the manuscript.

<!-- /paper-type -->
## Mathematical typography — semantic roles throughout the paper

Use black bold uppercase letters for matrices, for example \mathbf{R},
\mathbf{U}, and \mathbf{W}, and black bold lowercase letters for vectors,
for example \mathbf{y}, \mathbf{a}, and \mathbf{w}. Use bold Greek letters
when the corresponding vector or matrix requires a Greek symbol. Scalars,
dimensions, indices and scalar-valued functions remain ordinary math italic;
sets retain their distinct calligraphic notation. The identity matrix is
\mathbf{I}; a scalar information measure called I remains unbold.

Create scratch/notation_map.md before changing symbols: entity, mathematical
type and dimensions, original symbol, final typesetting, and exceptions where
the same base letter labels something else. Apply the map across definitions,
inline math, displays, proofs, optimization variables, captions and tables.
Retain transpose/Hermitian operators as operators, not bold matrix letters.
Subscripts that are labels or indices do not acquire vector/matrix status.
Use the scientific type, never a blanket search-and-replace of capital letters.

Treat this as typography, not algebra. Keep every operator, argument, index,
dimension, domain, normalization and result unchanged. A change from a decorated
operator symbol to a matrix letter needs an explicit one-to-one map and a
whole-paper consistency check. Explain the actual boldface convention in the
Introduction's final Notations paragraph. Compare the formulas after removing
only the declared typography changes, then inspect their rendered appearance.

## Abbreviations — two independent reading scopes

Treat the abstract and the main text as two independent reading scopes.
At the first occurrence in each scope, write the full term followed immediately
by its abbreviation in parentheses, for example, "orthogonal frequency-division
multiplexing (OFDM)". Thereafter, use the abbreviation consistently in that
scope. The main-text scope starts with Introduction and continues through the
conclusion; a new section does not restart the definition. A definition in the
abstract, title, or keywords does not define an abbreviation for the main text.

Use the same expansion and spelling in both scopes. Introduce the plural
naturally, such as "confidence intervals (CIs)", and use the singular or plural
abbreviation as grammar requires afterwards. If a term is used only once,
writing it in full without introducing an abbreviation is often clearer.
Units, mathematical symbols, proper names and reference metadata are not
automatically prose abbreviations; assess their actual role.

Before delivery, record a short abbreviation map in scratch/acronym_audit.md:
term, full form, first abstract use, first main-text use, and any repeated
expansion repaired. Read the rendered manuscript in order as well as the
source. Check captions and tables for consistent use, and retain the same
definitions when later sections are edited. Mechanical detection of familiar
abbreviations is a backstop, not a complete linguistic inventory.

## System Model — physical story and equations

<!-- paper-type: design -->
The model and design sections argue from the model: they explain what the design does and why, and give complexity and dimension counts. What was observed in the experiment—which scheme did better, by how much, in which case—is told once, in Simulation Results, next to the figure that shows it; the abstract, contribution paragraph and conclusion repeat only the headline. When a measured observation seems needed to motivate a design step, write the mechanism instead and let the figure paragraph confirm it.
<!-- /paper-type -->
<!-- paper-type: analysis -->
The model and analysis sections argue from the model: they state each result, its class and form, what it shows, and the conditions under which it holds. What was observed in the numerical evaluation (where an approximation departs, how a reference system compares, in which regime) is told once, in Numerical Results, next to the figure that shows it; the abstract, contribution paragraph and conclusion repeat only the headline insight. When a numerical observation seems needed to motivate an analytical step, write the mechanism instead and let the figure paragraph confirm it.
<!-- /paper-type -->

Write the System Model as a connected explanation of how the considered
system works and why its mathematical description is needed for our problem.
Preserve the scientific model, its assumptions, information timing, distributions,
normalizations and feasible set. Better wording does not authorize new science.

### Build the physical and logical sequence

<!-- paper-type: design -->
Place the short section-introduction paragraph before the first subsection:
begin with "In this section, we provide the details of the considered system model."
Follow with "Then, we formulate ..." and name the actual design problem, its
objective and its central operational constraint. This order orients the reader:
first the system model, then the optimization problem derived from it.
Start the substantive model with "We consider"
and establish the actual scenario before the first equation: the kind of
system, participating devices and targets, and their immediate roles. Explain
who sends what and who receives which components. Give this scene room to
become intelligible before advancing to processing and design decisions.
Distinguish the roles of all participating entities and explain the physical
setting before parameterizing it.
<!-- /paper-type -->
<!-- paper-type: analysis -->
Place the short section-introduction paragraph before the first subsection:
begin with "In this section, we provide the details of the considered system model."
Follow with "Then, we define ..." and name the performance metrics the next section characterizes. This order orients the reader: first the system model, then the metrics derived from it.
Start the substantive model with "We consider"
and establish the actual scenario before the first equation: the kind of
system, participating devices and targets, and their immediate roles. Explain
who sends what and who receives which components. Give this scene room to
become intelligible before advancing to processing and design decisions.
Distinguish the roles of all participating entities and explain the physical
setting before parameterizing it.
<!-- /paper-type -->

Develop the operating sequence incrementally. After explaining the observation,
introduce the processing that acts on it, the consequence that motivates a
design, and then the decision or interface to optimize. Give each stage its
physical reason before its matrix representation. The opening paragraph sets
the scene, rather than compressing the complete processing chain into a list.

Only after this physical picture introduce the dimensions and indices
needed to understand the next relation. Move from the physical observation to
its signal and interference components, then to the available information and
the performance quantity or design constraint that the paper will use.
Choose the order that makes each quantity understandable before it is needed.

Before drafting, write scratch/model_narrative_plan.md: for each paragraph,
state what the reader already knows, the single new point it establishes, and
the exact need or object inherited by the next paragraph. Draft from this
argument rather than inserting missing facts into an existing sentence list.
For every adjacent sentence, identify what it takes from its predecessor and
what it adds. Reorder a jump in subject before adding a transition word.

Organize this chain into a few substantial paragraphs with clear jobs.
Keep a signal relation, its necessary definitions and its interpretation
together. A displayed equation is part of that paragraph, not a reason to
start a new paragraph. Start a new paragraph when the physical role, information
stage or modeling question changes. Merge fragments about the same question;
retain a paragraph break when it helps the reader distinguish two different
steps. Paragraph count is an editorial decision, not a quota.

<!-- paper-type: design -->
Choose short subsection headings that name the physical model, the modeled
operation or the problem formulation. Use familiar field terms that describe
what the subsection develops. Explain an operation's consequences in its
paragraphs, keeping the heading focused on the operation itself. Read the
headings in sequence to check that they lead from the signal model through
the relevant processing to Problem Formulation.
<!-- /paper-type -->
<!-- paper-type: analysis -->
Choose short subsection headings that name the physical model, the modeled
operation or the problem formulation. Use familiar field terms that describe
what the subsection develops. Explain an operation's consequences in its
paragraphs, keeping the heading focused on the operation itself. Read the
headings in sequence to check that they lead from the signal model through
the relevant processing to the definition of the performance metrics.
<!-- /paper-type -->

### Introduce, display, explain, connect

Before a displayed expression, name the physical quantity or relationship and
explain what the expression describes. The lead-in must name what that very
display defines, not a later object that uses it. Use ordinary IEEE sentence patterns
such as "Accordingly, the received signal is given by", "The corresponding
covariance matrix is given by", or "The performance metric is expressed as".
Choose a natural variant appropriate to the actual reasoning; the phrase
"is given by" is welcome, not a token to insert mechanically before everything.

Vary sentence architecture with the relation being explained. A physical
observation is modeled, a performance measure is defined or evaluated, and a
consequence follows from a stated premise. Let those roles determine the
subject, main clause and equation lead-in. Read adjacent lead-ins together:
repeated "X gives Y" scaffolding calls for a sentence-level rewrite, not a
rotation through "gives", "yields" and "produces". Familiar forms such as
"is given by" remain useful when they fit the role. Keep natural variety
without a verb blacklist or a required frequency for any phrase.

Treat the expression as part of the sentence. When definitions follow, end the
display with a comma and continue with lowercase "where", defining the new
symbols, dimensions and physical meanings needed at that point. If all symbols
are already defined, finish the sentence appropriately and explain the relation's
consequence instead of repeating the definitions. Use "with" when it fits the
grammar. Never invent a where-clause merely to satisfy a pattern.

For adjacent sentences, make the relation explicit: an observation, elaboration,
consequence, assumption, contrast, or next operational stage. "Accordingly",
"specifically", "therefore" and "in contrast" help when that relationship exists.
Keep the same physical subject in view while adding information. Explain a
missing premise rather than trying to repair a jump with a connective alone.

### Give each displayed line one mathematical job

Put one mathematical statement on each displayed line. Give distinct
definitions or constraints their own lines or introduce the minor definitions
in the surrounding prose. A chain of equalities is one relation, not several
independent definitions. A long single expression
may continue across lines, with a continuation operator, without becoming
several unrelated formulas.

Use \begin{equation}...\end{equation} for important standalone relations
that the argument or later sections refer to.

Every displayed relation has its own equation number and its own lead-in: 'The conditioning matrix is given by', display, 'where ...'. A number covers one relation, which may be a chain of equalities or one long expression continued over lines with aligned. Two relations share a display only when they are genuinely parallel and are introduced together, 'A and B are given by', in an align environment with a label on each row, and the text refers to them as (n) and (m), respectively. A group of inequalities that form one chain is written as one relation. Bundling several definitions under one number to save space is not allowed.

Apply this numbering and introduction rule in every section of the paper.
Typeset each optimization problem in a subequations environment containing align: place a parent label immediately after \begin{subequations} for the whole problem, and put the objective and each constraint on separate rows with their own labels. The rows share one main number with lettered subnumbers, for example (7a), (7b) and (7c), rather than consuming unrelated equation numbers. Introduce the optimization problem as one object and explain its constraints after the display. Use \eqref with the parent label for the whole problem and with the row labels for the objective or individual constraints. Let LaTeX number subsequent equations automatically.

An optimization problem is one display; prose never separates its objective from its constraints or its constraints from each other.

Use $...$ in prose for short auxiliary definitions, index
ranges or unreferenced relations when the sentence remains readable.
The distinction is scientific importance and later use, not formula length
alone. Keep every necessary equation label and cross-reference valid.

Review the rendered formulas, not just source newlines: a newline in TeX does
not necessarily create a new displayed row. Index limits, matrix entries and
a cases definition are parts of one mathematical statement, not independent
equations to be split blindly. Preserve all operators, signs, subscripts,
domains and assumptions when reflowing formulas.

<!-- paper-type: design -->
### Make the optimization problem the destination

When optimization is central, state its purpose in the section's opening:
name the practical design aim and preview the model that leads to it. Develop
the technical objective and constraints after their physical objects have been
introduced, rather than front-loading an inventory of optimization terminology.
Give the core problem a clearly named Problem Formulation subsection. Build
one complete problem, not a display whose meaning must be inferred later.

Immediately before it, explain what the designer chooses and what is fixed.
Define each decision variable's dimensions and domain, the decision time and
available information, and distinguish a prescribed budget from an optimized
variable. Derive or interpret the objective from the preceding model: what is
measured, how it is normalized or averaged, and why that quantity serves the
operational aim. State the design goal in an explicit sentence before displaying
the objective and each constraint on separate rows. A problem label such as
(P1) may make the central formulation easier to refer to.

Introduce mathematical operators locally when they carry the design meaning.
For a rank or kernel constraint, define rank as the dimension of a matrix's
column space (equivalently, its number of independent rows), and kernel as the
set of input vectors mapped to zero. Explain which physical degrees of freedom
or discarded input directions these describe in this particular system.
The Notations paragraph supports these explanations; it does not replace them.

After the display, interpret each constraint separately, including the direction
of any set inclusion. Connect it to the resource, recovery, feasibility or
information requirement it enforces. State the actual mathematical obstacle
and how the next section exploits its structure. Name the optimized quantity
and explain why it serves the design aim.

Record scratch/problem_formulation_audit.md with the fixed inputs, variables,
objective, constraint meanings and exact next-section solution connection.
Read the section opening, formulation lead-in, complete problem and explanation
in isolation: together they should tell a reader exactly what problem is solved.
Give these essential definitions space before trimming connective prose or
assuming that the operator names are self-explanatory.

<!-- /paper-type -->
<!-- paper-type: analysis -->
### Make the performance metrics the destination

State in the section's opening which performance question the model serves. End the section by defining each metric (for example outage probability, coverage probability, ergodic rate, diversity order) as a numbered equation, naming the random quantities it depends on and what is held fixed. Then state what the next section characterizes and why it is not immediate: the dependence, correlation or interference structure the analysis must handle. Record scratch/metric_definition_audit.md with the metrics, their random quantities and the connection to the next section.

<!-- /paper-type -->
### Reader and preservation pass

<!-- paper-type: design -->
In scratch/system_model_audit.md, record the paragraph sequence, why each
numbered equation is displayed, where its new symbols are defined, and how
the last paragraph establishes the design problem. Check the first-use
abbreviations against the independent main-text scope. Read the section
aloud for continuity. Follow the Claims principle in STYLE.md: a qualification
held in the research record needs no manuscript location in this audit.
The separate preservation check protects equations, distributions, feasible
sets and model assumptions, not the wording or location of non-claims.
A successful build or count of connectors does not
establish that the model reads like a paper.
<!-- /paper-type -->
<!-- paper-type: analysis -->
In scratch/system_model_audit.md, record the paragraph sequence, why each
numbered equation is displayed, where its new symbols are defined, and how
the last paragraph defines the performance metrics. Check the first-use
abbreviations against the independent main-text scope. Read the section
aloud for continuity. Follow the Claims principle in STYLE.md: a qualification
held in the research record needs no manuscript location in this audit.
The separate preservation check protects equations, distributions, feasible
sets and model assumptions, not the wording or location of non-claims.
A successful build or count of connectors does not
establish that the model reads like a paper.
<!-- /paper-type -->

As a separate scene-first check, read the prose before the first equation.
A neighboring-field reader should understand the participants and observation.
Then read the section in order: the devices, target, observation path and processing sequence
should become clear when each is needed, without relying on later definitions.
Read once without the equations to check that the prose itself explains why
the next stage follows. Supply a missing premise before polishing transitions.
Follow the Mathematical typography program and its semantic symbol map globally.

<!-- paper-type: design -->
## Simulation Results

A curve that compares schemes is drawn, at every point, on the common cohort of geometries on which every plotted scheme returned; a point whose common cohort is empty is not drawn. Where a scheme returned on geometries another did not, the figure paragraph says so in words (which scheme, which end of the axis); return fractions stay in the research record. A figure never shows one scheme above another where the paired difference in results.json is zero or of the opposite sign.

Use vendor/ieee_figure.py's plot_common_cohort entry with per-geometry rows,
not independently averaged summary values. Retain its returned plotting
record outside the manuscript so the displayed values and missing points
can be checked. Every scheme in one panel uses the same rows at a given point.
Do not interpolate a missing point or bridge a missing interval.
For an evidence-reuse Phase B run, retain the frozen phase_a_figures.json and
write the new PDF inventory to phase_b_figures.json instead.

When a benchmark contains the proposed scheme as a special case (a branch, a superset codebook, a relaxation), equality with it is reported as the benchmark's additional freedom being unused under the stated condition, never as the proposed scheme matching or achieving the benchmark. Wherever a benchmark exceeds the proposed scheme on a plotted axis, the abstract and contribution paragraph state that outcome in words, while the body makes the main comparison concrete within the figure-paragraph cap and the Conclusion follows the Conclusion program.

Simulation Results has one setup paragraph, one benchmark list, and one paragraph per result figure. The setup paragraph opens with the section preview, gives the physical setting and key parameters (a compact table titled 'Simulation Parameters' may hold the rest: the physical parameters of the setting only, for example array and aperture, waveform and bandwidth, noise and interference levels, geometry, budgets, SNR, and detection or reliability targets), and states once how many independent realizations each plotted point averages. After the setup sentences, the benchmark schemes are introduced by one sentence, 'For comparison purposes, we consider the following schemes:', followed by an itemize list with one item per scheme. Each item begins with the scheme name in bold and continues with one or two sentences saying what the scheme does and what information and resources it uses, with an inline formula only when needed to reproduce it. The proposed scheme is the first item. This is the one list permitted in Simulation Results. Each figure paragraph states what the figure shows; then, in words, the trend across the swept axis and how the schemes rank and separate; then why, in terms of the model or the design; then what this implies for system design. It quotes at most two numbers in total, including operating-point values; the parameters of the setting belong in the setup paragraph or the caption. It never recites plotted values. Result figures carry no error bars. For protocol v2 comparative results, report the effect size and its registered interval in prose. These values form one statistical comparison and do not count as unrelated operating-point recitations under the two-number cap; never draw or tabulate confidence intervals. Other confidence intervals, trial counts, seeds, seed families, denominators, calibration checks and the development/evaluation split stay in results.json and the research record; legacy v1 interval presentation is unchanged. A comparison against a bound or a larger architecture is interpreted as a tradeoff in the same voice as any other comparison.

**Exactly three result figures at most**, chosen so each answers a
distinct question: (i) the method works — validation against analysis or
calibration; (ii) the gain — the proposed scheme against at most three causal baselines
and the non-causal bound on the primary objective, never more than five
curves in one panel; the baselines drawn are named in sim/protocol.json
under "figure_schemes" at registration and are not changed after results
exist; every other implemented scheme and ablation reports its numbers on
the same registered cohort in one table (or the research record), and the
figure paragraph says so; (iii) the one robustness or tradeoff axis that best
illuminates the mechanism, under the same five-curve limit.
There is no fourth. If a curve or a figure does
not change what the reader concludes, it does not appear.
A panel with more than five curves is a style violation, whatever it shows.
A validation
that reduces to one number ("the ratio approaches 1.00") is a sentence,
not a figure.

Figure paragraphs are organized around the comparison and what it teaches,
not a compulsory sentence template. Foreground the main trend and the
evidence supporting its interpretation. A benchmark may win, tie, or lose;
explain the actual outcome and its design implication. Separate a measured
mechanism from a plausible explanation, and do not assign a missing mechanism
to a benchmark without evidence. A number appears only where it makes the main comparison concrete, and it counts toward the two-number cap. A reference value that is not drawn is described in words. Result figures are produced through vendor/ieee_figure.py; see its docstring.

The paper is at least six pages. Figures are included at natural size, never scaled in LaTeX. When the paper falls short of six pages, re-render the result figures at full column width (3.45 in); when it exceeds seven pages, re-render them narrower (3.0 in, then 2.7 in) before cutting explanatory prose.

<!-- /paper-type -->
<!-- paper-type: analysis -->
## Numerical Results

The section is titled Numerical Results. It has one setup paragraph, optionally one list of reference systems, and one paragraph per result figure. The setup paragraph opens with the section preview, gives the model parameters with citations to the works whose typical values they follow, and states once how many independent realizations each Monte Carlo point averages. When there are three or more reference systems, they are introduced by one sentence, 'For comparison purposes, we consider the following reference systems:', followed by an itemize list with one item per system; each item begins with the name in bold and says in one or two sentences what the system is and what resources it uses. This is the one list permitted in Numerical Results.

Exactly three result figures at most, each answering a distinct question: (i) validation — analytical curves as lines, Monte Carlo estimates as markers, derived asymptotes as dashed lines, drawn with vendor/ieee_figure.py's plot_analysis_validation; (ii) the insight — the effect of the parameter the main result concerns; (iii) the comparison with reference systems or prior approximations, or the crossover or optimum the analysis predicts. There is no fourth.

The validation paragraph states once, in words, that analysis and simulation agree over the shown range, and where an approximation departs; error values stay in results.json. Each figure paragraph states what the figure shows; then, in words, the trend and how the curves rank and separate; then why, citing the Theorem, Corollary or Remark that explains it; then what it means for system design. It quotes at most two numbers in total, including operating-point values; the parameters of the setting belong in the setup paragraph or the caption. It never recites plotted values. Result figures carry no error bars. For protocol v2 comparative results, report the effect size and its registered interval in prose as one statistical comparison, with the same exception to the two-number cap; never draw or tabulate confidence intervals. Other confidence intervals, sample sizes, seeds, tolerances and window checks stay in results.json and the research record; legacy v1 interval presentation is unchanged. Result figures are produced through vendor/ieee_figure.py; see its docstring.

The paper is at least six pages. Figures are included at natural size, never scaled in LaTeX. When the paper falls short of six pages, re-render the result figures at full column width (3.45 in); when it exceeds seven pages, re-render them narrower (3.0 in, then 2.7 in) before cutting explanatory prose.

<!-- /paper-type -->

For protocol_version 2 only, macros bound in result_macro_paths to any verdict rule's statistic, oracle_statistic, or interval endpoint (including oracle intervals) do not count toward the figure-paragraph two-number cap; all other numbers still count, and the Conclusion cap is unchanged.

This exemption also accepts value-verified bindings in research/phase_b_macro_bindings.json (never scratch/): the bound path must match a registered verdict path, or have the same leaf key (value, ci95_low or ci95_high) and a deeply equal resolved parent object; equal scalar values alone are insufficient, and invalid bindings are named by style_lint and are not exempt.

## Abstract

<!-- paper-type: design -->
The abstract quotes at most two numbers — the headline advance and its price.
The abstract first states the proposed scheme's demonstrated benefit with its number, then its price. A comparator's advantage is stated afterwards in words, never before the proposed benefit.
<!-- /paper-type -->
<!-- paper-type: analysis -->
The abstract quotes at most two numbers. Its headline is the insight the analysis reveals; a number appears only when it is itself the insight (for example an optimal density or a diversity order) or makes the insight concrete.
<!-- /paper-type -->
Secondary comparisons are named without numbers or omitted on both sides.
A difference of probabilities is reported in one unit throughout the
manuscript, either as a probability or in percentage points, never both.
This two-number cap also applies to the contribution paragraph and takes
precedence over requests elsewhere to enumerate numerical comparisons in
the abstract; The Conclusion follows the Conclusion program.

<!-- paper-type: design -->
When a benchmark contains the proposed scheme as a special case (a branch, a superset codebook, a relaxation), equality with it is reported as the benchmark's additional freedom being unused under the stated condition, never as the proposed scheme matching or achieving the benchmark. Wherever a benchmark exceeds the proposed scheme on a plotted axis, the abstract and contribution paragraph state that outcome in words, while the body makes the main comparison concrete within the figure-paragraph cap and the Conclusion follows the Conclusion program.
<!-- /paper-type -->

## Manuscript numbers and research-record vocabulary

Numbers below ten are words in prose; a traced result macro, a quantity with a unit, and an equation, figure or reference number keep digits.

The manuscript does not use falsification, registered, registration, protocol,
cohort, denominator, seed, audit, gate, pre-registered, or the phrases
"test failed" and "test passed". State the scientific outcome directly and
preserve the detailed evidence in results.json and STATUS.md. This also applies
to technical uses of these words: use a precise alternative without changing
the physical assumption or hiding an adverse result. The scientific outcome
remains mandatory; the research-record label is not manuscript prose.
Unit symbols (Hz, kHz, MHz, GHz, dB, dBm, dBi, m, km, cm, ms, µs, ns,
W, mW, bit/s/Hz, bps) do not require acronym expansion.

Reference verification records retain the publisher's exact title, including
diacritics. Use the same title in the bibliography.

### Abstract program (continued)

<!-- paper-type: design -->
The abstract is the reader's first complete account of the contribution, not
a compressed experiment log. Write it after the body and main results are
stable, using the existing STORY.md and contribution map. The reader should
understand why the field matters, the concrete problem, the decisive idea,
and the proposed method's benefit without having read the manuscript.
Foreground one or two substantial contributions.
<!-- /paper-type -->
<!-- paper-type: analysis -->
The abstract is the reader's first complete account of the contribution, not
a compressed experiment log. Write it after the body and main results are
stable, using the existing STORY.md and contribution map. The reader should
understand why the field matters, the concrete problem, the decisive idea,
and the insight the analysis reveals without having read the manuscript.
Foreground one or two substantial contributions.
<!-- /paper-type -->

### Sentence roles

<!-- paper-type: design -->
Plan about seven sentences, normally six to eight. These are reader-facing
jobs, not compulsory sentence templates or a sentence-count gate. Combine a
redundant role or split an overloaded sentence when the argument benefits.
The fixed argument is field value -> consequential problem -> proposed
contribution and key idea -> supported gains. The last one or two sentences
must make the proposed method's benefit clear, not append generic praise.
<!-- /paper-type -->
<!-- paper-type: analysis -->
Plan about seven sentences, normally six to eight. These are reader-facing
jobs, not compulsory sentence templates or a sentence-count gate. Combine a
redundant role or split an overloaded sentence when the argument benefits.
The fixed argument is field value -> consequential performance question -> what is characterized and the analytical idea -> central result and insight -> design implication. The last one or two sentences must make the insight and its design implication clear, not append generic praise.
<!-- /paper-type -->

1. Research entry: explain the field's value through a concrete capability and
   why that capability matters to a wireless system or its users. Start at the
   reader's level, then narrow to this paper. Prefer a polished, confident
   sentence with a precise technical payoff to a device definition, acronym
   stack, or unsupported claim of technological importance. Do not imply that
   the paper demonstrates every benefit associated with its wider field.
2. Specific problem: move from that capability to the obstacle and its
   consequence. Explain what is lost, limited, or left unresolved. One bridging
   sentence is allowed when needed before the exact problem. Do not invent a
   literature gap or claim that all previous methods overlook it.
<!-- paper-type: design -->
3. Contribution overview: state what this paper proposes or establishes to
   address that problem. Use a direct technical verb and a recognizable object;
   the reader should now be able to name the proposed contribution.
4. Decisive idea: explain why the proposed design addresses the obstacle before
   naming its machinery. Connect the method's action to the information,
   resources, or mechanism that the previous sentences identified.
5. Technical advance: state the essential realization, genuinely distinct
   second contribution, or central structural result at its proved strength.
   Do not force a theorem, algorithm, or second contribution into a paper that
   has none. Keep mathematical implementation detail inside the paper.
6. Main result: use the penultimate or final sentence to identify the proposed
   method, the metric improved, and the strongest relevant implemented comparator.
   When the evidence establishes
   a material measured gain, quantify a representative supported gain with an
   existing verified macro. Distinguish
   a probability difference in percentage points from a relative percentage.
   Numerical gains are conditional on evidence, never invented to fill this role.
7. Takeaway: one substantive result sentence is sufficient. Use a second only
   for another central supported benefit; do not fill a second slot with a
   secondary comparison. A decrease in a beneficial metric is a performance
   cost, not a gain. Keep secondary performance-cost comparisons complete in the
   body when they are not the abstract's central contribution. If a tradeoff
   itself is the central contribution, state its benefit with any material
   performance loss required to interpret it; never imply a free improvement.
   Do not append generic effectiveness or future promise. A structural paper
   without a measured gain ends with its established capability or consequence,
   not a manufactured empirical victory.

<!-- /paper-type -->
<!-- paper-type: analysis -->
3. Contribution overview: state what this paper analyzes and which metrics it characterizes.
4. Decisive idea: the analytical idea that makes the characterization possible (for example a conditioning, an ordering or a geometric argument), before naming its machinery.
5. Central result: the order, scaling law, condition, optimum or bound at its proved strength, identified as exact, bound or approximation.
6. Insight: what the result reveals about the system and which parameter governs it, introduced by "Numerical results verify the analysis and show that ..." or a natural equivalent.
7. Takeaway: the design implication. An expression is never presented as the achievement.

<!-- /paper-type -->
### From method directly to findings

<!-- paper-type: design -->
After explaining the proposed method and its key contribution, move directly
to the finding: "Our results show that ...", "Our results demonstrate ...",
"Numerical results show ...", or a natural equivalent followed by the actual
benefit, metric and comparator. These phrases introduce evidence; they are not
empty praise when followed by a specific supported finding. Do not insert a
standalone simulation-setup sentence between method and result. Avoid narrating
what the system receives or what the experiment sets at this point.
<!-- /paper-type -->
<!-- paper-type: analysis -->
After stating the analytical idea and the central result, move directly to the verified insight: "Numerical results verify the analysis and show that ..." or a natural equivalent followed by the actual insight and the parameter that governs it. Do not insert a standalone simulation-setup sentence between the result and the insight. Avoid narrating what the experiment sets at this point.
<!-- /paper-type -->

Follow the Claims principle in STYLE.md. Name the problem and the demonstrated
advance directly, with stable technical terms and a clearly identified comparator.

End on the central supported advance. Omitting a secondary tradeoff from the abstract means
omitting both its saving and its loss there, while preserving both in the body;
it does not authorize selecting only favorable pieces of that comparison.

### Connections and technical vocabulary

Before drafting, name the method, its output, and its established property as
separate objects in scratch/abstract_plan.md. Keep each technical referent
stable across sentences; vary sentence construction, not the scientific name.
A term such as "summary" is not a substitute for naming a decision rule,
deployment, statistic, or scheme. This is a referent rule, not a
blanket ban on an otherwise legitimate technical word.

For every adjacent sentence pair, record what the next sentence takes from the
previous one and what it adds. Use logical or tonal transitions where they
clarify a real relationship: "However" for a genuine contrast, "To address this
limitation" for a response, "Specifically" for elaboration, and "Building on this
result" for a derived step. These are examples, not mandatory phrases or a
connector quota. If the relationship is missing, repair the content or order
before adding a connector. An unexplained topic switch does not become logical
when preceded by "Furthermore".

Make the first sentence engaging through a meaningful capability, clear stakes,
and balanced phrasing. Avoid repeated modal openings, monotonous subjects,
empty prestige adjectives, and unexplained implementation nouns. Read the
paragraph aloud: it should sound like a researcher explaining a contribution
to another researcher, not a filled template or a checklist.

### What belongs in the abstract

<!-- paper-type: design -->
Name the proposed scheme in the abstract only after saying what it is ('a selection rule that activates the port with the smallest conditional outage', 'a placement that keeps every aircraft's elevation observable'); a benchmark is described by what it does ('activation of the strongest sounded port', 'a single fixed site'), not by the name the paper gives it later.
<!-- /paper-type -->
<!-- paper-type: analysis -->
Name a reference system in the abstract by what it is ('a single fixed-position antenna', 'a regular-grid deployment'), not by a name the paper gives it later.
<!-- /paper-type -->

Do not include confidence intervals, trial counts, sample sizes, random seeds,
bootstrap procedures, or development/evaluation bookkeeping in the abstract.
Record statistical uncertainty and sample sizes in results.json and the
research record. This presentation change does not authorize changing results.
An operating condition such as a reliability target or a site budget is
not a trial count: name it when it identifies the comparison.

Do not hide a material adverse comparison, relabel a causal method as a bound,
or invent an unmeasured compensating advantage. Do not recite every restriction
or secondary comparison. For numerical claims, use the existing verified macro,
identify the metric and comparator, and keep statistical support in the
research record.
Never substitute "significant" for an established result or manufacture
precision. No citations, displayed equations, or undefined acronyms.

### Independent abstract pass

Give the first sentence its own editorial attention. Write three polished,
engaging (fancy) opening candidates in scratch/opening_candidates.md and read
each in the full abstract. Choose for significance, rhythm and the natural
transition into the problem, while reserving the closing sentences for the
actual contribution and gain. The opening is not reduced to a dry device
definition and need not carry the paper's entire contribution. Record the
selection and retain the verified claim/evidence mapping.

First write scratch/abstract_plan.md: sentence roles, the adjacent-sentence
connections, the method/output/property vocabulary, and the body passage or
existing result supporting each claim. Draft one flowing paragraph, not a
series of role labels.

<!-- paper-type: design -->
Read the abstract alone, without the rest of the paper. Can a communications
researcher explain why the field matters, what obstacle this paper addresses,
how the proposed idea works, and exactly what it gains against which comparator?
Read the final one or two sentences separately: do they answer that last
question without relying on a vague "summary", "performance", or "effectiveness"?
Rewrite overloaded sentences, unexplained noun chains, repetitive openings,
missing transitions, and result-free praise.
<!-- /paper-type -->
<!-- paper-type: analysis -->
Read the abstract alone, without the rest of the paper. Can a communications
researcher explain why the field matters, what obstacle this paper addresses,
what is characterized, which analytical idea makes it possible, and what insight and design implication follow?
Read the final one or two sentences separately: do they answer that last
question without relying on a vague "summary", "performance", or "effectiveness"?
Rewrite overloaded sentences, unexplained noun chains, repetitive openings,
missing transitions, and result-free praise.
<!-- /paper-type -->

Record the final sentence-role map, every adjacent-sentence connection,
stable technical referents, necessary scope, and exact gain/evidence pointers
in scratch/abstract_audit.md, outside the manuscript. Explicitly check the
method-to-result transition, distinguish gains from costs, and identify the
body passage retaining any secondary comparison omitted from the abstract.
Mechanical abstract lint checks recognizable setup narration and statistical
bookkeeping, not scientific importance or whether a tradeoff is worth leading.
Perform this
abstract-specific pass after the whole-paper editor pass and recheck agreement
with the Introduction and conclusion. This is an editorial judgment, not a
keyword test, connector count, or writing-quality gate.

There is no project-imposed abstract word cap. Do not damage the argument to
meet an arbitrary length target; remove repetition and unnecessary detail,
then meet a verified target venue's actual limit when one is specified. Neither
word count nor sentence count establishes writing quality. Fix the argument
and closing role, not identical opening or closing wording across papers.
