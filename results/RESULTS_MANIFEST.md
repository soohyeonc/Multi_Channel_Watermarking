# Results Manifest — Multi-Channel Spread-Spectrum Code Watermarking

Maps every paper table to its backing result file(s). All evaluations use the
strictly disjoint capacity-bucketed datasets: `D32` (32–39 bits), `D40` (40–55),
`D56` (56–87), `D88` (88–151), `D152` (≥152). Real LLM code is evaluated
through capacity-matched runs (`gpt41_matched`, `llama4_matched`).

**Last updated:** 2026-04-15
**Paper:** `paper/ccs_main.tex`

---

## Datasets (paper Table 3: `tab:datasets`)

| Dataset                    | Range          | Total files | Avg total bits | Source                          |
|----------------------------|----------------|-------------|----------------|---------------------------------|
| `data/D32.json`            | 32–39 bits     | 15,201      | 34.6           | CodeNet Python, disjoint bucket |
| `data/D40.json`            | 40–55 bits     | 12,308      | 45.6           | CodeNet Python, disjoint bucket |
| `data/D56.json`            | 56–87 bits     |  5,787      | 66.0           | CodeNet Python, disjoint bucket |
| `data/D88.json`            | 88–151 bits    |  1,419      | 101.7          | CodeNet Python, disjoint bucket |
| `data/D152.json`           | ≥152 bits      |    300      | 201.8          | CodeNet Python, disjoint bucket |
| `data/gpt41_matched.json`  | LLM-generated  |    268      | 92.1           | GPT-4.1, matched to 250 CodeNet problems |
| `data/llama4_matched.json` | LLM-generated  |    268      | 51.7           | Llama-4, matched to 250 CodeNet problems |

All evaluation cells use 250 sampled files (failures resampled).

---

## Paper table → result file mapping

### Table 4: FPR (`tab:fpr`) and Table 5: Fidelity (`tab:fidelity`)

- Per-configuration FPR runs: `results/ours/fpr/fpr_*.json`
- Per-configuration fidelity runs: `results/ours/fidelity/fid_*.json`
- Aggregate: 0/1,750 false positives, 100% AST validity across all 7 datasets × 250 = 1,750 watermarked files.

### Table 6: Main robustness (`tab:main_results`)

| Column                | Source file                                       |
|-----------------------|---------------------------------------------------|
| $t{=}2$ ($D_{32}$)    | `results/ours/attack_sweep/compact_t2_D32_summary.json`       |
| $t{=}4$ ($D_{40}$)    | `results/ours/attack_sweep/compact_t4_D40_summary.json`       |
| $t{=}8$ ($D_{56}$)    | `results/ours/attack_sweep/compact_t8_D56_summary.json`       |
| $t{=}2$ ($D_{88}$)    | `results/ours/attack_sweep/compact_t2_D88_summary.json`       |
| $t{=}2$ ($D_{152}$)   | `results/ours/attack_sweep/compact_t2_D152_summary.json`      |

### Table 7: Graduated per-site attack (`tab:graduated`)

- `results/ours/graduated/graduated_compact_t2_D{32,40,56,88,152}.json`

### Table 8: Capacity distribution (`tab:distribution`)

Computed from per-file `n_total_bits` in `results/ours/attack_sweep/compact_t2_D{32,40,56,88,152}_results.csv`.

### Table 9: Cross-dataset (`tab:crossdataset`)

Same as Table 6's $t{=}2$ columns for every dataset:
`results/ours/attack_sweep/compact_t2_D{32,40,56,88,152}_summary.json`

### Table 10: LLM rewriting attack (`tab:llm`)

- `results/baselines/llm_rewriting/llm_8ch_t8_{gpt35,gpt4omini,gpt41,qwen25,qwen3}_summary.json`

Attack: each LLM rewrites the watermarked code; the detector tries to recover the message from the rewritten version. Low survival confirms the information-theoretic barrier (Theorem `thm:impossible`).

### Table 11: Real LLM-generated code (`tab:llm_real`)

- GPT-4.1: `results/ours/attack_sweep/compact_t2_gpt41_matched_summary.json`
- Llama-4: `results/ours/attack_sweep/compact_t2_llama4_matched_summary.json`

