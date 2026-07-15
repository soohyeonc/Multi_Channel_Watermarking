# Multi-Channel Spread-Spectrum Code Watermarking

Post-hoc, training-free watermarking for LLM-generated Python code. Embeds a **24-bit model identifier** into both **variable-naming conventions** (4 styles × 2 bits per variable) and **8 structural code patterns** (1 bit per site), recovered via **two-layer error correction** (spread-spectrum majority voting + algebraic code). Runs entirely from AST analysis — no model access, no GPU, no training data.

- Embed: < 150 ms · Detect: < 50 ms
- Payload: 24 bits (≈ 16.7 M unique IDs)
- False-positive rate: 0 / 1,750 (theoretical bound $1/2^{24}$)
- 100% no-attack accuracy across 7 datasets × 250 files = 1,750 watermarked files

## Repo layout

```
core/                      Library
  watermarker_mc.py           — primary multi-channel embed/detect
  rs_gf16.py                  — Reed-Solomon over GF(2^4), provable MDS (code='rs16')
  reed_solomon.py             — compact random binary linear code (code='compact')
  ast_utils.py                — variable extraction, convention detection, renaming
  channels.py                 — 8 structural channels + parallel tree walker
  ecc.py                      — keyed Fisher-Yates seeded by a secp256k1 point sequence
  message.py                  — 24-bit identifier ↔ symbol packing

eval/                      Evaluation scripts (our system)
  evaluation_mc_codenet.py     — main attack sweep (14 attacks, both code modes)
  eval_graduated_attack.py     — graduated per-site corruption
  experiment_fidelity.py       — AST-validity on full datasets
  experiment_false_positive.py — FPR: plain + wrong-key
  experiment_timing.py         — embed/detect ms
  attack_llm.py                — pre-cache LLM-rewriting attack (API-backed)

baselines/                 Reproducible prior-work reimplementations (see baselines/README.md)
  ACW/
    acw_baseline_full.py      — ACW (Sourcery-based post-hoc watermark)
    ACW_settings.md           — parameters and deviations
  SrcMarker/
    srcmarker_python_v3.py    — SrcMarker-Py (BiGRU 4-bit neural watermark)
    srcmarker_fpr.py          — empirical FPR measurement on unwatermarked code
    prepare_srcmarker_train.py — downloads + filters CodeSearchNet-Python for training
    tree_sitter_compat.py     — legacy Java tree-sitter shim (unused by the Python port)
    SrcMarker_settings.md     — parameters, training, Python-port deviations
  STONE/
    STONE_settings.md         — parameters + the three implementation fixes
                                  (STONE source lives outside the repo)

data/                      Disjoint capacity-bucketed CodeNet datasets
  D32.json, D40.json, D56.json, D88.json, D152.json
  llm_generated/
    gpt41_matched.json, llama4_matched.json

results/                   Paper-ready results (summary JSON + per-file CSV)
  RESULTS_MANIFEST.md         — maps every paper table to its backing result file
  disjoint_summary.md         — authoritative narrative summary
  ours/
    attack_sweep/             — compact/rs16 × t × dataset × attack
    graduated/                — graduated per-site corruption
    fpr/                      — false positive rate per config
    fidelity/                 — AST validity per config
    timing.json               — embed/detect ms
  baselines/
    acw/                      — ACW attack results per dataset
    srcmarker/                — SrcMarker-Py attack results per dataset
    llm_rewriting/            — LLM-as-attacker rewriting attack (5 attacker models)

paper/                     LaTeX source and compiled PDF
  ccs_main.tex, ccs_main.pdf — current CCS submission
  references.bib, acmart.cls
  figures/                   — overview.pdf, voting.pdf (rendered from PowerPoint)
```

## Install

```bash
pip install -r requirements.txt    # openai (LLM attack) + torch (SrcMarker-Py)
```

Core system needs only Python ≥ 3.10 (`ast`, standard library). `torch` is required only to train/evaluate the SrcMarker-Py baseline. `openai` is required only for the LLM-rewriting attack.

---

## Reproducing the paper

Every paper table is traceable to a result file — see [`results/RESULTS_MANIFEST.md`](results/RESULTS_MANIFEST.md). The sections below give the exact commands that produced those files.

### 1. No-attack + rename + structural attack sweep (Tables 5, 7, 9, 10)

Evaluates every attack (`no_attack`, `rename_{2,4,8,16,32}`, 8 structural channels) for a given (code, $t$, dataset).

