# Results manifest

The frozen per-file observations are the authority for attack counts. The release repairs two aggregate inconsistencies without changing any CSV outcome. See [corrections.json](corrections.json) and the original summaries in [legacy/](legacy/).

The exact `aaai_main_new.pdf` is identified by SHA-256 in [the paper claim registry](../artifacts/paper/aaai_main_new_claims.json). [AAAI_PAPER_AUDIT.md](AAAI_PAPER_AUDIT.md) regenerates all recovery cells in main Tables 2 and 3, five rewrite rates, and selected prose statistics. [The reproduction guide](../docs/AAAI_REPRODUCTION.md) records the remaining configuration, denominator, and historical-evidence limits. The paper's printed values do not override finalized observations.

Paths in historical JSON `config` fields describe the original workspace. Resolve `data_reranged/D*.json` to `data/D*.json`, matched datasets to `data/llm_generated/`, and old `ckpts/srcmarker_v3` paths to `artifacts/srcmarker_v3/`. LLM rewrite runs require the released mixed cohorts in `data/cohorts/`, not the obsolete broad path in their original config.

| Experiment | Canonical evidence | Reproduction entry point |
|---|---|---|
| Capacity buckets | `data/D32.json` through `data/D152.json` | `scripts/validate_release.py` checks IDs and counts |
| Matched LLM inputs | `data/llm_generated/*.json` | Same core evaluator with the selected JSON |
| Main robustness | `results/ours/attack_sweep/*_summary.json` and matching `*_results.csv` | `scripts/replay_results.py --all` |
| Graduated site corruption | `results/ours/graduated/*.json` and `.csv` | `eval/eval_graduated_attack.py` |
| Targeted false positives | `results/ours/fpr/fpr_*.json` | `eval/experiment_false_positive.py` |
| AST parsing validity | `results/ours/fidelity/fid_*.json` | `eval/experiment_fidelity.py` |
| Historical timing on older threshold inputs | `results/ours/timing.json`; original code mode and exact cohort are not recorded | `eval/experiment_timing.py` supports new, explicit measurements on the released buckets |
| LLM rewriting | `results/baselines/llm_rewriting/*_summary.json` and matching CSV | Stored-observation replay and separate cache-input audit through `scripts/replay_results.py --llm-only` |
| SrcMarker-Py | `results/baselines/srcmarker/srcmarker_v3_*.json` and `.csv` | Checkpoint inference through `baselines/SrcMarker/srcmarker_python_v3.py` |
| ACW | `results/baselines/acw/acw_*.json` | `baselines/ACW/acw_baseline_full.py` with external Sourcery access |
| STONE | `baselines/STONE/results/stone_final_n5.json` | Stored-score aggregation in `scripts/validate_release.py`; optional fresh model generation |

The 35 core sweep summaries cover five code settings over seven datasets. Six settings admit no rows; their absence of a CSV is intentional. The remaining 29 core pairs and five LLM rewrite pairs contain 7,793 finalized rows in total. Each attack's denominator counts only its nonblank CSV cells.

No-attack success is an admission condition for the core attack cohorts. SrcMarker attempts 250 inputs per dataset and reports fewer rows when embedding fails. These cohorts and the separate STONE generation dataset do not constitute a paired, equal-denominator comparison between all methods.

The LLM sweeps use the reconstructed `uniform_legacy` structural assignment rule. It reproduces all cached inputs and recorded multi-channel outcomes. The main sweeps use `coverage`. Applying that default rule to the LLM cohort produces 46 input differences per model, or 47 for Qwen2.5, and changes attack outcomes. The automatic replay selects the appropriate profile, while fresh evaluator runs require the explicit profile and fail on incompatible cache entries. The compatibility rule is empirically verified on the released cohort; the original implementation revision was not recovered.

The full file hashes are in [artifacts/manifest.json](../artifacts/manifest.json). [disjoint_summary.md](disjoint_summary.md) is generated from these canonical JSON files and retains the exact per-configuration denominators. Fresh run outputs belong in `run_outputs/` and do not replace the archived observations.
