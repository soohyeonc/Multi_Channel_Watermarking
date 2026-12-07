# Data

All inputs are frozen. The JSON files map `file_id` to source code in insertion order, and that order matters because evaluation sets and seeded shuffles depend on it.

## CodeNet capacity buckets and generated code

| File | Records | Description |
|---|---|---|
| `D32.json` | 15,201 | CodeNet Python files with 32 to 39 carrier bits |
| `D40.json` | 12,308 | 40 to 55 bits |
| `D56.json` | 5,787 | 56 to 87 bits |
| `D88.json` | 1,419 | 88 to 151 bits |
| `D152.json` | 300 | at least 152 bits |
| `llm_generated/gpt41_matched.json` | 268 | CodeNet problems solved by GPT-4.1 |
| `llm_generated/llama4_matched.json` | 268 | CodeNet problems solved by Llama-4-Maverick |

The five buckets hold 35,015 distinct submissions from [Project CodeNet](https://github.com/IBM/Project_CodeNet), with IDs kept in `problem/submission` form. Capacity is measured by this project's normalization and site extraction before the guards are applied, so a file's effective capacity under the guards can be lower. `experiments/run_denominator.py` reproduces how the buckets relate to all scanned submissions.

## Evaluation sets

`cohorts/evaluation_sets.json` lists the 250 files of each evaluation set in its fixed order, its redundancy `t`, and, per file, the rename attacks that do not apply because the file has too few variables. The sets are the five buckets at their Table 2 redundancy (`D32`, `D40` at t=4, `D56` at t=8, `D88`, `D152`), the t=2 variants `D40_t2` and `D56_t2` used by the cross-dataset analysis, and the two generated sets. Every result is reported on the files of a set that the guarded embedder admits.

## LLM rewriting inputs

`cohorts/llm_<model>.json` holds the 250 original sources of each rewriting cohort, and `../artifacts/llm_rewriting/<model>.json` holds the watermarked code and its rewrite. These caches were produced with the submission-time embedder before the guards were added, using the `uniform_legacy` assignment profile, as the paper's footnote states.

| Name | Model | D56 / D88 / D152 files |
|---|---|---|
| `gpt35` | `gpt-3.5-turbo` | 72 / 159 / 19 |
| `gpt4omini` | `gpt-4o-mini` | 72 / 159 / 19 |
| `gpt41` | `gpt-4.1` | 72 / 159 / 19 |
| `qwen25` | `qwen2.5-coder:32b` | 73 / 158 / 19 |
| `qwen3` | `qwen3-coder:30b` | 72 / 159 / 19 |

## SrcMarker-Py training data

`../artifacts/srcmarker_v3/train.json.gz` and `val.json.gz` hold the 20,000 training and 1,539 validation snippets selected from CodeSearchNet Python, in training order. `training_provenance.json` records their selection rule and hashes, and `best.pt` and `vocab.json` are the trained checkpoint.

## Licenses

CodeNet data is distributed under CDLA-Permissive-2.0 ([license](../LICENSES/CodeNet-CDLA-Permissive-2.0.txt)). CodeSearchNet snippets keep the licenses of their original repositories, recorded in `../LICENSES/`. See [third-party notices](../THIRD_PARTY_NOTICES.md).

CodeNet test inputs, used by `experiments/run_behavior.py`, are not redistributed. Download Project CodeNet and pass its `derived/input_output/data` directory.