```bash
# Our system on all 5 disjoint CodeNet datasets × (compact t=2/4/8, rs16 t=2/4)
#   — 19 configurations total. One example below; see Appendix Table 21 for the matrix.
python3 eval/evaluation_mc_codenet.py \
  --data data/D32.json --t 2 --code compact --samples 250 --no-llm \
  --out results/ours/attack_sweep/ --prefix compact_t2_D32

python3 eval/evaluation_mc_codenet.py \
  --data data/D40.json --t 2 --code rs16 --samples 250 --no-llm \
  --out results/ours/attack_sweep/ --prefix rs16_t2_D40

# LLM-matched datasets (Table 12 + Appendix 22)
python3 eval/evaluation_mc_codenet.py \
  --data data/llm_generated/gpt41_matched.json --t 2 --code compact \
  --samples 250 --no-llm --out results/ours/attack_sweep/ --prefix compact_t2_gpt41_matched

python3 eval/evaluation_mc_codenet.py \
  --data data/llm_generated/llama4_matched.json --t 2 --code compact \
  --samples 250 --no-llm --out results/ours/attack_sweep/ --prefix compact_t2_llama4_matched
```

Outputs:
- `<prefix>_summary.json` — aggregate accuracy per attack (the paper's numbers come from here)
- `<prefix>_results.csv` — per-file per-attack success/failure
- `<prefix>_code.json` — original + watermarked source (gitignored; 50 MB+ per config)

### 2. Graduated per-site corruption (Table 11)

Randomly flips 0%, 10%, 20%, …, 50% of individual embedding sites and reports detection accuracy.

```bash
# Run for each D32–D152 at compact t=2 (the paper configuration)
for DS in D32 D40 D56 D88 D152; do
  python3 eval/eval_graduated_attack.py \
    --data data/${DS}.json --t 2 --code compact --samples 250 \
    --out results/ours/graduated/ --prefix graduated_compact_t2_${DS}
done
```

### 3. False positive rate (Table 4, combined with fidelity)

Scans every file in the dataset (`--samples` is an upper bound) and checks:
(a) detection on unmodified code with the correct key, and
(b) detection on watermarked code with a different key.

```bash
for DS in D32 D40 D56 D88 D152; do
  python3 eval/experiment_false_positive.py \
    --data data/${DS}.json --t 2 --code compact \
    --out results/ours/fpr/ --prefix fpr_compact_t2_${DS}
done
# (repeat for rs16 and for t ∈ {4, 8} where applicable)
```

### 4. Fidelity (Table 4, combined with FPR)

Watermarks every file and checks that the output parses back to valid Python AST.

```bash
for DS in D32 D40 D56 D88 D152; do
  python3 eval/experiment_fidelity.py \
    --data data/${DS}.json --t 2 --code compact \
    --out results/ours/fidelity/ --prefix fid_compact_t2_${DS}
done
```

### 5. Embed/detect timing (Table 14)

```bash
python3 eval/experiment_timing.py \
  --data data/D32.json --t 2 --code compact --samples 250 \
  > results/ours/timing_D32_t2.json
# ...repeat for (D40, t=4) and (D56, t=8); or aggregate into one timing.json
```

### 6. LLM rewriting attack (Table 13)

An LLM (GPT-4.1, GPT-4o-mini, Qwen2.5/3-Coder, GPT-3.5-turbo) is given the watermarked code and asked to rewrite it. We then try to recover the 24-bit message from the rewritten version.

```bash
# Requires OPENAI_API_KEY (for GPT-*) or equivalent for Qwen models.
# First pre-cache the LLM outputs:
python3 eval/attack_llm.py \
  --data data/D56 --t 8 --model gpt-4.1 --samples 250 \
  --cache results/baselines/llm_rewriting/cache_t8_gpt41.json

# Then run the attack sweep with the cache attached:
python3 eval/evaluation_mc_codenet.py \
  --data data/D56.json --t 8 --code compact --samples 250 \
  --llm-cache results/baselines/llm_rewriting/cache_t8_gpt41.json \
  --llm-model gpt-4.1 \
  --out results/baselines/llm_rewriting/ --prefix llm_8ch_t8_gpt41

# Repeat for each attacker: gpt-4o-mini, gpt-3.5-turbo, qwen2.5-coder-32b, qwen3-coder-30b
```

### 7. ACW baseline (Tables 6, 7)

ACW uses 45 idempotent Sourcery transforms; detection is "does re-applying the rule set change the code?". We run the same 12-attack suite on it.

```bash
for DS in D32 D40 D56 D88 D152; do
  python3 baselines/acw_baseline_full.py \
    --data data/${DS}.json --samples 250 \
    --out results/baselines/acw/ --prefix acw_${DS}
done
```

### 8. SrcMarker-Py baseline (Tables 6, 7)

A 4-bit neural watermark (BiGRU encoder, max-pool aggregation). Requires training once, then evaluation on each dataset.

**Training (one-time, ~4 hours on a single GPU):**

```bash
# Step 1: prepare training data from CodeSearchNet-Python
python3 baselines/prepare_srcmarker_train.py        # writes data/srcmarker_{train,val}.json

# Step 2: train the BiGRU (20 epochs → val_acc = 91.47%)
python3 baselines/srcmarker_python_v3.py --mode train \
  --data data/srcmarker_train.json --val_data data/srcmarker_val.json \
  --out_dir ckpts/srcmarker_v3
```

**Attack evaluation (repeat per dataset):**

```bash
for DS in D32 D40 D56 D88 D152; do
  python3 baselines/srcmarker_python_v3.py --mode eval \
    --ckpt ckpts/srcmarker_v3/best.pt \
    --data data/${DS}.json --samples 250 \
    --out results/baselines/srcmarker/srcmarker_v3_${DS}.json
done
```

**SrcMarker-Py FPR (used in Table 13):**

```bash
python3 baselines/srcmarker_fpr.py \
  --ckpt ckpts/srcmarker_v3/best.pt \
  --data data/D32.json --samples 2000
# Prints avg FPR across the 16 possible 4-bit target messages.
# Expected: ≈ 6.25% (matches the 1/16 random-chance bound).
```

### 9. STONE baseline (Table 8)

STONE (Kim et al., 2025) is a generation-time watermarking scheme. We use Qwen2.5-Coder-3B-Instruct from STONE's official repo, generate watermarked code on 164 HumanEval+ problems (5 runs each), then apply our attack suite. See [baselines/STONE/STONE_settings.md](baselines/STONE/STONE_settings.md) for parameters and the three MarkLLM bug fixes we applied.

```bash
# Requires: pip install evalplus
python3 baselines/STONE/eval_stone_attacks.py \
  --samples 5 \
  --out results/baselines/stone/stone_final_n5.json
```


---

## Summary: paper table → command

| Paper table | Script | Results directory |
|---|---|---|
| 3 (datasets)         | — (computed from `data/*.json`)              | — |
| 4 (FPR + fidelity)   | `experiment_false_positive.py`, `experiment_fidelity.py` | `results/ours/fpr/`, `results/ours/fidelity/` |
| 5 (main robustness)  | `evaluation_mc_codenet.py`                   | `results/ours/attack_sweep/` |
| 6 (ACW / SrcMarker on $D_{32}$) | `acw_baseline_full.py`, `srcmarker_python_v3.py --mode eval`, `srcmarker_fpr.py` | `results/baselines/acw/`, `results/baselines/srcmarker/` |
| 7 (cross-dataset baselines) | same as Table 6                         | `results/baselines/{acw,srcmarker}/` |
| 8 (STONE comparison) | `baselines/STONE/eval_stone_attacks.py`      | `results/baselines/stone/` |
| 9 (real LLM code)    | `evaluation_mc_codenet.py` on `data/llm_generated/*` | `results/ours/attack_sweep/` |
| 10 (cross-dataset analysis) | `evaluation_mc_codenet.py`            | `results/ours/attack_sweep/` |
| 11 (graduated per-site)     | `eval_graduated_attack.py`            | `results/ours/graduated/` |
| 12 (capacity distribution)  | — (derived from `data/*.json`)        | — |
| 13 (LLM rewriting)   | `attack_llm.py` + `evaluation_mc_codenet.py` | `results/baselines/llm_rewriting/` |
| 14 (timing)          | `experiment_timing.py`                       | `results/ours/timing.json` |

See [`results/RESULTS_MANIFEST.md`](results/RESULTS_MANIFEST.md) for the exact file path backing every number in the paper, and [`results/disjoint_summary.md`](results/disjoint_summary.md) for the authoritative narrative summary.

## Paper

[paper/ccs_main.pdf](paper/ccs_main.pdf) — *Multi-Channel Spread-Spectrum Code Watermarking* (CCS submission).

## Citation

```bibtex
@inproceedings{multichannel2026,
  title  = {Multi-Channel Spread-Spectrum Code Watermarking},
  author = {Anonymous},
  year   = {2026},
  note   = {Under submission}
}
```
