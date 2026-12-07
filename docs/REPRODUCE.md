# Reproducing the paper

Every number in the AAAI-27 paper and its supplementary material comes from a file in `results/`, and each file is produced by one script in `experiments/`. Run the scripts from the repository root or from `experiments/`. Each one accepts `--workers` for parallel processes, and the run times below are for a 128-core machine.

## Configuration

All experiments use the guarded embedder, the exact compact decoder, the `coverage` assignment profile, and the fixed evaluation key of the replay configuration, `experiment_key('legacy', 7)`. That key uses a small test curve that is not meant for deployment, and the library default is secp256k1. The keyed assignment decides only which carrier slot maps to which codeword bit, but a different key gives different per-file outcomes. The three wrong keys are scalars 11, 23, and 999.

`data/cohorts/evaluation_sets.json` fixes the 250 files of each evaluation set, and every result is reported on the files the guarded embedder admits.

## Paper claims, commands, and outputs

| Paper | Command | Output |
|---|---|---|
| Table 2; admitted files (1,537 of 1,750); AST validity; clean recovery; wrong keys; §6.5 generated code; supplement cross-dataset and generated-code tables | `python experiments/run_main.py cohorts` (1 min) | `results/main/cohorts.json` |
| §6.2 random per-site corruption (7.6% to 83.9% at 10%, 47.8% at 20%, 9.2% at 30%); supplement graduated table | `python experiments/run_main.py graduated` (1 min) | `results/main/graduated.json` |
| Latency (33 to 82 ms embedding, 11 to 23 ms detection) | `python experiments/run_main.py timing` | `results/main/timing.json` |
| Corollary 1 (full canonicalization leaves no label); §6.2 carrier-free insertions and import reordering (99.2% to 100%) | `python experiments/run_edits.py` (20 s) | `results/edits/edits_summary.json` |
| §6.1 false matches: 0 of 35,551 unmarked files at t = 2, 4, and 8; random registry labels (1,954 distinct labels, under 0.05%) | `python experiments/run_null.py` (3 min) | `results/null/null_summary.json` |
| Abstract and §6.1 behavior: all 1,299 tested programs keep their output; 1,013 of 1,013 passing programs still pass | `python experiments/run_behavior.py cohorts --codenet-io DIR` (1 min) | `results/behavior/behavior_cohorts_summary.json` |
| §6.6 behavior-preserving rewrites (186 of 230 for GPT-4.1, none keeps the label); supplement rewriting table | `python experiments/run_behavior.py rewrites --codenet-io DIR` (20 s) | `results/behavior/behavior_rewrites_summary.json` |
| §6.2 formatters and linters (black and ruff format keep every label; default ruff fixes and autopep8 at least 92.4%) | `python experiments/run_tooling.py --tools DIR --scratch DIR` (2 min) | `results/tooling/tooling_summary.json` |
| §6.1 repository capacity (60% of PyPI modules reach 32 bits) | `python experiments/run_pypi.py capacity --repos DIR` (2 min) | `results/pypi/capacity_summary.json` |
| §6.2 real commits (74% of 1,286; 99.6% for the 59% that keep every carrier) | `python experiments/run_pypi.py commits --repos DIR` (1 min) | `results/pypi/commits_summary.json` |
| §6.1 CodeNet coverage (35,015 eligible files are 24% of 143,683 parseable submissions) | `python experiments/run_denominator.py --codenet DIR` (20 s) | `results/denominator/denominator.json` |
| Table 3 and the supplement baseline tables: SrcMarker-Py on shared files | `python experiments/run_srcmarker.py` (5 min, needs `requirements-srcmarker.txt`) | `results/srcmarker/shared_<set>.json` |
| Table 3 ACW column | stored aggregates, one 250-file sample per set | `results/baselines/acw/` |
| §6.4 STONE and the supplement STONE table | `python experiments/stone_metrics.py` | `results/stone/stone_metrics.json` |
| §4 operand_order share of structural sites (31%) | `python experiments/channel_share.py` | `results/main/channel_share.json` |
| §6.6 LLM rewriting survival (0.0% to 32.8%) | stored, from code of the submission-time embedder | `results/baselines/llm_rewriting/` |
| All paper and supplement tables in LaTeX | `python experiments/make_tables.py` | `results/tables/tables.tex` |

`run_srcmarker.py`, `channel_share.py`, and `make_tables.py` read `results/main/cohorts.json`, so run `run_main.py cohorts` first when regenerating from scratch. Latency depends on the machine, so `results/main/timing.json` keeps the measurement reported in the paper.

## External inputs

These inputs are not redistributed, and the scripts take their location as an argument.

| Input | Used by | How to obtain |
|---|---|---|
| Project CodeNet test inputs, `derived/input_output/data` | `run_behavior.py --codenet-io` | [Project CodeNet](https://github.com/IBM/Project_CodeNet) |
| Project CodeNet submissions, `data` | `run_denominator.py --codenet` | Project CodeNet |
| Ten PyPI library repositories at pinned commits | `run_pypi.py --repos` | `python experiments/run_pypi.py clone --repos DIR` clones them and checks out the commits in `experiments/pypi_libraries.json` |
| ruff 0.17.2, black 26.10.1, autopep8 2.3.2 | `run_tooling.py --tools` | `pip install -r requirements-tooling.txt` in a separate environment, then pass its `bin` directory |

`run_null.py` and `stone_metrics.py` need numpy (`requirements-experiments.txt`).

## Baselines

SrcMarker-Py runs offline from the released checkpoint. STONE's metrics are recomputed from its stored generation scores, and fresh generation needs the model download. ACW needs a Sourcery account. See [baselines/README.md](../baselines/README.md) for each adapter's settings and limits.
