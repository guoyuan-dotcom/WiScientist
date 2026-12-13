# Evaluation programs

This directory contains the programs with which the paper assesses the studies of WiScientist and of the two baselines, namely the test of traceability, the test of reproducibility, and the scoring of the manuscripts. The fault injection is part of the controller and is described in the main `README.md`. The programs in `audit/` and `comparison/` call no LLM.

| Path | Content | Use in the paper |
|---|---|---|
| `audit/audit.py` | Audit of the record of one study. It extracts the numbers of the manuscript and traces them to the saved result data, and it re-executes the documented commands of the study in a copy from which the saved results are removed | Traceability test, and the re-execution of the reproducibility test |
| `audit/` (other files) | Modules of `audit.py`, namely the readers of binary result files (`numeric_readers.py`), the comparison of figures (`figure_compare.py`), the record of the files that the re-executed commands open (`audit_open_hook.py`, `audit_v27_io_hook.py`), the repetition of a re-execution with a restored input (`audit_v27_replay.py`), and the dependencies between result files (`result_dependencies.py`) | |
| `comparison/research_compare.py` | Comparison of the original results of a study with the re-executed results, value by value | Agreement of the results in the reproducibility test |
| `comparison/finalize_readout.py` | Final readout of each study from the output of `research_compare.py` | Agreement of the results in the reproducibility test |
| `comparison/METHOD.md` | Rules of this comparison | |
| `comparison/` (other files) | Modules of `research_compare.py`. `paper_sources.py` locates the result fields that the manuscript cites, `archived_values.py` reads pairs of values from an audit report, `numeric_review.py` supplies the classification of timing fields, and the remaining files are readers of result files | |
| `scoring/llm_paper_review_agent_icc_v4.py` | Scoring of one manuscript by a scoring LLM on eight dimensions | Scoring |
| `scoring/score_all_v4.py` | Scoring of all manuscripts and addition of the two dimensions that are taken from the tests | Scoring |
| `scoring/prompt_v4.txt` | Prompt of the scoring, identical to the prompt in the Supplementary Information | Scoring |

The programs are those that produced the results of the paper. The files of `audit/` are unchanged copies. In `comparison/`, the settings of the storage paths and the texts of the messages were adapted for this repository, and the computations are unchanged. The file `finalize_readout.py` contains five functions of the program that assembled the tables of the audit, together with a short function that applies them in the order of that program.

## Terminology

| Programs | Paper |
|---|---|
| `WARA2`, `U`, `P` | WiScientist, the contract-only baseline, the problem-only baseline |
| run, run directory | Record of a study, that is, the directory with its code, result data, and manuscript |
| `sk_<id>`, unit (in `comparison/`) | Study, under the identifier of its record, for example `sk_T2-09`, which the paper lists as study FLEX-09. The data of the paper include a table that relates the identifiers of the records to those of the paper |
| replay, regenerated | Re-execution, re-executed |
| A1, A2, A3, A4 | Sections of the report of `audit.py`, namely the inventory of the record, the tracing of numbers, the re-execution, and a check of comparative statements against the tables |
| closure | Result files on which the numbers and figures of the manuscript depend |
| rule, verdict | Evaluation criterion, outcome of its evaluation |

## Requirements

- Python 3.11 or later, Git, and the Poppler utilities `pdfinfo` and `pdftoppm`.
- NumPy, and for result files in HDF5 or YAML format also `h5py` and PyYAML. The comparison of figures uses Pillow.
- For the re-execution, the software environment in which the study was conducted. For a study of WiScientist this is the executor environment of the main `README.md`.

## Traceability test

```bash
python evaluation/audit/audit.py <study directory> --out <report>.json --no-reproduce \
    --python <python of the executor environment> --reader-python <the same python>
```

The program reads the source of the manuscript and extracts

- every number in the tables,
- every number in the abstract and in the conclusion, and
- every number in the results section that is stated with a unit or in a comparison.

A number is traced if a value in the saved result data agrees with it to within half a unit of its last printed digit. A number in a table must be traced to the result data, whereas a number in the text may also be traced to the saved configuration of the study, such as its evaluation protocol.

