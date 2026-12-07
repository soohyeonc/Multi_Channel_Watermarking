# Multi-Channel Spread-Spectrum Code Watermarking

Code and data for the AAAI-27 paper *Multi-Channel Spread-Spectrum Code Watermarking* by Soohyeon Choi, Debin Gao, and Yue Duan. The supplementary material, with proofs and full result tables, is [docs/AAAI27_supplementary_material.pdf](docs/AAAI27_supplementary_material.pdf).

The method is a post-hoc, training-free watermark for Python code. It embeds a 24-bit provider-model label through variable-naming conventions and eight structural channels, such as `a < b` versus `b > a`. A keyed assignment spreads each codeword bit over many carrier sites, majority voting recovers the bits, and an outer code recovers erased positions. Type and binding guards restrict every rewrite to sites where it preserves behavior. Embedding and detection run on a CPU in tens of milliseconds and need no model access or training.

## Installation

```bash
conda env create -f environment.yml      # Python 3.12.14
conda activate multi_channel_watermarking
python -m unittest discover -s tests -v
```

The watermark core uses only the Python standard library. Python 3.12.14 is recommended for reproduction because `ast.unparse` output differs across Python versions, which changes the watermarked text. Optional requirement files cover the experiments, baselines, and tools.

## Usage

```python
from core.ecc import secp256k1_key
from core.watermarker_mc import MultiChannelWatermarker

wm = MultiChannelWatermarker(key=secp256k1_key(SECRET_SCALAR), t=2)   # guards are on by default
marked, manifest = wm.embed(source_code, 'gpt4')

result = wm.detect(marked)
result.success, result.recovered_name     # (True, 'gpt4')
```

`embed` raises `ValueError` when a file has too few carrier sites under the guards to carry the label. A label is at most four characters from `a-z`, `A-Z`, `0-9`, and `_`. Detection with any other key does not recover the label.

## Repository layout

| Path | Contents |
|---|---|
| `core/` | Watermark library: channels, guards, keyed assignment, compact code, and the GF(16) Reed-Solomon design |
| `eval/` | Attacks used in the evaluation, per-site corruption, and the LLM rewriting attack |
| `experiments/` | One script per experiment in the paper |
| `baselines/` | SrcMarker-Py, STONE, and ACW, each with a settings document |
| `data/` | CodeNet capacity buckets, LLM-generated code, evaluation sets, and rewriting inputs |
| `artifacts/` | SrcMarker-Py checkpoint and training data, and cached LLM rewrites |
| `results/` | Every result reported in the paper and supplement, plus the rendered tables |
| `docs/` | Supplementary material and the [reproduction guide](docs/REPRODUCE.md) |
| `tests/` | Unit tests |

## Reproducing the paper

[docs/REPRODUCE.md](docs/REPRODUCE.md) maps every table and number in the paper to the command that produces it and the result file it comes from. All experiments use the evaluation key of the replay configuration (`experiment_key('legacy', 7)`) with the guards on and the exact decoder. The main evaluation reruns in about a minute on a 128-core machine:

```bash
python experiments/run_main.py all
python experiments/make_tables.py          # writes results/tables/tables.tex
```

## Citation

```bibtex
@inproceedings{choi2027multichannel,
  title     = {Multi-Channel Spread-Spectrum Code Watermarking},
  author    = {Choi, Soohyeon and Gao, Debin and Duan, Yue},
  booktitle = {Proceedings of the AAAI Conference on Artificial Intelligence},
  year      = {2027}
}
```

## License

The project code is released under the [MIT license](LICENSE). Bundled datasets and third-party implementations keep their own terms; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
