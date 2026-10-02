# Commit the prepared reproduction release

Run these commands from the repository root after reviewing [release validation](RELEASE_VALIDATION.md). Nothing has been staged or committed automatically. The explicit path list includes only the curated release changes.

```bash
git add -- \
  .github/workflows/reproduce.yml \
  .gitignore \
  LICENSE \
  LICENSES/CodeNet-CDLA-Permissive-2.0.txt \
  LICENSES/CodeSearchNet-Python-source-licenses.json.gz \
  LICENSES/CodeSearchNet-provenance.json \
  LICENSES/MarkLLM-Apache-2.0.txt \
  LICENSES/SrcMarker-MIT.txt \
  README.md \
  THIRD_PARTY_NOTICES.md \
  artifacts/llm_rewriting/gpt35.json \
  artifacts/llm_rewriting/gpt41.json \
  artifacts/llm_rewriting/gpt4omini.json \
  artifacts/llm_rewriting/qwen25.json \
  artifacts/llm_rewriting/qwen3.json \
  artifacts/manifest.json \
  artifacts/srcmarker_v3/best.pt \
  artifacts/srcmarker_v3/source_attribution.json \
  artifacts/srcmarker_v3/train.json.gz \
  artifacts/srcmarker_v3/training_provenance.json \
  artifacts/srcmarker_v3/val.json.gz \
  artifacts/srcmarker_v3/vocab.json \
  artifacts/validation/core_replay.json \
  artifacts/validation/llm_coverage_diagnostic.json \
  artifacts/validation/llm_replay.json \
  artifacts/validation/srcmarker_replay.json \
  baselines/ACW/ACW_settings.md \
  baselines/ACW/acw_baseline_full.py \
  baselines/README.md \
  baselines/STONE/STONE_settings.md \
  baselines/STONE/eval_stone_attacks.py \
  baselines/SrcMarker/SrcMarker_settings.md \
  baselines/SrcMarker/prepare_srcmarker_train.py \
  baselines/SrcMarker/srcmarker_fpr.py \
  baselines/SrcMarker/srcmarker_python_v3.py \
  core/ecc.py \
  core/watermarker.py \
  core/watermarker_mc.py \
  data/README.md \
  data/cohorts/llm_gpt35.json \
  data/cohorts/llm_gpt41.json \
  data/cohorts/llm_gpt4omini.json \
  data/cohorts/llm_qwen25.json \
  data/cohorts/llm_qwen3.json \
  docs/COMMIT_COMMANDS.md \
  docs/RELEASE_PLAN.md \
  docs/RELEASE_VALIDATION.md \
  environment.yml \
  eval/attack_llm.py \
  eval/eval_graduated_attack.py \
  eval/evaluation_mc_codenet.py \
  eval/experiment_false_positive.py \
  eval/experiment_fidelity.py \
  eval/experiment_timing.py \
  requirements-acw.txt \
  requirements-llm.txt \
  requirements-lock.txt \
  requirements-srcmarker.txt \
  requirements-stone.txt \
  requirements.txt \
  results/RESULTS_MANIFEST.md \
  results/baselines/llm_rewriting/llm_8ch_t8_qwen25_summary.json \
  results/corrections.json \
  results/disjoint_summary.md \
  results/legacy/compact_t8_D56_summary.json \
  results/legacy/llm_8ch_t8_qwen25_summary.json \
  results/ours/attack_sweep/compact_t8_D56_summary.json \
  scripts/fetch_acw_helpers.py \
  scripts/replay_results.py \
  scripts/replay_srcmarker.py \
  scripts/summarize_results.py \
  scripts/validate_release.py \
  tests/test_release.py
git diff --cached --stat
git diff --cached --check
git diff --cached
git commit -m "Prepare reproducible watermarking release"
```

The release restores selected artifacts, adds separate licenses and source attribution, repairs evaluator accounting and execution, documents the two historical assignment profiles, and adds pinned environments and offline checks. It preserves every original evaluation dataset and per-file CSV. The two reconciled aggregate JSON files retain their previous versions under `results/legacy/`.

No push or publication command is included. The prepared commands do not change the remote repository.
