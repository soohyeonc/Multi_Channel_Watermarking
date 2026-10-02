# Baseline implementations

These are the implementations used by this project. They are not all unmodified upstream releases. Settings documents disclose the adapters, parameters, and reproduction limits.

| Baseline | Released evidence | Requirements and interpretation |
|---|---|---|
| [SrcMarker-Py](SrcMarker/SrcMarker_settings.md) | Checkpoint, vocabulary, filtered training inputs, per-file attack outcomes | PyTorch; 4-bit Python adaptation with grouped structural transforms and a reserved naming vocabulary |
| [STONE](STONE/STONE_settings.md) | Generated code and scores; bundled MarkLLM-derived implementation | Saved-score aggregation is offline; fresh Qwen generation needs model and dataset downloads |
| [ACW](ACW/ACW_settings.md) | Aggregate attack outcomes and adapter | Sourcery account access, autopep8, libcst, and a pinned upstream helper |

The main [README](../README.md) gives commands from the repository root. The settings documents explain what is and is not an exact replay. Our core method and SrcMarker-Py recover payloads, whereas ACW and STONE detect watermark presence. Their metrics and denominators should remain explicit when reporting comparisons.
