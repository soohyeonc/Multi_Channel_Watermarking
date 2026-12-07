# Baseline implementations

These are the baseline implementations used in the paper. They are not all unmodified upstream releases, and each settings document discloses the adapter, its parameters, and its reproduction limits.

| Baseline | Released evidence | Requirements and interpretation |
|---|---|---|
| [SrcMarker-Py](SrcMarker/SrcMarker_settings.md) | Checkpoint, vocabulary, training inputs; per-file outcomes in `results/srcmarker/` | PyTorch; 4-bit Python adaptation with grouped structural transforms and a reserved naming vocabulary |
| [STONE](STONE/STONE_settings.md) | Generated code and scores; bundled MarkLLM-derived implementation | `experiments/stone_metrics.py` recomputes the metrics offline; fresh generation needs model and dataset downloads |
| [ACW](ACW/ACW_settings.md) | Aggregate attack outcomes in `results/baselines/acw/` and the adapter | Sourcery account access, autopep8, libcst, and a pinned upstream helper |

Run commands from the repository root. Our method and SrcMarker-Py recover a payload, whereas ACW and STONE detect watermark presence, so comparisons keep each metric and denominator explicit.
