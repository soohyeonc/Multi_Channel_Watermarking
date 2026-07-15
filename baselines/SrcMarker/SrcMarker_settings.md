# SrcMarker-Py Baseline Settings (for CCS paper §7 Comparison with SrcMarker)

Date: 2026-04-16
Implementation: `baselines/SrcMarker/srcmarker_python_v3.py`
Upstream: SrcMarker (Yang et al., 2024) — Java; we port faithfully to Python
Checkpoint: `baselines/SrcMarker/ckpts/srcmarker_v3/best.pt` (val_acc = 91.47%)
Outputs: `results/srcmarker_v3/srcmarker_v3_D*.json`, `results/srcmarker_v2_{gpt41,llama4}_matched.json`

## 1. Method (as implemented — "V3", faithful)

A BiGRU reads token IDs of a transformed source file and predicts a 4-bit payload. Embedding: pick the 4-bit message → apply the structural and naming transforms encoding those bits → produce the watermarked file. Detection: tokenize, run the BiGRU, argmax each bit's logit.

### 1.1 Channels (4-bit payload)

| Bits | Channel | Encoding |
|------|---------|---------|
| 0 | Structural bit 0 (4-way majority) | One of {aug_assign, equality_dir, none_check, ternary} transforms is applied to encode 0 or 1 |
| 1 | Structural bit 1 (4-way majority) | One of {compare_dir, empty_coll, list_comp, operand_order} transforms is applied |
| 2–3 | Naming (4-way softmax) | One of {alpha, beta, gamma, delta} is used as the single-word variable replacement; head predicts which |

The two structural bits use *grouped* transforms of 4 types each (not 1-of-1), so the BiGRU learns a soft majority across the 3 remaining types when an attack knocks one out.

### 1.2 Model

- **Encoder**: BiGRU, 128-dim embedding, 256-dim hidden, max-pool aggregation
- **Heads**:
  - `head_b0` : sigmoid, structural bit 0
  - `head_b1` : sigmoid, structural bit 1
  - `head_name` : 4-way softmax, naming bits (2–3)
- **Input**: token IDs (max length 256), padded
- **Python adaptation**: Java's case-convention heuristic (camelCase / snake_case / ALL_CAPS) does not transfer to Python (most identifiers are single-word). We substitute a 4-element reserved-token vocabulary `{alpha, beta, gamma, delta}` for the naming channel.

## 2. Training parameters

| Parameter | Value | Flag |
|-----------|-------|------|
| Training data | `data/srcmarker_train.json` (CodeNet Python, 20 000 files) | `--train_limit 20000` |
| Validation data | `data/srcmarker_val.json` (2 000 files) | `--val_limit 2000` |
| Epochs | 20 | `--epochs 20` |
| Batch size | 64 | `--batch_size 64` |
| Learning rate | 1e-3 | `--lr 1e-3` |
| Embedding dim | 128 | `--emb_dim 128` |
| Hidden dim | 256 | `--hid 256` |
| Max sequence length | 256 | `--max_len 256` |
| Vocab min freq | 5 | `--min_freq 5` |
| Max vocab size | 20 000 | `--max_vocab_size 20000` |
| Augmentation probability | 0.4 | `--aug_prob 0.4` |
| Seed | 42 | `--seed 42` |
| Checkpoint | `ckpts/srcmarker_v3/best.pt` (saved on best val_acc) | `--out_dir` |

### 2.1 Augmentation during training

With probability 0.4 per sample, apply one uniformly chosen attack drawn from **all 8 structural attack types** (including the types used for embedding). This matches SrcMarker's original partial-augmentation protocol and teaches the BiGRU to majority-vote across the 3 remaining types when one is corrupted.

Final **val_acc = 91.47%** (4-bit joint accuracy).

## 3. Evaluation parameters

| Parameter | Value | Flag |
|-----------|-------|------|
| Samples per dataset | 250 | `--samples 250` |
| Datasets | D32, D40, D56, D88, D152 + gpt41_matched + llama4_matched | `--data data_reranged/<DS>.json` |
| Attacks | same 16-attack suite used for our system and all other baselines | shared code |
| Max sequence length at eval | 256 | hardcoded to match training |
| FPR measurement | `baselines/SrcMarker/srcmarker_fpr.py`, 1 000 unwatermarked files on D32, measures decode rate to each of 16 possible messages; reports avg + max | separate script |

## 4. Measured headline numbers (reported in paper)

| Claim | Value | Source file |
|-------|-------|-------------|
| No-attack accuracy degrades with file length | 89.8% (D32) → 59.1% (D152) | `results/srcmarker_v3/srcmarker_v3_D*.json` |
| FPR ≈ random bound | 6.25% avg on D32 (matches theoretical 1/16) | `baselines/SrcMarker/srcmarker_fpr.py` empirical |

## 5. Known limitations (reported honestly in paper)

- **256-token input limit.** Longer files are truncated before reaching the BiGRU, silently dropping watermark sites — this is the structural reason for the 89.8% → 59.1% degradation across D32 → D152. Matches the original SrcMarker's 256-token cap; not a bug in our port.
- **4-bit payload.** Only 16 distinguishable model identifiers, insufficient for the deployed-model-configuration space.
- **Collapses under rename attacks** (naming channel is a fixed 4-word vocabulary; replacing any of those words destroys the naming bits).

## 6. Deviations from original SrcMarker (Java, Yang et al. 2024)

| Area | Original | Our Python port | Reason |
|------|----------|----------------|--------|
| Naming convention | case-convention transform on camelCase/snake_case identifiers | 4-word reserved-vocab substitution | Python identifiers are mostly single-word; case convention fails |
| Structural transforms | AST transforms in Java | 8 Python AST transforms (our channels) | language port |
| Aggregation | mean-pool | **max-pool** | Max-pool captures sparse structural activations; mean-pool dilutes them. Verified empirically (+~8% val_acc in preliminary experiments) |
| Input encoding | SentencePiece over Java tokens | word-level tokenizer (`tokenize()` in `srcmarker_python_v3.py`) over Python | simpler; adequate for 256-token cap |

All deviations are disclosed in the paper text in §5/§6 where SrcMarker-Py is introduced.

## 7. LaTeX disclosure (to include in §6 baselines)

> We port SrcMarker (originally Java) to Python as "SrcMarker-Py". The architecture is a faithful reproduction: a BiGRU with 128-dim embeddings, 256-dim hidden, max-pool aggregation, and three classification heads (two sigmoid heads for structural bits and one 4-way softmax head for the naming bits). We train for 20 epochs on 20 000 CodeNet Python files with batch size 64, learning rate 1e-3, and partial-augmentation probability 0.4 drawing uniformly from all 8 structural attacks (SrcMarker's own protocol). Two Python-specific adaptations are required: (i) Java's case-convention naming transform is replaced by a 4-word reserved-vocabulary substitution because Python identifiers are predominantly single-word, and (ii) we use max-pool instead of mean-pool aggregation because structural activations are sparse. The checkpoint achieves 91.47% validation accuracy on held-out data.
