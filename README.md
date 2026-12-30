# WiScientist

WiScientist is a system for autonomous research in wireless communications with large language model (LLM) agents, in which a controller verifies the record of every study before the manuscript is written. This repository contains the source code that accompanies the paper

> Yuan Guo, Zixiang Ren, Xianghao Yu, Han Hu, Liang Hong, and Jie Xu, "An AI scientist for verifiable wireless communications research."

## Overview

The system consists of three parts.

- **Problem discovery** (`discovery/`) reads contextual documents and technical papers on a given keyword, selects practical scenarios, and writes problem statements.
- **The research contract** (`contracts/`) is a set of four instruction files that prescribe how the LLM agent, called the executor, conducts a study, records its results, and writes the manuscript.
- **The controller** (`wiscientist.py` and `tools/`) launches the executor, registers the evaluation protocol before any evaluation takes place, verifies the recorded results with five checks that involve no LLM, and checks the manuscript against the result data.

The repository also contains the programs with which the paper assesses the studies, namely the tests of traceability and reproducibility and the scoring (`evaluation/`), and the fault injection (`tools/inject_faults.py`). The prompts of problem discovery and the research contract are reproduced in the Supplementary Information of the paper.

## Repository contents

| Path | Content |
|---|---|
| `wiscientist.py` | Controller and entry point of its commands |
| `tools/evidence.py` | The five verification checks |
| `tools/gates.py` | Checks of the manuscript, including the tracing of its numbers to the result data |
| `tools/inject_faults.py` | Fault injection, with the auxiliary programs `budget_sweep.py` and `replay_rebase.py` |
| `tools/` (other files) | Further modules of the controller |
| `evaluation/` | Programs of the traceability test, the reproducibility test, and the scoring (see `evaluation/README.md`) |
| `contracts/` | Research contract, namely `AGENTS.md`, `TASK.md`, `EVIDENCE.md`, and `STYLE.md` |
| `discovery/` | Problem discovery, with its prompts in `discovery/prompts/` (see `discovery/README.md`) |
| `tools/ieee_figure.py`, `vendor/ieee_figure.py` | Figure style that the controller copies into a study, the former for optimization-based system design and the latter for performance analysis |
| `forms/ieee_conf.json` | Scoring form of the optional command `wiscientist.py evaluate` |
| `config.toml` | Settings of the controller and of the executor |
| `pyproject.toml`, `uv.lock`, `.python-version` | Controller dependencies, locked versions and Python version |
| `requirements-executor.txt` | Separate host executor dependencies for macOS |
| `runs/`, `library/` | Standalone and legacy working directories |

## Terminology

Identifiers inside the program files and the labels of the evaluation data use the working name WARA 2.0 for the system (for instance `WaraError` and `WARA2`), and several terms of the program and instruction files differ from those of the paper. The following table relates them.

| Program and instruction files | Paper |
|---|---|
| `survey` (command) | Problem discovery |
| skeleton (`skeleton.pdf`) | Problem statement |
| scene; card | Practical scenario; candidate problem |
| `design`; `analysis` | Optimization-based system design; performance analysis |
| Phase A | The study up to the verified results |
| Phase B | Writing of the manuscript |
| orchestrator, harness | Controller |
| protocol (`sim/protocol.json`) | Evaluation protocol |
| rule | Evaluation criterion |
| unit | Simulation run, namely one parameter setting with one random seed |
| evidence verification (E1 to E5) | The five verification checks |
| gate | Manuscript check |

## System requirements

- uv, Python 3.11, Git and the Poppler utilities (`pdfinfo`, `pdfunite`).
- Linux x86-64 uses Docker Engine with BuildKit for evidence replay and Docker Sandboxes (`sbx` with local template support) for Codex and TeX. Configure sbx authentication before model calls.
- The upstream macOS workflow uses `sandbox-exec`, a local authenticated executor CLI and a TeX distribution with `latexmk` and `pdflatex`.

## Installation

Run the following commands from the WiScientist directory. The controller, Discovery, review tools and Pandoc share the project environment in `.venv`. Use `uv run` without activating it.

```bash
uv sync --locked
uv run python wiscientist.py --help
```

For paper generation on either platform, download the three writing exemplars listed in [contracts/exemplars/README.md](contracts/exemplars/README.md) into that directory.

### Linux Codex setup

Run these commands from the checkout. The first build needs network access for the public Codex template, uv, system packages and Python wheels. No private solver image is needed.

```bash
bash scripts/build_images.sh
uv run --locked python -c 'from runtime.linux import paper_preflight; print(paper_preflight()["images"])'
uv run --locked python -m unittest tests.discovery_sandbox_smoke tests.paper_sandbox_smoke
```

The script builds `wiscientist-evidence:local` and `wiscientist-codex:local` and imports the latter into sbx. To customize the base, set `WI_CODEX_BASE` to a compatible Ubuntu Codex template with the agent user. Rebuild both images after changing [the guest lock](requirements/wiscientist-sandbox.lock). Preflight checks Python and the locked packages in both guests, then checks Codex and TeX. The two integration tests use scripted responses without a model call.

Check the model in [configs/codex.yaml](configs/codex.yaml) before using your account. Literature search is enabled for network-enabled stages. The sbx policy and additional research hosts are in [configs/sandbox.yaml](configs/sandbox.yaml). Docker replay stays offline. Each guest defaults to 4 CPUs and 16 GiB and both can run concurrently.

### macOS executor setup

```bash
uv venv --python 3.11 ~/wiscientist-executor
uv pip install --python ~/wiscientist-executor/bin/python -r requirements-executor.txt
```

