# Reproduction release preparation

Date: 2026-10-02. Starting commit: `79cd3e686f0ca729592ab178baf1dc81825e5b01`.

The release preserves the bundled evaluation datasets and per-file observations. The historical experiment configuration uses the legacy GF(127) key. The core library retains its secp256k1 default; reproduction commands explicitly select the historical curve. New secp256k1 runs are separate experiments.

| Material | Decision | Reason |
|---|---|---|
| Core algorithm, datasets, per-file results | Preserve | Existing archived experiment snapshot |
| Missing variable-only implementation | Recover | Required by the archived evaluator |
| Historical LLM assignment profile | Reconstruct and verify against the complete frozen cohort | Uniform structural assignment reproduces the caches; the main sweeps use coverage-first assignment |
| SrcMarker checkpoint, vocabulary, actual filtered training cohort | Recover and hash | Required for inference and retraining |
| Five LLM rewrite caches and selected input IDs | Recover and hash | Deterministic API-free replay |
| Two inconsistent aggregate JSON files | Recompute from finalized CSV rows | Correct counters without changing observations; preserve previous versions |
| Execution scripts and documentation | Repair | Broken imports, flags, dependencies, configuration, and provenance |
| Local credentials, exploratory outputs, private paper drafts | Exclude | Unnecessary for reproduction |
| ACW upstream helper | Fetch at pinned upstream revision | Upstream checkout has no license file; do not silently redistribute under the project license |
| Licensing | MIT for original project code | Separate upstream notices and dataset terms |

Validation must cover offline CLI entry points, artifact hashes, aggregate consistency, saved-cohort attack replay, cached LLM replay, SrcMarker checkpoint inference, STONE saved-score aggregation, and a clean exported checkout. Expensive retraining and fresh API generation are separate documented workflows.

Python 3.12.14 is the pinned reproduction runtime. A Python 3.10 diagnostic run exposed AST-unparse differences in SrcMarker and cache binding. All seven SrcMarker cohorts subsequently matched their archived per-file outcomes under Python 3.12. The recovered training selection contains 20,000 training and 1,539 validation records, despite the checkpoint's validation selection cap of 2,000.

The LLM compatibility profile is a reconstruction, not a recovered original source revision. It matches all 1,250 cached watermark inputs byte for byte and all 18,750 recorded outcomes. The default coverage-first profile changes 231 cached inputs across the five cohorts and 489 recorded attack outcomes. The release exposes both profiles and preserves their scientific distinction.

The CodeSearchNet Python dataset's complete original repository-license mapping is retained as compressed JSON, with source and conversion hashes. Attribution recovery is explicitly partial. Historical timing on the older threshold datasets is retained with its provenance limitation and is not relabeled as a measurement on the released disjoint buckets.

Changes remain uncommitted and unpublished. The repository README and `results/disjoint_summary.md` are the release's living reproduction and results documents.
