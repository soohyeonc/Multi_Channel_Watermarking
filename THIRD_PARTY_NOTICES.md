# Third-party notices

The root [MIT license](LICENSE) covers original project code. It does not replace the licenses of bundled third-party implementations or source datasets. Model-provider services and downloaded weights have their own terms.

| Material | Origin and terms |
|---|---|
| SrcMarker-derived adaptation | [YBRua/SrcMarker](https://github.com/YBRua/SrcMarker), source checkout revision `2fb71cf816c12b0b07bb4d84dbe44ca0816662eb`; MIT notice retained in [LICENSES/SrcMarker-MIT.txt](LICENSES/SrcMarker-MIT.txt) |
| Bundled STONE/MarkLLM files | [inistory/STONE-watermarking](https://github.com/inistory/STONE-watermarking), source checkout revision `bb5d809c0c494a219411e861f2313cca2b9fd7b4`; existing source headers and [Apache-2.0 license](LICENSES/MarkLLM-Apache-2.0.txt) retained |
| CodeNet source examples | [IBM Project CodeNet](https://github.com/IBM/Project_CodeNet); [CDLA-Permissive-2.0 data terms](LICENSES/CodeNet-CDLA-Permissive-2.0.txt) |
| CodeSearchNet training snippets | Original source repositories retain their individual licenses; repository notices from the original Python dataset archive are preserved in [LICENSES/CodeSearchNet-Python-source-licenses.json.gz](LICENSES/CodeSearchNet-Python-source-licenses.json.gz) |
| ACW helper | Downloaded separately from [Noelle1831-k/ACW](https://github.com/Noelle1831-k/ACW) at revision `2236dc304478a31fe7cc7cc393527375024428db`; no upstream license file was found in that checkout, so the helper is excluded from this distribution and from this project's MIT grant |
| Sourcery, PyTorch, Transformers, EvalPlus, and other optional packages | Installed from their package distributions with their own license metadata; not relicensed by this project |

The STONE adaptation changes the prefix length, score denominator, and generation-time syntax gate, and uses project-specific generation settings. See [the STONE settings](baselines/STONE/STONE_settings.md). The SrcMarker adaptation changes language-specific transforms, naming representation, tokenizer, and pooling. See [the SrcMarker settings](baselines/SrcMarker/SrcMarker_settings.md).

CodeSearchNet's [license documentation](https://github.com/github/CodeSearchNet#licenses) identifies the dataset's `python_licenses.pkl` as its repository-license archive. The release converts that plain-data mapping to compressed JSON, preserving the license strings and original paths without requiring readers to load a pickle. [Conversion provenance](LICENSES/CodeSearchNet-provenance.json) records the mirror revision, original member hash, and verification limits. The mirror was used because the original S3 download returned an access error.

The filtered training snapshots retain the historical preprocessed source strings. The [attribution index](artifacts/srcmarker_v3/source_attribution.json) records candidate upstream locations found by AST matching after removing docstring statements. Some records remain unmatched and some have multiple candidates; this index must not be read as complete or unique original-source attribution. The complete Python license archive is retained instead of assigning an inferred single license to those snippets.

The released LLM caches and matched-generation files are research observations, with no provider credentials or model weights. Their inclusion does not grant rights to the providers' trademarks, services, or model weights. HumanEval+ and Qwen weights are fetched separately for fresh STONE generation. Consult [data provenance](data/README.md) for the scope of the bundled datasets.
