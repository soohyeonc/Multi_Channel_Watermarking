# Multi-Channel Spread-Spectrum Code Watermarking

Research implementation of post-hoc watermarking for Python code. The core embeds a 24-bit identifier through variable naming and eight structural transformations, then recovers it with spread-spectrum voting and an error-correcting code. Embedding and detection use Python's standard library and require no model access or training.

This release includes frozen evaluation datasets, per-file observations, LLM rewrite caches, and the SrcMarker-Py checkpoint. Start with the offline checks below. [Validation status](docs/RELEASE_VALIDATION.md) distinguishes completed checks from experiments that require external services or fresh training.

For `aaai_main_new.pdf`, start with the [paper reproduction guide](docs/AAAI_REPRODUCTION.md) and [generated paper-to-result audit](results/AAAI_PAPER_AUDIT.md). The audit pins the exact PDF hash and maps 120 numerical entries to evidence. It finds eight numerical discrepancies, plus configuration and denominator differences documented in the guide. Replaying the archived results does not imply that every statement in that PDF is reproduced.

The experiments use two assignment profiles. The main sweeps use `coverage`, which fills uncovered codeword bits first. The LLM sweeps use `uniform_legacy`, a reconstructed compatibility rule that distributes structural votes over all codeword bits. Both profiles are explicit in the replay tools. The LLM rule reproduces all 1,250 cached inputs byte for byte and all 18,750 recorded attack outcomes. This verifies the released cohorts; it does not identify a missing original source-code revision.

## Install and check

Run commands from the repository root. Use Python 3.12.14 for historical reproduction. Python's AST unparsing differs across versions and changes SrcMarker inputs and LLM cache bindings.

```bash
conda env create -f environment.yml
conda activate multi_channel_watermarking
python scripts/validate_release.py --smoke
python -m unittest discover -s tests -v
python -S scripts/audit_paper.py --check
python scripts/replay_results.py --samples 10
```

The validator checks SHA-256 hashes, dataset disjointness, JSON/CSV counter agreement, stored STONE score aggregation, and seven offline entry points. The replay command regenerates watermarks and attacks for ten **saved D32 cohort rows**, then checks each recorded multi-channel outcome. It needs no API key, GPU, or third-party Python package. A successful replay exits with status zero and writes a report to `run_outputs/replay.json`.

For full core and cached LLM replay, omit the sample cap and select all configurations. `--workers` controls independent CPU processes.

```bash
python scripts/replay_results.py --all --workers 8 \
  --out run_outputs/full_replay.json
```

`PASS` means the selected outcomes match and no historical cache input differences were found. `PASS_WITH_CACHE_INPUT_DIFFERENCES` means outcome replay matched but historical cached inputs differ from regenerated watermarks. This status is not an end-to-end pipeline reproduction claim. `FAIL` means at least one outcome or execution check differed.

Optional dependencies are separated by baseline. The combined Linux CPU environment is frozen in [requirements-lock.txt](requirements-lock.txt). Install only what you need, or install that lock for all optional packages. GPU generation and training need an appropriate GPU-enabled PyTorch build instead of the CPU wheel.

```bash
python -m pip install -r requirements-srcmarker.txt
# Other options: requirements-llm.txt, requirements-stone.txt, requirements-acw.txt
```

## What the archived results measure

- The historical experiment key is `--curve legacy`, using GF(127), `a=2`, `b=7`, `G=(2,107)`, and `K=7`. The library default remains secp256k1. Selecting secp256k1 produces a different experiment and must not be compared as an exact replay of the historical scores. The legacy curve has order 101 and is not a deployment security key.
- The main sweeps use `--assignment coverage`. Archived LLM sweeps use `--assignment uniform_legacy`. Report LLM results with that profile rather than attributing them to the default assignment rule. The automatic replay selects the appropriate profile for each result family.
- Attack accuracy is exact recovery of the target label `gpt4`. The main evaluator keeps sampling until clean embedding and decoding succeed. Its 100% no-attack accuracy is therefore conditional on cohort admission, not a success rate over every input program.
- FPR files measure decoding to the particular target `gpt4`, with a separate denominator for each configuration. For example, `compact_t2_D32` records 0/11,023 on plain inputs and 0/11,023 under the wrong key. This is not a measured any-label false-positive rate or a calibrated universal bound.
- Fidelity checks Python AST parsing. It does not establish functional equivalence or test-suite correctness.
- `compact` is the compact binary linear code; `rs16` is Reed-Solomon over GF(16). Their redundancy and erasure properties differ.
- Two historical aggregate JSON files included observations absent from their finalized CSVs. [corrections.json](results/corrections.json) records the reconciled counts; originals are retained in `results/legacy/`. No archived per-file outcome was changed.

