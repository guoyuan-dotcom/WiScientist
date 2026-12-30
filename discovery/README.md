# Problem discovery

`discover.py` leads from a keyword to scored problem statements. It is run either directly or through the controller, where `wiscientist.py survey <command> ...` passes its arguments to `discover.py <command> ...`.

## Stages

```bash
uv run python discover.py run --topic T1 --keyword "low-altitude UAV sensing and communication" --n-cards 10
```

A run passes through six stages. Each stage calls the executor with one prompt from `prompts/` and stores validated records in the library.

| Stage | Prompt | Result |
|---|---|---|
| `context` | `context_pass.md` | Notes on contextual documents such as magazine articles, standards, documents of regulators, white papers, and reports on testbeds and measurements |
| `technical` | `technical_pass.md` | Bibliographic records and reading notes of technical papers that were read in full |
| `scenes` | `scene_select.md` | Practical scenarios and candidate problems |
| `skeletons` | `skeleton_write.md` | One problem statement for each candidate problem |
| `score` | `score.md` | One score for each problem statement |
| `report` | none | `portfolio.md`, which lists the problem statements with their scores |

The options `--from` and `--to` restrict a run to a range of stages, so that an interrupted run can be continued. `--paper-type design` or `--paper-type analysis` selects the type of study, and the prompts of the stages `scenes`, `skeletons`, and `score` contain one passage for each type, which begins with the marker `<!-- paper-type: design -->` or `<!-- paper-type: analysis -->` and ends with `<!-- /paper-type -->`. The numbers of contextual documents, technical papers, and candidate problems are set with `--n-sources`, `--n-papers`, and `--n-cards`, and `--sionna-min` is the least number of candidate problems that are suited to an evaluation by ray tracing. `--executor codex|claude|stub` selects the executor, where `stub` is an offline replacement that calls no LLM.

The file `prompts/reading_agent_task.md` combines the two reading stages and the proposal of candidate problems in one prompt. The program does not read this file. It is given to the executor directly.

## Other commands

| Command | Purpose |
|---|---|
| `smoke` | Sends one short request to the executor and prints `SMOKE PASS` when the reply is valid |
| `summary` | Prints a summary of the library |
| `check` | Checks that every pointer in every problem statement resolves to a record of the library |
| `retitle` | Rewrites the titles of the problem statements of a topic with `prompts/retitle.md` |
| `retarget` | Writes and scores a performance analysis problem statement from the records of an existing one |
| `pdf` | Typesets a `skeleton.md` file |
| `reference_set` | Proposes a set of published references from bibliographic metadata |

## Library

In Auto-Paper2ALE the paths below are relative to `$AUTO_PAPER2ALE_WORKSPACE/experiments/wiscientist/discovery/`. The default workspace is `../Auto-Paper2ALE-workspaces` relative to the main repository. A standalone checkout with no override uses this source directory. Use `--library` and `--runs` to override the corresponding paths on individual commands.

The library is a set of append-only JSON Lines files under `library_v3/`, namely `sources`, `papers`, `notes`, `scenes`, `cards`, `skeletons`, `scores`, `runs`, and `links`. Every problem statement is stored under `library_v3/skeletons/<id>/` as `skeleton.md`, `skeleton.json`, and `skeleton.pdf`. The working files and the receipts of the executor are kept under `runs/`.

## Exemplars

The prompts for writing and scoring contain an exemplar problem statement. For optimization-based system design, the exemplar is `exemplar/P2_skeleton_exemplar.txt`, whose typeset form is the PDF file in the same directory. For performance analysis, the program reads `exemplar/A1_skeleton_exemplar.txt`. This file is not part of the repository, and a problem statement must be provided under this name as plain text before a run with `--paper-type analysis`.

## Other files

`vendor_tex/` contains a class file that approximates the IEEE conference layout and a bibliography style for local builds. The parent WiScientist uv project provides Pandoc through `pypandoc-binary`. On Linux, TeX runs in the offline sbx template.
