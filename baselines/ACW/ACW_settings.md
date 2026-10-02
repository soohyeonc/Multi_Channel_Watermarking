# ACW adapter settings

This adapter applies 35 named Sourcery refactorings, four upstream AST reorderings, five autopep8 rule groups, and indentation normalization. Embedding repeats the pipeline up to five times to seek a fixed point. Detection applies one round and checks whether the file hash changes. This is a presence test rather than payload recovery.

The evaluated conditions are no attack, `rename_2`, `rename_4`, `rename_8`, and eight structural attacks. Archived aggregates are in `results/baselines/acw/`. They are retained as historical observations; the release does not include per-file ACW outputs or an offline copy of Sourcery's engine.

## Required setup

```bash
python -m pip install -r requirements-acw.txt
python scripts/fetch_acw_helpers.py
python baselines/ACW/acw_baseline_full.py --check-dependencies
```

The helper is `source/base_ast.py` from [ACW](https://github.com/Noelle1831-k/ACW) at revision `2236dc304478a31fe7cc7cc393527375024428db`. Its SHA-256 is `6dd2cbb7a3d35b9026e68a534bc9ec248ba84a097d9286d27cc7d7003cbfc7be`. The downloader verifies this hash and stores it under ignored `.external/acw/`. No upstream license file was present in the inspected checkout, so the helper is not redistributed under this project's MIT license.

Sourcery authentication is required by the [upstream instructions](https://github.com/Noelle1831-k/ACW#quick-start). Use your own account. `--check-dependencies` verifies installed executables and helper functions; it does not establish account access. The historical Sourcery service version was not archived, so a pinned client does not guarantee identical server-side transformations.

```bash
python baselines/ACW/acw_baseline_full.py \
  --data data/D32.json --samples 250 --workers 4 \
  --out run_outputs/acw --prefix acw_D32
```

The adapter now fails on missing dependencies, failed service commands, timeouts, or zero completed examples. Previously these could be silently interpreted as failed embedding or negative detection. Fresh output records attempted and skipped counts. Do not replace archived scores with a run whose transformations failed.
