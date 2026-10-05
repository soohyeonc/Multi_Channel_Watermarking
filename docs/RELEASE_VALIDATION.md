# Reproduction release validation

## Exact-PDF audit completed on 2026-10-06

The current [AAAI reproduction guide](AAAI_REPRODUCTION.md) audits `aaai_main_new.pdf` by its exact SHA-256. The [generated numerical map](../results/AAAI_PAPER_AUDIT.md) checks 120 entries, including two not-applicable cells, directly against frozen artifacts. It finds seven outdated Table 2 percentages and an incorrect count of SrcMarker structural wins. Configuration, denominator, training-data, capacity, and historical-timing differences remain documented in the guide. The manuscript was not modified.

The current run independently matched all 105,115 core and cached-LLM outcomes across 7,793 configuration rows and all 19,488 SrcMarker outcomes across 1,624 embedded rows. All 1,250 cached watermark inputs match regenerated text. The new checks on the seven explicit main-paper cohorts recovered the target and parsed successfully on all 1,750 files, with 0/1,750 target matches on plain sources and 0/1,750 under the wrong key. These negative controls are new validation, not recovered historical FPR records.

All 55 graduated-corruption aggregate cells matched across the five datasets. The parallel replay preserves the original seeded shuffle order and calls the unchanged historical corruption embedder. The original serial path also completed matching checks on the four smaller datasets; its redundant D152 run was stopped after the full parallel matrix passed. [The machine-readable report](../artifacts/validation/aaai_2026-10-06.json) retains per-file negative-control evidence, replay counters, source hashes, and the manuscript discrepancy status.

Ten regression tests passed. A clean export without the author working directories passed artifact validation and seven offline smoke entry points, regression tests, generated-summary and paper-audit checks, 123 sampled core outcomes, 75 sampled cached-LLM outcomes, seven per-file negative-control checks, 36 SrcMarker outcomes, and the graduated wrapper's 11 D32 cells. The full replays used the project environment; the clean export exercised smaller cohorts. All 170 pre-existing canonical input, result, checkpoint, and cache files covered by the preservation audit remained byte-identical to the starting commit.

The older validation record below establishes the general release's provenance and limitations. The exact-PDF audit adds explicit paper-cohort negative controls and graduated replay rather than interpreting those older partial checks as proof of every paper claim.

## General release validation from 2026-10-02

Validation date: 2026-10-02. Reference runtime: Python 3.12.14 on Linux x86_64. Neural inference uses PyTorch 2.5.1+cpu. Original project code is MIT-licensed; upstream and dataset notices are retained separately.

The release restores missing artifacts from the author working snapshot, fixes entry points and accounting, and makes historical configurations explicit. The original evaluation dataset files and every pre-existing per-file CSV remain byte-identical to starting commit `79cd3e686f0ca729592ab178baf1dc81825e5b01`.

## Validation results

The final core and cached-LLM replays matched all 105,115 recorded multi-channel outcomes across 7,793 configuration rows. The SrcMarker checkpoint replay independently matched 19,488 outcomes across 1,624 embedded rows. These row totals include the same source programs evaluated under different configurations; they are not counts of unique programs.

| Check | Outcome |
|---|---|
| Core sweep replay | [PASS](../artifacts/validation/core_replay.json), all 35 configurations, including six zero-admission cells; 6,543 rows and 86,365 outcomes match |
| LLM historical-profile replay | [PASS](../artifacts/validation/llm_replay.json), 1,250 rows and 18,750 outcomes; all cached watermark inputs match regenerated text byte for byte and all decode cleanly |
| SrcMarker checkpoint replay | [PASS](../artifacts/validation/srcmarker_replay.json), all seven datasets; 1,624 embedded rows and 19,488 outcomes match the archived CSVs |
| Aggregate consistency | PASS, 34 core/LLM JSON–CSV pairs with 7,793 rows and seven SrcMarker pairs with 1,624 rows |
| Stored STONE scores | PASS, 820 positive and 820 negative no-attack scores; recomputed AUROC 0.8690913146936348 |
| Dataset identity | PASS, 35,015 CodeNet IDs with no overlap between the five buckets |
| Regression tests | PASS, seven tests covering late-failure accounting, cache isolation, source/model binding, explicit API opt-in, service-failure handling, and historical assignment compatibility |
| Offline entry points | PASS, seven commands, including five small real experiment runs from an unrelated working directory, using Python without site packages and with no OpenAI key |
| Optional dependencies | PASS, fresh virtual environment and project Conda environment; `pip check` succeeds with the pinned lock and user-site packages disabled |
| SrcMarker training inputs | 20,000 training and 1,539 validation records restored; reconstructed training vocabulary matches the checkpoint vocabulary |
| Clean exported checkout | PASS, artifact validation, seven smoke commands, seven regression tests, generated-summary consistency, 123 core outcomes, 375 LLM outcomes, 288 SrcMarker outcomes, and both cached-LLM CLI entry points |

