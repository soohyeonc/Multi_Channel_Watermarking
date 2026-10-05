# Commit the AAAI reproduction audit

Run from the repository root after reviewing [the paper reproduction guide](AAAI_REPRODUCTION.md). These commands stage only the audit changes completed on 2026-10-06. The earlier general reproduction release is already in the starting commit `5e32229`. No changes have been staged, committed, or pushed by this audit.

```bash
git add -- \
  .github/workflows/reproduce.yml \
  README.md \
  requirements.txt \
  artifacts/manifest.json \
  artifacts/paper/aaai_main_new_claims.json \
  artifacts/paper/aaai_audit.json \
  artifacts/validation/aaai_2026-10-06.json \
  docs/AAAI_REPRODUCTION.md \
  docs/COMMIT_COMMANDS.md \
  docs/RELEASE_VALIDATION.md \
  results/AAAI_PAPER_AUDIT.md \
  results/RESULTS_MANIFEST.md \
  results/disjoint_summary.md \
  scripts/audit_paper.py \
  scripts/replay_graduated.py \
  scripts/replay_paper_checks.py \
  scripts/summarize_results.py \
  scripts/validate_release.py \
  tests/test_paper_audit.py
git diff --cached --stat
git diff --cached --check
git diff --cached
git commit -m "Audit AAAI manuscript against frozen watermarking artifacts"
```

This update adds an exact-PDF numerical map, clean/negative-control and graduated replay, current validation evidence, CI checks, and documentation. Existing raw datasets, per-file observations, checkpoints, rewrite caches, and the manuscript are preserved. No push command is included. Remote access was not verified because noninteractive Git authentication failed.