Use [the results manifest](results/RESULTS_MANIFEST.md) to locate evidence and [the results summary](results/disjoint_summary.md) for exact counts. The separate [paper audit](results/AAAI_PAPER_AUDIT.md) uses table numbers only for the PDF identified by its hash; the manuscript itself is not bundled.

## Run a new core evaluation

These commands write to `run_outputs/`, leaving the archived evidence intact. A new evaluator run samples according to its admission rules; `scripts/replay_results.py` instead uses the exact archived CSV cohort.

```bash
python eval/evaluation_mc_codenet.py \
  --data data/D32.json --code compact --t 2 --curve legacy \
  --samples 250 --no-llm --out run_outputs/attack_sweep --prefix compact_t2_D32

python eval/eval_graduated_attack.py \
  --data data/D32.json --code compact --t 2 --curve legacy \
  --samples 250 --seed 42 --out run_outputs/graduated

python eval/experiment_false_positive.py \
  --data data/D32.json --code compact --t 2 --curve legacy \
  --out run_outputs/fpr

python eval/experiment_fidelity.py \
  --data data/D32.json --code compact --t 2 --curve legacy \
  --out run_outputs/fidelity

python eval/experiment_timing.py \
  --data data/D32.json --code compact --t 2 --curve legacy \
  --samples 250 --out run_outputs/timing
```

The sweep writes a summary JSON, per-file CSV, and source-code JSON. Empty CSV cells mean an attack or original variable-only comparator was inapplicable. They are excluded from that column's denominator. Zero-admission configurations have a summary but no per-file observations. Timing values depend on the machine and are not expected to be bit-identical.

The stored `orig_` columns belong to the older variable-only diagnostic comparator. Their aggregate consistency is validated, but `replay_results.py` regenerates the `mc_` columns. SrcMarker has its own checkpoint replay command below.

## LLM rewriting without API calls

All five final 250-row rewrite cohorts and caches are included. They draw from D56, D88, and D152, rather than D56 alone. Replay regenerates the watermark with `uniform_legacy`, checks exact agreement with the archived input, applies the deterministic attacks, and decodes the saved LLM rewrite. The report retains input-binding and outcome checks separately.

```bash
python scripts/replay_results.py \
  --summary results/baselines/llm_rewriting/llm_8ch_t8_gpt41_summary.json \
  --out run_outputs/gpt41_replay.json

python scripts/replay_results.py --llm-only --workers 5 \
  --out run_outputs/llm_observations.json

python eval/evaluation_mc_codenet.py \
  --data data/cohorts/llm_gpt41.json --code compact --t 8 --curve legacy \
  --assignment uniform_legacy --samples 250 --extended-attacks \
  --llm-cache artifacts/llm_rewriting/gpt41.json --llm-model gpt-4.1 \
  --out run_outputs/llm_rewriting --prefix llm_gpt41
```

For evaluator runs, cache entries are bound to both the file ID and exact regenerated input. Missing entries require explicit API opt-in. Incompatible entries always fail. Selecting `coverage` for these historical caches produces input and outcome mismatches; see the profile audit in [release validation](docs/RELEASE_VALIDATION.md).

Other cache names are `gpt35`, `gpt4omini`, `qwen25`, and `qwen3`. Their exact historical model strings and cohort membership are documented in [data/README.md](data/README.md).

