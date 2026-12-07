"""STONE metrics from the stored generation scores (Section 6.4 and the supplement).

Reads baselines/STONE/results/stone_final_n5.json, which holds z-scores for
watermarked, unwatermarked, and attacked generations on 164 HumanEval+ tasks with
five samples each, and reports AUROC and the true-positive rate at 1% and 5%
false-positive rates. No model or dataset download is needed.

Output: results/stone/stone_metrics.json.
"""
import json

import numpy as np

import common as C

ATTACKS = ['rename_2', 'rename_4', 'rename_8', 'aug_assign', 'compare_dir', 'equality_dir',
           'list_comp', 'ternary', 'operand_order', 'empty_coll', 'none_check']


def roc(pos, neg):
    """ROC points over every distinct threshold, highest first."""
    scores = np.concatenate([pos, neg])
    labels = np.concatenate([np.ones(len(pos)), np.zeros(len(neg))])
    order = np.argsort(-scores, kind='mergesort')
    scores, labels = scores[order], labels[order]
    last = np.r_[np.diff(scores) != 0, True]       # last index of each tied score
    tp, fp = np.cumsum(labels)[last], np.cumsum(1 - labels)[last]
    return np.r_[0, fp / len(neg)], np.r_[0, tp / len(pos)]


def metrics(pos, neg):
    fpr, tpr = roc(np.asarray(pos), np.asarray(neg))
    tpr_at = lambda a: float(tpr[fpr <= a].max())
    return {'auroc': round(float(np.trapezoid(tpr, fpr)), 4), 'tpr_at_fpr_1': round(100 * tpr_at(0.01), 1),
            'tpr_at_fpr_5': round(100 * tpr_at(0.05), 1), 'n_pos': len(pos), 'n_neg': len(neg)}


def main():
    results = json.loads((C.ROOT / 'baselines/STONE/results/stone_final_n5.json').read_text())
    collect = lambda key, sub=None: [z for r in results.values()
                                     for z in (r[key] if sub is None else r[key][sub]) if z is not None]
    neg = collect('nowm_z')
    out = {'no_attack': metrics(collect('wm_z'), neg)}
    for a in ATTACKS:
        out[a] = metrics(collect('attack_z', a), neg)
    C.write_json(C.RESULTS / 'stone' / 'stone_metrics.json', out)
    for k, v in out.items():
        print(f"{k:14s} AUROC {v['auroc']:.4f}  TPR@1% {v['tpr_at_fpr_1']:5.1f}  TPR@5% {v['tpr_at_fpr_5']:5.1f}")


if __name__ == '__main__':
    main()