### Table 12: Baseline comparison on D32 (`tab:baseline_attacks`)

| Method          | Source file                                   |
|-----------------|-----------------------------------------------|
| ACW             | `results/baselines/acw/acw_D32.json`                  |
| SrcMarker-Py    | `results/baselines/srcmarker/srcmarker_v3_D32.json`  |
| Ours ($t{=}2$)  | `results/ours/attack_sweep/compact_t2_D32_summary.json`   |

**SrcMarker-Py FPR (6.25%)**: measured by `baselines/srcmarker_fpr.py` on 2,000 unwatermarked D32 files (average across the 16 possible 4-bit target messages).

### Table 13: Cross-dataset baselines (`tab:baseline_datasets`)

- ACW: `results/baselines/acw/acw_D{32,40,56,88,152}.json`
- SrcMarker-Py: `results/baselines/srcmarker/srcmarker_v3_D{32,40,56,88,152}.json`
- Ours: `results/ours/attack_sweep/compact_t2_D{32,40,56,88,152}_summary.json`
- Plus LLM datasets: `results/ours/attack_sweep/compact_t2_{gpt41,llama4}_matched_summary.json`

### Table 14: STONE comparison (`tab:stone`) — _pending evaluation_

### Table 15: Ablation — per-channel capacity (`tab:ablation_channel`)

Derived from per-channel average site counts in `results/ours/attack_sweep/compact_t8_D56_summary.json` (field `avg_per_channel`).

### Table 16: Key-space scaling (`tab:keyspace`)

Theoretical; key space scales with RS code curve prime `p` — no separate result file.

### Table 17: Efficiency (`tab:efficiency`)

- `results/ours/timing.json`

### Appendix Table 18 (`tab:app_acw_full`)

- ACW: `results/baselines/acw/acw_D{32,40,56,88,152}.json`
- Ours: `results/ours/attack_sweep/compact_t2_D{32,40,56,88,152}_summary.json`

### Appendix Table 19 (`tab:app_srcmarker_full`)

- SrcMarker-Py: `results/baselines/srcmarker/srcmarker_v3_D{32,40,56,88,152}.json`
- Ours: `results/ours/attack_sweep/compact_t2_D{32,40,56,88,152}_summary.json`

### Appendix Table 20: Full CodeNet sweep (`tab:app_sweep_codenet`)

All 19 configurations:
- compact $t{=}2$ × {D32, D40, D56, D88, D152}: `results/ours/attack_sweep/compact_t2_D*_summary.json`
- rs16   $t{=}2$ × {D40, D56, D88, D152}:        `results/ours/attack_sweep/rs16_t2_D*_summary.json`
- compact $t{=}4$ × {D40, D56, D88, D152}:       `results/ours/attack_sweep/compact_t4_D*_summary.json`
- rs16   $t{=}4$ × {D56, D88, D152}:             `results/ours/attack_sweep/rs16_t4_D*_summary.json`
- compact $t{=}8$ × {D56, D88, D152}:            `results/ours/attack_sweep/compact_t8_D*_summary.json`

### Appendix Table 21: Full LLM sweep (`tab:app_sweep_llm`)

All 10 configurations:
- compact $t \in \{2,4,8\}$ × {gpt41, llama4}: `results/ours/attack_sweep/compact_t*_{gpt41,llama4}_matched_summary.json`
- rs16 $t \in \{2,4\}$ × {gpt41, llama4}:      `results/ours/attack_sweep/rs16_t*_{gpt41,llama4}_matched_summary.json`

---

## Authoritative summary

The human-readable narrative summary (used to build the paper tables) is in:
`results/disjoint_summary.md`

It contains:
- Headline robustness table (recommended deployment per dataset)
- rs16 vs compact comparison
- LLM-generated validation with capacity-matched CodeNet rows
- Full 29-cell sweep matrix (CodeNet + LLM)
- FPR and fidelity on full datasets (not just 250-sample subsets)
- Graduated per-site attack across all (t, code, dataset) combinations
- Dataset statistics
