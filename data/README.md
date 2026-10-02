# Data and artifact provenance

The released JSON files are frozen inputs. Do not rebuild their contents from a moving upstream dataset when reproducing the archived observations. `artifacts/manifest.json` records the exact bytes and SHA-256 hashes. New data versions and fresh experiments belong outside the archived result directories until explicitly designated as a replacement research dataset.

## Evaluation inputs

| File | Records | Description |
|---|---|---|
| `D32.json` | 15,201 | CodeNet Python capacity bucket, 32–39 bits |
| `D40.json` | 12,308 | CodeNet Python capacity bucket, 40–55 bits |
| `D56.json` | 5,787 | CodeNet Python capacity bucket, 56–87 bits |
| `D88.json` | 1,419 | CodeNet Python capacity bucket, 88–151 bits |
| `D152.json` | 300 | CodeNet Python capacity bucket, at least 152 bits |
| `llm_generated/gpt41_matched.json` | 268 | Frozen GPT-4.1-generated inputs |
| `llm_generated/llama4_matched.json` | 268 | Frozen Llama-4-generated inputs |

The five CodeNet buckets contain 35,015 distinct submission IDs with no ID overlap. IDs retain the `problem/submission` structure from [Project CodeNet](https://github.com/IBM/Project_CodeNet). ID disjointness is not a proof that no two source programs are near-duplicates. Capacity is measured by this project's preprocessing and site extraction; it is not a guarantee that every input embeds and decodes successfully.

The JSON shape is `{file_id: source_string}` in insertion order. That order affects sequential admission and seeded shuffling, so preserve it. The matched-model files are released outputs for offline evaluation; the complete original provider-generation environment is not archived.

CodeNet data retains CDLA-Permissive-2.0 terms, with the [license text](../LICENSES/CodeNet-CDLA-Permissive-2.0.txt) included. This data license is distinct from the Apache license of CodeNet's tooling repository. The [CodeNet supplementary datasheet](https://openreview.net/attachment?id=6vZVBkCDrHT&name=supplementary_material) identifies the dataset terms.

## LLM rewrite cohorts and caches

For each model, `cohorts/llm_<name>.json` contains the exact 250 original sources referenced by the finalized result CSV. `artifacts/llm_rewriting/<name>.json` contains the corresponding watermarked and rewritten code. Input and output source text was preserved when recovering the caches. The `original_file` metadata was normalized to the released dataset ID.

| Name | Historical model string | D56 / D88 / D152 rows |
|---|---|---|
| `gpt35` | `gpt-3.5-turbo` | 72 / 159 / 19 |
| `gpt4omini` | `gpt-4o-mini` | 72 / 159 / 19 |
| `gpt41` | `gpt-4.1` | 72 / 159 / 19 |
| `qwen25` | `qwen2.5-coder:32b` | 73 / 158 / 19 |
| `qwen3` | `qwen3-coder:30b` | 72 / 159 / 19 |

The Qwen2.5 source cache contained three additional attempts not present in the final CSV. Only its 250 finalized observations are included. These are mixed-capacity cohorts and should not be described as D56-only evaluations. Python 3.12 and the reconstructed `uniform_legacy` assignment profile reproduce all 1,250 cached watermark inputs byte for byte. The default `coverage` profile differs on 46 inputs per model, or 47 for Qwen2.5. The old cache loader did not enforce input binding; the repaired evaluator does. Both the compatibility rule and its verification scope are disclosed in [release validation](../docs/RELEASE_VALIDATION.md).

## SrcMarker-Py training artifacts

The recovered `best.pt` and `vocab.json` are unchanged author artifacts. The stored checkpoint arguments request at most 20,000 eligible training snippets and 2,000 eligible validation snippets. Applying the original loader to the preserved author files selects **20,000 training and 1,539 validation snippets**. The raw author files contain 140,757 and 10,000 records, respectively. Their hashes and the selection rule are recorded in `artifacts/srcmarker_v3/training_provenance.json`.

The released `train.json.gz` and `val.json.gz` preserve those selected sources and their order, with stable local row IDs and deterministic gzip headers. The training vocabulary rebuilt after the seed-42 shuffle matches the checkpoint vocabulary. These inputs originate from CodeSearchNet Python; they are not CodeNet evaluation examples. This does not by itself prove the absence of near-duplicate code across collections.

CodeSearchNet source snippets retain the terms of their original repositories. The [CodeSearchNet license instructions](https://github.com/github/CodeSearchNet#licenses) distinguish dataset source-code licenses from the MIT license of CodeSearchNet's own tools. See [third-party notices](../THIRD_PARTY_NOTICES.md) for the release's attribution material.

## STONE observations

`baselines/STONE/results/stone_final_n5.json` retains generated code and scores from 164 HumanEval+ tasks with five samples per task. The no-attack score lists contain 820 positive and 820 negative scores before any exclusions. Aggregation explicitly excludes missing scores and reports the resulting denominators. Model weights and HumanEval+ tests are not bundled. The historical model revision was not recorded, so the saved generations are the replay source of truth.
