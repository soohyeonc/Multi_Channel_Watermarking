# Reproducing aaai_main_new.pdf

Audit dates: 2026-10-05 and 2026-10-06. The target PDF has SHA-256 `aa8cbc9fc35bc8c7cd3774354460e66be04e3388c9a474ba502896d843c1c2f8`. The paper and its source are unchanged and are not distributed here.

The repository supports reproduction of its frozen core, cached LLM, and SrcMarker observations and reaggregation of stored STONE scores. It cannot reproduce every number and methodological statement in this exact PDF. The [generated numerical audit](../results/AAAI_PAPER_AUDIT.md) maps 120 entries, of which 112 agree and eight differ. Seven discrepancies are in Table 2's compact t=8/D56 column. The eighth is Section 6.3's count of structural attacks on which SrcMarker-Py wins. Configuration, cohort, and historical-evidence issues below also require manuscript reconciliation.

The [completed validation evidence](../artifacts/validation/aaai_2026-10-06.json) records 105,115 matching core/cached-LLM outcomes, 19,488 matching SrcMarker outcomes, all 55 matching graduated-corruption cells, and the new 1,750-file clean, syntax, and negative-control checks. Its overall status explicitly retains the paper discrepancies.

## Run the checks

Use the repository root and the pinned Python environment. These commands use released frozen data. No benchmark program is executed, and the core checks require no API calls.

```bash
conda env create -f environment.yml
conda activate multi_channel_watermarking
python -S scripts/validate_release.py --smoke
python -m unittest discover -s tests -v
python -S scripts/summarize_results.py --check
python -S scripts/audit_paper.py --check

# Regenerate all 40 core and cached-LLM configurations.
python -S scripts/replay_results.py --all --workers 8 \
  --out run_outputs/aaai/full_replay.json

# Check clean recovery, AST validity, and negative controls on 1,750 fixed rows,
# and regenerate all 55 graduated-corruption aggregate cells.
python -S scripts/replay_paper_checks.py --workers 7 \
  --graduated-workers 4 \
  --out run_outputs/aaai/paper_checks

# Regenerate all seven SrcMarker evaluation datasets with the frozen checkpoint.
python -m pip install -r requirements-srcmarker.txt
python scripts/replay_srcmarker.py --workers 4 \
  --out run_outputs/aaai/srcmarker
```

`audit_paper.py --check` checks that the saved audit agrees with current evidence. It succeeds when the documented discrepancies are reproduced. `audit_paper.py --strict` instead exits nonzero while paper numbers differ. Supply `--pdf /path/to/aaai_main_new.pdf` to verify that a local PDF is the version audited here. No network or PDF parser is required because the manually transcribed claims are frozen in [aaai_main_new_claims.json](../artifacts/paper/aaai_main_new_claims.json).

For a short installation check, use `replay_results.py --samples 10`, `replay_paper_checks.py --checks negative --samples 1`, and `replay_srcmarker.py --datasets D32 --samples 30`. These capped commands do not constitute the full validation. CPU replay of the largest D152 files is substantially slower than the smaller buckets.

Graduated replay distributes files across workers while consuming random shuffles serially in the original percentage-major order. It calls the unchanged historical corruption embedder and checks every aggregate against the archive. `--graduated-workers` sets workers per dataset, so reduce it when CPU resources are limited. To check one full dataset directly, run `python -S scripts/replay_graduated.py --dataset D152 --workers 8 --out run_outputs/aaai/graduated_D152.json`.

## Paper-to-artifact map

