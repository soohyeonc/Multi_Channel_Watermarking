# SrcMarker-Py settings

Implementation: `baselines/SrcMarker/srcmarker_python_v3.py`.
Checkpoint and vocabulary: `artifacts/srcmarker_v3/{best.pt,vocab.json}`.
Archived outcomes: `results/baselines/srcmarker/srcmarker_v3_*.{json,csv}`.

## Adaptation and model

This is the project's Python adaptation of [SrcMarker](https://github.com/YBRua/SrcMarker), not a claim of identical behavior to the upstream implementation. It uses a BiGRU with 128-dimensional embeddings, 256-dimensional hidden state, max pooling, two binary structural heads, and one four-class naming head. Detection reads at most 256 tokens.

Structural bit 0 is embedded through `aug_assign`, `equality_dir`, `none_check`, and `ternary`. Structural bit 1 uses `compare_dir`, `empty_coll`, `list_comp`, and `operand_order`. All available sites in each group receive the corresponding bit. The first embeddable variable is renamed to one of `alpha`, `beta`, `gamma`, and `delta`, carrying two more bits. The grouped Python transforms, reserved naming vocabulary, word-level tokenizer, and pooling choice are adaptation choices.

## Recovered training configuration

The released `best.pt` stores the following arguments. The recovered input files are CodeSearchNet Python, not CodeNet evaluation data. Frozen filtered snapshots preserve their insertion order. The training vocabulary rebuilt from the 20,000 selected training examples matches the recovered `vocab.json` exactly.

| Parameter | Value |
|---|---|
| Training selection limit | 20,000 eligible snippets |
| Validation selection | 1,539 eligible snippets from 10,000 inputs; the stored limit is 2,000 |
| Epochs / batch size / learning rate | 20 / 64 / 0.001 |
| Embedding / hidden dimensions | 128 / 256 |
| Maximum input length | 256 tokens |
| Vocabulary minimum frequency / cap | 5 / 20,000 |
| Structural attack augmentation probability | 0.4 |
| Seed | 42 |

```bash
python -m pip install -r requirements-srcmarker.txt
python baselines/SrcMarker/srcmarker_python_v3.py --mode train \
  --data artifacts/srcmarker_v3/train.json.gz \
  --val_data artifacts/srcmarker_v3/val.json.gz \
  --train_limit 20000 --val_limit 2000 --epochs 20 --batch_size 64 \
  --lr 0.001 --emb_dim 128 --hid 256 --max_len 256 \
  --min_freq 5 --max_vocab_size 20000 --aug_prob 0.4 --seed 42 \
  --out_dir run_outputs/srcmarker_training
```

The inputs are already selected from the historical author files. The loader checks eligibility again. `prepare_srcmarker_train.py` materializes the frozen snapshots if uncompressed JSON files are needed; it does not silently download a changing dataset for reproduction. See [data provenance](../../data/README.md) and the per-split source hashes in `artifacts/srcmarker_v3/training_provenance.json`.

## Evaluation and limits

The evaluator shuffles parseable inputs with seed 42, attempts 250, and samples a four-bit payload per input. Embedding failures are not replaced. Its 12 conditions are no attack, three rename attacks, and eight structural attacks. D32's archived no-attack count is 194/216, with 34 embedding failures among 250 attempted inputs. Read each saved JSON for the other denominators.

The FPR script reports the output distribution over all 16 payloads on plain inputs. Averaging all 16 label frequencies gives 1/16 by construction; that average alone is not evidence that the detector can distinguish unwatermarked from watermarked code.

The 256-token limit can discard watermark-bearing code. The released results do not isolate this effect from other dataset differences, so they do not establish truncation as the sole cause of cross-dataset accuracy changes. Training and neural inference may depend on Python, PyTorch, and hardware. See [release validation](../../docs/RELEASE_VALIDATION.md) for measured replay agreement rather than assuming exact reproduction from a fixed seed.
