# Baselines

Code and settings for the three systems we compare against in the CCS paper.

## Layout

```
baselines/
├── ACW/
│   ├── acw_baseline_full.py     — 45-rule fixed-point pipeline
│   └── ACW_settings.md          — parameters and deviations
├── SrcMarker/
│   ├── srcmarker_python_v3.py   — BiGRU + train + eval
│   ├── srcmarker_fpr.py         — false-positive-rate measurement
│   ├── prepare_srcmarker_train.py — build training data from CodeNet
│   ├── tree_sitter_compat.py    — legacy Java tree-sitter shim (unused by the Python port)
│   └── SrcMarker_settings.md    — parameters, training, Python-port deviations
└── STONE/
    ├── eval_stone_attacks.py    — STONE evaluation with our 11-attack suite
    ├── watermark/               — STONE algorithm (MarkLLM-derived, with 3 bug fixes)
    │   ├── base.py, auto_watermark.py
    │   └── stone/stone.py       — the fixed STONE implementation
    ├── utils/                   — TransformersConfig + helpers
    ├── visualize/               — DataForVisualization (base.py dependency)
    ├── exceptions/              — AlgorithmNameMismatchError (stone.py dependency)
    ├── results/stone_final_n5.json — 164 problems × 5 samples, AUROC 0.869
    └── STONE_settings.md        — parameters, the three implementation fixes, final AUROC table
```

STONE source is derived from MarkLLM with three critical bug fixes (see [STONE/STONE_settings.md](STONE/STONE_settings.md)). The eval script imports canonical attacks from `eval/evaluation_mc_codenet.py` so that STONE faces the same attack suite as all other baselines. Requires `pip install evalplus` for the HumanEval+ dataset loader.

## Running the baselines

Each script resolves the repo root from its own file location, so you can launch them from anywhere. Common invocations:

```bash
# ACW sweep
python3 baselines/ACW/acw_baseline_full.py --data data/D56.json --samples 250 \
    --out results/sweep --prefix acw_D56

# SrcMarker-Py eval
python3 baselines/SrcMarker/srcmarker_python_v3.py --mode eval \
    --ckpt baselines/SrcMarker/ckpts/srcmarker_v3/best.pt \
    --data data/D56.json --out results/srcmarker_v3_D56.json

# SrcMarker-Py FPR
python3 baselines/SrcMarker/srcmarker_fpr.py \
    --ckpt baselines/SrcMarker/ckpts/srcmarker_v3/best.pt \
    --data data/D32.json
```

## Settings summary

| Settings note | Baseline | Type | Payload | Headline claim |
|---------------|----------|------|---------|---------------|
| [ACW/ACW_settings.md](ACW/ACW_settings.md) | ACW (Li et al., 2025) | Post-hoc, training-free | 0 bits | Collapses to 0% survival under any single structural transform |
| [SrcMarker/SrcMarker_settings.md](SrcMarker/SrcMarker_settings.md) | SrcMarker-Py (our port of Yang et al., 2024) | Post-hoc, neural | 4 bits | Degrades 89.8% (D32) → 59.1% (D152) due to 256-token input cap |
| [STONE/STONE_settings.md](STONE/STONE_settings.md) | STONE (Kim et al., 2025) | Generation-time | 0 bits | AUROC (filled after n=5 run completes) |

**Rule:** every baseline number in the paper must trace back either to a settings note here or to a result file listed in `../results/RESULTS_MANIFEST.md`.