Fresh generation requires `--allow-api`, optional dependencies, and service access. Use a **new cache path** under `run_outputs/` and provide `OPENAI_API_KEY` through your environment for OpenAI models. Qwen requests use a local Ollama server. No credentials are bundled. Provider changes mean fresh outputs need not reproduce the archived text. The optional OpenAI client uses the [documented SDK client interface](https://developers.openai.com/api/docs/guides/conversation-state).

## Baselines

### SrcMarker-Py

The recovered checkpoint and vocabulary are in `artifacts/srcmarker_v3/`. This is the project's Python adaptation of SrcMarker, with disclosed architectural and transformation differences. See [its settings](baselines/SrcMarker/SrcMarker_settings.md) before interpreting the comparison.

```bash
python -m pip install -r requirements-srcmarker.txt
OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 python baselines/SrcMarker/srcmarker_python_v3.py \
  --mode eval --ckpt artifacts/srcmarker_v3/best.pt \
  --data data/D32.json --samples 250 --seed 42 \
  --out run_outputs/srcmarker/D32.json

python baselines/SrcMarker/srcmarker_fpr.py \
  --ckpt artifacts/srcmarker_v3/best.pt --data data/D32.json --samples 2000

# Compare every archived SrcMarker outcome across all seven datasets.
python scripts/replay_srcmarker.py --workers 4
```

For retraining, the frozen filtered CodeSearchNet inputs and recovered training configuration are documented in the settings file. The checkpoint supports inference without retraining. A training seed alone does not guarantee identical neural weights across software and hardware configurations.

### STONE

Stored generated code and scores for 164 HumanEval+ problems, with five samples per problem, are in `baselines/STONE/results/stone_final_n5.json`. The standard-library validator recomputes the stored no-attack AUROC of 0.8691. It does not regenerate the model outputs. [STONE settings](baselines/STONE/STONE_settings.md) disclose the implementation changes and generation parameters.

```bash
python -m pip install -r requirements-stone.txt
python baselines/STONE/eval_stone_attacks.py \
  --n_samples 5 --seed 42 --gamma 0.5 --delta 2.0 \
  --prefix_length 1 --max_new_tokens 512 \
  --out run_outputs/stone/stone_final_n5.json
```

Fresh generation downloads Qwen2.5-Coder-3B-Instruct and HumanEval+ and is substantially more expensive than stored-score aggregation. A GPU is recommended. The historical model revision was not recorded; fresh generation is not promised to match the saved outputs exactly.

### ACW

ACW requires Sourcery access, autopep8, libcst, and an upstream AST helper. The helper downloader pins and verifies the upstream file and keeps it outside the distributed source tree. Missing tools and service failures stop execution.

```bash
python -m pip install -r requirements-acw.txt
python scripts/fetch_acw_helpers.py
python baselines/ACW/acw_baseline_full.py --check-dependencies
# Authenticate Sourcery using your own account before the evaluation.
python baselines/ACW/acw_baseline_full.py \
  --data data/D32.json --samples 250 --out run_outputs/acw --prefix acw_D32
```

The dependency check verifies installed tools, not account authorization. See [ACW settings](baselines/ACW/ACW_settings.md) and the [upstream setup instructions](https://github.com/Noelle1831-k/ACW#quick-start). Historical aggregate results remain available without service access.

## Files and provenance

| Location | Purpose |
|---|---|
| `core/`, `eval/` | Embedding, detection, attacks, and experiment entry points |
| `data/` | Frozen evaluation inputs and exact LLM rewrite cohorts |
| `artifacts/` | Checkpoint, vocabulary, training inputs, rewrite caches, SHA-256 manifest |
| `results/` | Archived observations, reconciled summaries, and correction history |
| `baselines/` | Python adaptations and bundled STONE implementation |
| `scripts/`, `tests/`, `.github/workflows/` | Release validation, replay, and regression checks |
| `run_outputs/` | Ignored output location for new runs |

Original project code is released under [MIT](LICENSE). Third-party implementations and source datasets retain their own terms; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Check [data provenance](data/README.md) before redistributing derived inputs. The release does not bundle a paper PDF or claim a publication venue.
