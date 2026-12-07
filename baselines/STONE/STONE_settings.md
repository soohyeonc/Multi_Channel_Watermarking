# STONE settings and reproduction boundaries

The bundled implementation derives from [STONE](https://github.com/inistory/STONE-watermarking), based on MarkLLM. The source checkout used for provenance was revision `bb5d809c0c494a219411e861f2313cca2b9fd7b4`. Apache notices remain in the source; the license is included in `LICENSES/MarkLLM-Apache-2.0.txt`.

The saved evidence is `baselines/STONE/results/stone_final_n5.json`. It contains generated code and detection scores for 164 HumanEval+ problems and five samples per problem. `experiments/stone_metrics.py` recomputes AUROC and the true-positive rates at 1% and 5% false-positive rates from these stored scores, with no model or dataset download.

## Generation settings

| Parameter | Released setting |
|---|---|
| Model | `Qwen/Qwen2.5-Coder-3B-Instruct` |
| Dataset | HumanEval+ through EvalPlus |
| Samples | 5 per problem |
| Base seed | 42; per-sample seed formula is in the evaluation script |
| Gamma / delta | 0.5 / 2.0 |
| Hash key / prefix length | 15485863 / 1 |
| Skipping rule / watermark on PL | `all_pl` / `False` |
| Maximum new tokens / minimum length | 512 / 200 |
| Sampling | temperature 0.7, top-p 0.9, no-repeat-ngram size 4 |

```bash
python -m pip install -r requirements-stone.txt
python baselines/STONE/eval_stone_attacks.py --n_samples 5 --seed 42 \
  --gamma 0.5 --delta 2.0 --hash_key 15485863 --prefix_length 1 \
  --skipping_rule all_pl --watermark_on_pl False --max_new_tokens 512 \
  --out run_outputs/stone/stone_final_n5.json
```

Fresh generation needs the model download and substantial compute. The historical model revision and complete generation environment were not recorded. The saved outputs are the canonical observations; the command is a regeneration recipe, not a promise of identical text. Quantized runs are separate configurations.

## Implementation changes

The prefix length is set to one so the greenlist seed depends on preceding tokens. The scoring denominator counts the tokens actually scored. The generation-time skip-syntax gate is removed, so greenlist bias is applied at every generation step while detection excludes syntax-token positions.

That last change alters generation behavior and is an adaptation, not merely an implementation-neutral correction. Comparisons should identify this as the project's modified STONE configuration. Earlier exploratory smoke results are not part of the canonical evidence and are not used as a release claim.

## Metrics and comparison limits

The no-attack stored-score AUROC rounds to 0.8691. This evaluates separation between watermarked and unwatermarked generations; it is not exact recovery of a model identifier. Attack functions are shared with the other methods, but STONE uses a different generated-code cohort. Results therefore do not establish a paired, equal-input ranking against the post-hoc methods. A mean null score near zero also does not establish calibrated tail probabilities at a particular deployment threshold.