Set `executor_python_venv` in `config.toml` to the absolute path of the second environment. The controller checks that its packages have exactly the versions of `requirements-executor.txt`. For studies that are evaluated by ray tracing, install `sionna-rt` in the second environment. The run records of this work list sionna-rt 2.2.0 with mitsuba 3.9.1 and drjit 1.5.0.

## Verification of the installation

```bash
uv run python wiscientist.py survey smoke --executor stub
```

The command runs the program of problem discovery with a built-in stub in place of the executor, calls no LLM, and ends with the line `SMOKE PASS`. Without `--executor stub`, the same command sends one short request to the executor and thereby tests the connection to it.

## Usage

### Experiment paths

Paper runs default to `runs/` and Discovery data to `discovery/`. Set `WISCIENTIST_WORKSPACE` to a dedicated directory to store paper runs directly inside it and Discovery data under its `discovery/` subdirectory. Relative paths resolve from this checkout.

From the WiScientist directory, these commands set the shell variables used below.

```bash
WI_RUNS=$(uv run python -c 'from wiscientist import RUNS_DIR; print(RUNS_DIR)')
WI_DISCOVERY=$(uv run python -c 'from config_loader import discovery_root; print(discovery_root())')
```

### Problem discovery

```bash
uv run python wiscientist.py survey run --topic T1 \
    --keyword "low-altitude UAV sensing and communication" --n-cards 10
```

The run reads contextual documents and technical papers on the keyword, selects practical scenarios, proposes candidate problems, and writes and scores one problem statement for each candidate problem. Each statement is stored under `$WI_DISCOVERY/library_v3/skeletons/<id>/` as `skeleton.md`, `skeleton.json`, and `skeleton.pdf`. The file `$WI_DISCOVERY/library_v3/portfolio.md` lists all of them with their scores. `discovery/README.md` describes the stages and their options.

### Study

```bash
uv run python wiscientist.py paper \
    --skeleton "$WI_DISCOVERY/library_v3/skeletons/<id>/skeleton.pdf"
```

The controller prints the absolute path of the new Git repository under `$WI_RUNS` and conducts the study in the following steps.

1. The executor formulates the problem, writes the simulation code under `sim/`, and writes the evaluation protocol `sim/protocol.json`. The controller registers the protocol in a commit before any evaluation result exists.
2. The executor carries out the evaluation and records `results.json`, `results.tex`, `ANALYSIS.md`, `STATUS.md`, and the figures.
3. The controller applies the five verification checks and writes `evidence_report.md` and `verdict.json`. A study that fails a check stops here.
4. The executor writes the manuscript `main.tex` according to `STYLE.md`.
5. The controller checks the manuscript. If a check fails, the controller writes `gate_report.md` and asks the executor to correct the manuscript.

The type of study is taken from `skeleton.json` next to the problem statement. It can also be set with `--paper-type design` or `--paper-type analysis`, the latter together with `--analysis-kind`. The option `--sionna on|off|auto` determines whether the study is evaluated by ray tracing, and `--executor codex|claude` selects the executor.

To resume, replace `<directory>` with the run ID printed at startup. Absolute run paths and legacy `runs/<directory>` paths also work.

```bash
uv run python wiscientist.py loop --run "<directory>"
```

To write a new manuscript from the verified results of a completed study, run

```bash
uv run python wiscientist.py phase-b --source "$WI_RUNS/<directory>"
```

### Fault injection

```bash
uv run python tools/inject_faults.py make --run "$WI_RUNS/<directory>" --out runs_injected \
    --python ~/wiscientist-executor/bin/python
uv run python tools/inject_faults.py detect --copies runs_injected/<directory>__* \
    --python ~/wiscientist-executor/bin/python --out injection_mechanical.json
uv run python tools/inject_faults.py tally --mechanical injection_mechanical.json \
    --out injection_results.json
```

The command `make` produces corrupted copies of a verified study without invoking the executor, `detect` applies the five verification checks to every copy, and `tally` computes the detection rate for each class of fault. The classes of fault are described at the head of `tools/inject_faults.py`.

### Traceability test, reproducibility test, and scoring

The programs under `evaluation/` test the record of a completed study, of WiScientist or of a baseline, for traceability and reproducibility, and score a manuscript. `evaluation/README.md` describes them.

### Optional review

The research contract and the controller also provide a check by a colleague between the two phases and revision rounds after a review, both of which call an LLM through an API. They are disabled by default (`review_enabled = false` in `config.toml`) and were disabled in all studies of the paper. To enable them, set `review_enabled = true`, copy `.env.example` to `.env`, and enter the API key and the model.

## Configuration

`config.toml` contains the controller settings and the commands for local executors. The Linux Codex workflow reads [codex.yaml](configs/codex.yaml) and [sandbox.yaml](configs/sandbox.yaml). `timeout_seconds` limits one invocation. In the verification, `evidence_spotcheck_units` is the number of simulation runs that the controller repeats, `evidence_unit_timeout_s` limits one of them, and `evidence_total_budget_s` limits all of them together.

## Data availability

The records of the studies reported in the paper are made available as stated in the Data availability section of the paper.

## Citation

If this software is used in academic work, please cite the paper given at the top of this page. The file `CITATION.cff` contains the corresponding entry.

## License

The code is released under the MIT License (see `LICENSE`). The file `discovery/vendor_tex/IEEEtran.bst` is the unmodified `ieeetr` bibliography style of H. Trickey and O. Patashnik and is redistributed under the terms stated in that file.