The section `A2` of the report lists the extracted numbers in three groups. The group `tables` holds the numbers of the tables, the group `text` holds the numbers of the abstract, the results section, and the conclusion, and the group `abstract_conclusion` repeats those of the abstract and the conclusion. Each group gives `count`, `matched`, and one entry per number with its context and, if traced, the file and the saved value. In the paper, a manuscript is traceable if every number of `tables` and `text` is traced. Symbols that the extraction takes for numbers without their being reported numbers, such as the exponent of a unit, are not counted, and the Supplementary Information lists them.

The program does not write to the study directory. It appends the commands that it runs to `evaluation/audit/commands_audit.jsonl`. Both `--python` and `--reader-python` default to an interpreter path of the original execution environment and should therefore be given explicitly. With `--no-reproduce`, the audit of one study takes a few seconds.

## Reproducibility test

### Re-execution

```bash
python evaluation/audit/audit.py <study directory> --out <report>.json \
    --python <python of the executor environment> --reader-python <the same python>
```

Without `--no-reproduce`, the program copies every file of the study except the saved results into a new directory `evaluation/audit/scratch/reproduction_<name>_<id>/` and executes the documented commands of the study there, unmodified. The commands are taken from `README.md` or `PAPER.md` of the study, or else from its entry scripts (`run.py`, `main.py`, `run_*`) followed by its aggregation and presentation scripts. They run with the environment variables that the study recorded, or with a minimal environment if it recorded none, and with a time limit of twice the original duration and at most two hours. If a command fails for lack of a file that was removed with the saved results, the program repeats the re-execution within the same time limit in a new copy in which this file is restored, and records whether the documentation of the study designates the file as a fixed input. A restored file is not counted as produced again.

The section `A3` of the report records each command with its exit status and log, the location of the re-executed copy (`scratch`), and every saved result file with the checksums of the saved and of the re-executed version. The re-executed commands of a study are not confined by a sandbox.

### Agreement of the results

```bash
mkdir -p evaluation/comparison/output
python evaluation/comparison/research_compare.py <specification>.json \
    evaluation/comparison/output/<name>.json
```

The program compares every original value `a` with its re-executed counterpart `b` and counts the pair as agreeing if `|a − b| ≤ 10⁻⁸ + 10⁻⁵·|b|`. Fields that record the execution are not judged by this criterion. Measured and estimated run times and timestamps are set aside, iteration counts, convergence states, and selection indices of solvers are listed separately, and configuration entries, seeds, and checksums are excluded. `METHOD.md` states the rules in full.

The specification names the studies and their result files, for example

```json
{
  "arm": "WARA2",
  "units": [
    {
      "unit": "sk_T2-09",
      "cohort": "example",
      "source": "/<repository>/data/sk_T2-09",
      "replay": "/<repository>/evaluation/audit/scratch/reproduction_sk_T2-09_<id>",
      "files": [
        {
          "path": "results.json",
          "role": "research",
          "basis": "output of sim/aggregate.py",
          "fresh": true,
          "evidence": ["/<repository>/data/reports/sk_T2-09.json"]
        }
      ]
    }
  ]
}
```

- `arm` is `WARA2`, `U`, or `P`.
- `source` and `replay` are the directory of the original study and that of the re-executed copy.
- Each entry of `files` names a result file or a pattern of files, its `role` (`research`, `process`, or `binding_only`), and the `basis` on which the file is regarded as a result. The optional entries `select`, `exclude`, `timing`, `process`, and `omit_subtrees` restrict the comparison to fields or assign fields to the classes above, and `identity` names the fields by which the rows of a table are paired.
- A re-executed file that is byte-identical to the original is accepted only if a record shows that the re-execution wrote the file, and the study is `undecided` otherwise. The entries `fresh` and `evidence` name such a record, for example the report of `audit.py`.
- The optional entry `paper_audits` of a study names reports of `audit.py` from which the program takes the result files that the manuscript cites. The name of such a file must begin with `WARA2_sk_`, `U_sk_`, or `P_sk_`.

Every path must be absolute, must contain no symbolic link, and must lie inside the root of this repository, which the programs take to be the parent directory of `evaluation/`. The output must lie inside `evaluation/comparison/` and must not exist yet.

For each study, the output gives the `readout`, which is `within_tolerance`, `beyond_tolerance`, or `undecided`, the number of compared values, the number of values beyond the tolerance, the largest relative difference, and the same quantities for each file. A study without a complete set of pairs is `undecided`, and so is a study whose manuscript uses a macro for which the program finds no source field.