| Paper location | Frozen evidence and executable check | Scope |
|---|---|---|
| Section 6.1, capacity pool | `data/D{32,40,56,88,152}.json`; `validate_release.py` | 35,015 disjoint CodeNet IDs, with the five exact bucket sizes |
| Table 2 and Section 6.2 | `compact_t2_D32`, `compact_t4_D40`, `compact_t8_D56`, `compact_t2_D88`, `compact_t2_D152` CSVs in `results/ours/attack_sweep`; `audit_paper.py`, `replay_results.py` | Final per-file outcomes, eligible-attack denominators, and seven corrected printed percentages |
| Table 3 and Section 6.3 | `results/baselines/{acw,srcmarker}` and `compact_t2_D32`; `audit_paper.py`, `replay_srcmarker.py` | SrcMarker inference and aggregate comparisons; ACW has no archived per-file outputs |
| Section 6.4 | `baselines/STONE/results/stone_final_n5.json`; `audit_paper.py` | Recompute AUROC and empirical TPR at FPR at most 1%, with tied scores handled together; no fresh model generation |
| Section 6.5 | `data/llm_generated` and `compact_t2_{gpt41,llama4}_matched` CSVs | Saved generated inputs and all recorded attacks; regeneration from providers is a different run |
| Section 6.6 | Five CSVs in `results/baselines/llm_rewriting`, exact cohorts and caches | All 1,250 cached inputs and 18,750 outcomes under `uniform_legacy` |
| Section 6.2, graduated corruption | Five JSON/CSV pairs in `results/ours/graduated`; `replay_paper_checks.py` | Exact first-250-input selection, seed 42, legacy key, and all 11 corruption levels |
| Section 6.1, clean recovery and negative controls | Main-table and generated-code CSV cohorts; `replay_paper_checks.py` | New explicit 1,750-row validation, including clean target recovery, parsing, plain-source matching, and wrong-key matching |
| Abstract and introduction, runtime | `results/ours/timing.json`; `eval/experiment_timing.py` | Historical timing aggregates only; the exact old timing cohort/configuration is not recoverable from this record |

## Differences requiring manuscript reconciliation

1. **Table 2 uses superseded aggregate counters.** The corrected t=8/D56 values are 16.3% for rename_16, 70.8% for aug_assign, 59.6% for compare_dir, 49.6% for equality_dir, 76.8% for list_comp, 30.0% for operand_order, and 74.4% for empty_coll. The [audit](../results/AAAI_PAPER_AUDIT.md) gives exact fractions. The prose's 29.9% operand-order value and the corresponding supplement cells need the same correction. The final CSV has 250 rows, with only 215 eligible for rename_16. The historical summary had counters from incomplete attempts. Its original bytes remain in `results/legacy`.

2. **The measured key and assignment profiles differ from the design description.** Sections 2.3 and 4.4 describe secp256k1. Exact archived attack replay instead uses the explicitly released legacy GF(127) key with scalar 7. The library still offers secp256k1, but selecting it produces different outcomes. The main sweeps use `coverage`; the LLM rewrite sweeps use the empirically reconstructed `uniform_legacy` profile. They are not measurements of one unchanged assignment rule. These facts are recorded in [release validation](RELEASE_VALIDATION.md), including the incompatible-profile diagnostic.

3. **SrcMarker training provenance and denominators need correction.** Section 6.3 says 20K CodeNet training files, while the recovered training inputs are 20,000 CodeSearchNet snippets with 1,539 eligible validation snippets. The checkpoint and vocabulary are bundled. Table 3's D32 SrcMarker percentages use 216 successful embeddings from 250 attempts, not a denominator of 250. The 194/216 clean result rounds to the paper's 89.8%. The compared core cohort admits only clean successes and resamples failures. The comparison is not a paired experiment with equal denominators. SrcMarker wins six of the eight structural rows on D32, not five. The checkpoint does not store the stated 91.47% historical validation accuracy; reproducing inference does not establish that training statistic.

4. **The negative-control historical cohort was not archived.** Existing FPR JSONs concern entire eligible CodeNet buckets, with different denominators, and do not establish the paper's 0/1,750 claim across seven sets. The new check explicitly selects Table 2's five CSV cohorts plus Section 6.5's two compact-t2 generated-code cohorts. It uses scalar 7 for embedding and scalar 999 for the wrong-key test. Its per-file output is new validation on final frozen inputs, not a claim to have recovered the original negative-control run. Clean success remains conditional on admission to the robustness cohorts. AST validity does not establish semantic equivalence.