The exported checkout contained only public tracked and non-ignored release files, without Git metadata or the author's working tree. Its standard-library checks and core/LLM sample replays ran with `python -S`, while SrcMarker used the pinned optional dependencies. Both LLM CLI checks completed two saved rewrites without API generation. The full replays are CPU-intensive, particularly on the largest D152 source files. The quick-start sample commands provide a shorter installation check.

## Historical configuration recovered

Two differences were necessary for reproducibility.

First, archived experiments used the legacy GF(127) key with scalar 7. The library's current default is secp256k1. The release preserves that library default and makes the historical experiment curve explicit in the CLIs.

Second, the main sweeps use coverage-first structural assignment, while the LLM sweeps match a uniform structural-assignment rule. The compatibility rule was reconstructed from archived marked inputs. It keeps the variable assignment unchanged and assigns structural sites over all codeword positions without first filling positions uncovered by variables. It reproduces every cached marked input and every recorded outcome across the five released LLM cohorts. The original implementation revision was not recovered, so this is a verified reconstruction over these artifacts, not a claim to have found the original source snapshot.

Using the default coverage-first rule for those LLM cohorts changes 46 cached inputs for each GPT model and Qwen3, and 47 for Qwen2.5. Across the five cohorts, 231 input bindings and 489 recorded outcomes differ, as recorded in the [incompatible-profile diagnostic](../artifacts/validation/llm_coverage_diagnostic.json). This is why the release selects `uniform_legacy` for those experiments. The evaluator now rejects a cache whose exact marked input does not match the selected configuration.

This distinction matters when describing the research. The LLM results belong to the historical uniform-assignment configuration; the main robustness and FPR results belong to their explicitly recorded configurations. Do not report them as measurements of one unchanged assignment rule.

Python version also matters. Python 3.10 changed 53 SrcMarker D32 per-attack decisions relative to the archive. Python 3.12 reproduces all seven SrcMarker cohorts exactly. The environment disables user-site packages so unrelated packages in a local Python installation cannot change dependency resolution.

## Corrections and preserved evidence

The old evaluator incremented aggregate counters before the entire per-file row had completed. Later failures could leave successes in the JSON with no corresponding CSV row. The repaired evaluator commits counters only when the row is complete, and a regression test injects that late failure.

Only two archived summaries needed reconciliation: `compact_t8_D56_summary.json` and `llm_8ch_t8_qwen25_summary.json`. [corrections.json](../results/corrections.json) records every changed counter and the authoritative CSV hash. Original summaries remain in `results/legacy/`. No per-file observation, input dataset, or model checkpoint was altered to obtain agreement.

The [results summary](../results/disjoint_summary.md) is generated from the reconciled artifacts. The checksum manifest covers source code, data, models, caches, license bundles, dependency files, and CI configuration. Regenerating that manifest is an explicit maintainer action, not part of an ordinary replay.

## Limits of this validation

- The complete multi-channel attack sweeps, cached LLM outcomes, and SrcMarker checkpoint outputs were checked. The older `orig_` comparator columns were checked for aggregate consistency and exercised in integration tests, but not exhaustively replayed.
- Full neural retraining and fresh provider generation were not performed. Closed-model outputs are supplied as caches. Training seeds and current provider model names do not guarantee identical future outputs.
- STONE validation recomputes metrics from stored scores and checks the optional entry point. It does not repeat Qwen generation. The historical model revision was not recorded. The project-specific changes to STONE are disclosed in its settings file.
- ACW dependencies and its pinned helper were checked. An authenticated Sourcery evaluation was not rerun. The service is external, and the historical server version and per-file ACW outputs were not archived.
- FPR, fidelity, graduated-attack, and timing CLIs were exercised on small inputs. Their complete historical matrices were not rerun. Historical timing entries refer to older threshold datasets and omit their code-mode field; they are not relabeled as timings on the released disjoint buckets.
- CodeSearchNet source attribution is partial. AST matching recovered candidate locations for 20,298 of 21,539 training/validation rows; some have multiple candidates. The complete original Python repository-license archive is retained, and the root MIT license does not relicense the training snippets.

No API key, local `.env`, private paper draft, raw author working directory, or virtual environment is included. No commit, push, or publication was performed. [Prepared Git commands](COMMIT_COMMANDS.md) stage only the reviewed release paths.
