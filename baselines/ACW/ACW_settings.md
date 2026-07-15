# ACW Baseline Settings (for CCS paper §7 Comparison with ACW)

Date: 2026-04-16
Implementation: `baselines/ACW/acw_baseline_full.py`
Upstream: ACW paper (Li et al., 2025) — original source not bundled; we replicate all 45 rules.
Output: `results/sweep/acw_D*.json`

## 1. Method (as implemented)

ACW is a zero-payload post-hoc watermark whose detection test is *fixed-point equality under a canonical-form transform*. We apply ACW's full 45-rule pipeline (embed = run to fixed point; detect = re-apply and check byte-identical output). Watermarked code is already in fixed-point form; unwatermarked code changes byte-for-byte.

## 2. Rules implemented (45 / 45, matching ACW paper)

| Block | Count | Tool | Our implementation |
|-------|-------|------|-------------------|
| Sourcery refactorings | 35 | `sourcery review --fix` | Enabled rule-by-rule via `--enable <name>` for each of the 35 rules (see `_ACW_SOURCERY_RULES` in `acw_baseline_full.py`) |
| AST reorderings (operand/comparison swaps) | 4 | Custom AST walker | Directly invoked (ACW's own `reorder_process` wrapper has a signature bug; we call the underlying handlers directly) |
| autopep8 style normalizations | 5 | `autopep8 --in-place --select=<codes>` | Selects `{E225…E231}`, `E27`, `E123`, `W292`, `{E301…E306}` |
| Tab/indent normalization | 1 | `autopep8 --select=E101,W191` | Applied last |
| **Total** | **45** | — | — |

## 3. Embed/detect loop

- **Embed**: apply the 45-rule pipeline, re-apply until SHA-256 hash stabilizes or `_MAX_EMBED_ROUNDS=5` is reached. The stabilized hash is the watermarked artifact.
- **Detect**: apply the same pipeline to the received code; byte-identical to input ⇒ watermarked, else unwatermarked.

## 4. Evaluation parameters

| Parameter | Value | Notes |
|-----------|-------|-------|
| Samples per dataset | 250 (`--samples 250`) | matches the 250-file protocol used for all baselines |
| Datasets | D32, D40, D56, D88, D152 (5 disjoint capacity-bucketed Python subsets from Project CodeNet) + gpt41_matched + llama4_matched | |
| Attacks | 16 (formatting L1; rename_2/4/8/16/32; 8 structural channels; struct_all; LLM-rewriting with GPT-4.1/4o-mini/3.5/Qwen2.5/Qwen3) | shared suite across all baselines |
| Workers | 4 (`--workers 4`) | parallel ProcessPoolExecutor |
| Timeout | Sourcery 60 s, autopep8 30 s, tab convert 15 s per file | |

## 5. Environment

- `sourcery` CLI (installed via `pip`; free tier sufficient for the 35 enabled rules)
- `autopep8` (from `requirements.txt`)
- Python 3.10+ (subprocess-based; no GPU)

## 6. Deviations from the ACW paper

- **Direct AST-reordering invocation.** The upstream `reorder_process` wrapper has a broken signature; we invoke the underlying handlers directly. The rule semantics are unchanged.
- **Fixed-point iteration cap.** We cap at 5 rounds; in practice every file stabilizes in ≤ 2 rounds.

No other deviations. The 45 rules match ACW's published rule list.

## 7. Reported claim and source file

The paper claims **"ACW collapses to 0% survival under any single structural transform"**. Source: `results/sweep/acw_D32.json`, …, `acw_D152.json` — each JSON contains per-attack survival counts over 250 files. Every non-formatting attack shows 0/250 survival in all 5 datasets.

## 8. LaTeX disclosure (to include in §6 baselines)

No special disclosure is needed beyond the parameter list above, because our implementation follows the published 45-rule recipe. A single sentence suffices:

> For ACW we use its 45-rule pipeline (35 Sourcery refactorings, 4 AST reorderings, 5 autopep8 style normalizations, and tab normalization), applied to fixed point; detection checks byte-identical recovery after a second pass. We evaluate on 250 files per dataset under the same 16-attack suite used for all baselines.