5. **Graduated corruption uses different denominators and the prose confuses sites with carrier slots.** The historical tests admit 214, 250, 250, 249, and 238 files for D32 through D152. The D152 94.1% result is 224/238, with 138/238 at 20% and 31/238 at 30%. The reported 0.66 and 4.29 values are consistent with dividing unweighted site counts by 32, although each variable site contributes two carrier slots. They should not be called mean votes per codeword bit. The new per-file checks record actual embedding-manifest vote counts. The supplement's graduated D56 zero-corruption entry is 100.0%, while its archived JSON records 249/250, or 99.6%.

6. **Generated inputs are matched before admission, not exactly paired afterward.** The released GPT-4.1 and Llama-4 inputs each contain the same 268 problem IDs. Independent clean-admission sampling selects 250 per model with 246 shared problem IDs. Section 6.5's phrase “250 matched problems” therefore overstates final pairing. Its 92.1 and 51.7 bit figures match the evaluator's precheck-capacity CSV fields; these differ from the final normalized embedding-pool capacity. The new checks expose actual carrier slots and mean votes separately.

7. **The broad ACW zero-survival claim has exceptions.** D32's Table 3 values match the stored aggregates, but D56 retains 2/250 detections under all eight structural attacks. The abstract/introduction's unqualified zero under every transformation does not cover all released datasets. No historical per-file ACW outputs were found, and Sourcery's historical service state is not frozen. Full ACW regeneration requires external account access and cannot be established by reading its aggregates.

8. **Historical timing is not tied to the disjoint buckets.** The saved timing record names old threshold files `data/t2.json`, `t4.json`, and `t8.json` and omits the code mode and exact selected IDs. The supplement labels these timings as D32/D40/D56 and secp256k1, which the record does not establish. The means are approximately 65–145 ms for embedding and 28–50 ms for detection, not a per-file upper bound. The timing CLI supports new explicitly configured measurements, which must be reported as new measurements.

The supplemental PDF was also inspected where it supplies details for the main paper. It is not the target of the 120-entry automated audit. Its denominator, capacity, and runtime discrepancies above remain separate from the verified main-table mappings. The method-only diagrams do not require experimental figure-generation code for these numerical checks.

## Working-folder selection

The release target is `GitHub/Multi_Channel_Watermarking`. The active experiment source is `Watermarking/watermark_new`, with STONE observations under `Watermarking/STONE/stone_implementation`. Folder selection was checked by content hashes rather than modification dates.

| Material | Decision and evidence |
|---|---|
| `watermark_new/data_reranged` | Keep released data; all five JSONs are byte-identical |
| `watermark_new/results/sweep` | Keep canonical repository observations; 63 of 64 core JSON/CSV files are identical, and the remaining aggregate is the documented t=8/D56 correction |
| FPR, fidelity, graduated source artifacts | Keep release copies; all 16, 20, and 10 files respectively are byte-identical to files in `results/sweep` |
| SrcMarker and ACW artifacts | Keep release copies; all 14 SrcMarker JSON/CSV files and seven ACW JSONs match the working source |
| Matched generated datasets and STONE scores | Keep release copies; both input JSONs and the final STONE score file match the source |
| `Watermarking/old` and exploratory runs | Exclude; earlier single/function/multichannel prototypes and intermediate runs are not the final paper cohorts |
| Current release code, checkpoints, caches, licenses, CI | Keep; release-specific entry-point repairs and explicit historical profiles must not be overwritten by older source code |
| Exact-PDF claim map and new validation scripts/reports | Add; these close the gap between generic release validation and the requested manuscript audit |
| Credentials, private drafts, author caches, raw logs | Exclude; no wholesale source-tree copy |

All raw canonical datasets, original per-file observations, checkpoints, caches, and manuscript files remain unchanged. The living [results summary](../results/disjoint_summary.md) links the new audit. Historical training, fresh provider generation, fresh STONE generation, and authenticated ACW execution have not been rerun. These limits prevent a claim of complete independent reproduction of the exact paper.

Remote GitHub access could not be verified in this audit. A noninteractive `git ls-remote origin HEAD` required credentials and failed. Local edits are uncommitted and have not been pushed.