### Final readout

```bash
python evaluation/comparison/finalize_readout.py evaluation/comparison/output/<name>.json \
    evaluation/comparison/output/<name>_final.json [--setup-macros <file>.json] [--derived <directory>]
```

The program finalizes the readings of `research_compare.py`. It removes a coverage gap that names a macro of the manuscript in three cases, namely if the macro only formats a number given as its argument, as in `\newcommand{\val}[1]{\num{#1}}`, if the macro states a setting of the study and the file given with `--setup-macros` confirms this, or if the macro is bound to a compared pair of values. For a study of the problem-only baseline, it adds the comparison of plotted curve values that were derived from saved arrays, if the directory given with `--derived` contains this comparison as `DERIVED_<id>.json`. The readout of a study that is changed in this way is then set to `beyond_tolerance` if any value lies beyond the tolerance, to `within_tolerance` if the coverage is complete, and to `undecided` otherwise.

The file of `--setup-macros` has an entry `cases`. Each case gives `arm`, `unit`, `macro`, and `evidence`, and every item of the evidence names a source file by `path` and `sha256` and quotes one of its lines by `line` and `text`.

### Evaluation of the registered criteria

For a study with registered criteria, the paper also counts the results as agreeing if the evaluation of every criterion is unchanged. In a study of WiScientist, the criteria are registered in `sim/protocol.json` (`verdict_rules`), and the outcome of each criterion is recorded in `verdict.json` and, for the re-executed results, in the field `falsification_outcome` of `results.json`. The results agree in this sense if the outcome of every criterion is the same on both sides.

### Summary field of the audit report

The report of `audit.py` also contains a field `pass`. This field combines further conditions, among them the reproduction of the result files byte by byte or at the printed precision, the reproduction of the figures pixel by pixel, and a complete record of the files that the commands read, and it is always false with `--no-reproduce`. The paper does not use this field. A study is reproducible in the paper if all commands completed, all result files were produced again, and the results agreed in the sense of the preceding sections.

## Scoring

The two scripts are a modified version of the scoring agent of WARA, which the paper cites, and they use the LLM client of that repository (`phase_runtime.llm.create_llm_client`). To run them, copy the three files of `scoring/` into the directory `evaluation/` of the WARA repository.

```bash
python evaluation/score_all_v4.py --pdf-dir <directory with the PDF files> --out-dir <output directory> \
    --id-map <id map>.csv --audit-csv <outcomes of the tests>.csv --model-profile <scoring LLM>
```

- The id map is a table with the columns `paper_id`, `system`, `study`, and `pdf`. It assigns an anonymous identifier to every manuscript, and the scoring LLM sees only this identifier and the text of the PDF. An identifier that shows the system, such as one beginning with `WARA2_`, `U_`, or `P_`, is refused.
- The scoring LLM scores the eight dimensions that concern the manuscript itself, which amount to 80 points. The two remaining dimensions, traceability and reproducibility, contribute 10 points each if the test is passed. They are read from the table given with `--audit-csv`, which has the columns `pdf`, `traceability_score`, `traceability_basis`, `reproducibility_score`, `reproducibility_basis`, and `numbers_traced`, and they are not shown to the scoring LLM.

The prompt can be inspected without the WARA repository and without calling an LLM.

```bash
python evaluation/scoring/llm_paper_review_agent_icc_v4.py --pdf <manuscript>.pdf --out <output>.json \
    --paper-id S001 --dry-run-prompt <prompt>.txt
```

The text of the PDF is extracted with `pypdf`, or with `pdftotext` if `pypdf` is not installed.

## Programs outside this repository

In the paper, the audit of the records of all studies was run by batch scripts around the programs above. They scheduled the studies, limited the memory and the running time of the re-executions, and bound every input and output to checksums of the records of the authors. They depend on the storage layout of these records and are not included. The same holds for the scripts that compiled the specifications of the comparison from the records and merged its readings, for the remaining parts of the program that assembled the tables of the audit, and for the scripts that read the registered criteria of the baselines, the formats of which differ from study to study. The outcome of both tests for each study is given in the Extended Data of the paper.
