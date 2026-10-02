"""
STONE Watermark Attack Evaluation
==================================
Evaluates STONE watermark robustness against:
  - rename_N       : rename first N variables to Obf_Var_N
  - aug_assign     : x += y  →  x = x + y
  - operand_order  : commutative-operand reordering
  - struct_all     : all 8 structural channels normalized (canonical form)

Uses the canonical attack implementations from watermark_new/evaluation_mc_codenet.py
so the attacks exactly match the suite applied to our system and baselines.

Usage:
    python eval_stone_attacks.py --model qwen3b --data humanevalplus \
        --n_samples 1 --hash_key 15485863 --gamma 0.5 --delta 0.5 \
        --out results/stone_attack_eval.json

Outputs:
  - results JSON with z-scores per problem per attack condition
  - summary table with AUROC printed to stdout
"""

import sys, os, json, argparse
import numpy as np
import torch
import sklearn.metrics as metrics

# ── Path setup ────────────────────────────────────────────────────────────────
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(SCRIPT_DIR, '..', '..'))
sys.path.insert(0, SCRIPT_DIR)
sys.path.insert(0, REPO_ROOT)             # for core.* imports if needed
sys.path.insert(0, os.path.join(REPO_ROOT, 'eval'))  # for evaluation_mc_codenet

from watermark.auto_watermark import STONEAutoWatermark
from utils.transformers_config import TransformersConfig
from transformers import AutoModelForCausalLM, AutoTokenizer
from evalplus.data import get_human_eval_plus

# ── Canonical attack helpers (from watermark_new/evaluation_mc_codenet.py) ────
# Using the same implementations applied to our system and all baselines,
# so STONE is compared on a level playing field.
from evaluation_mc_codenet import (
    attack_rename       as _attack_rename_canonical,
    attack_aug_assign,
    attack_compare_dir,
    attack_equality_dir,
    attack_list_comp,
    attack_ternary,
    attack_operand_order,
    attack_empty_coll,
    attack_none_check,
    attack_struct_all,
)


def attack_rename(src: str, n: int) -> str:
    """Canonical rename attack: rename first N variables to Obf_Var_N.
    Returns the input unchanged if the code has a SyntaxError (STONE-generated
    code sometimes contains syntax errors; we treat those as no-op attacks
    rather than crashing the evaluation loop).
    """
    try:
        return _attack_rename_canonical(src, n)
    except (SyntaxError, ValueError):
        return src


# ── AUROC helper ──────────────────────────────────────────────────────────────
def compute_auroc(wm_scores, nowm_scores):
    """AUROC: wm_scores=positive class, nowm_scores=negative class."""
    all_scores = np.concatenate([np.array(wm_scores), np.array(nowm_scores)])
    all_labels = np.concatenate([np.ones(len(wm_scores)), np.zeros(len(nowm_scores))])
    fpr, tpr, _ = metrics.roc_curve(all_labels, all_scores, pos_label=1)
    return metrics.auc(fpr, tpr)


def safe_detect(wm, code):
    """Run STONE detection, return z-score or None on error."""
    try:
        result = wm.detect_watermark(code)
        return result['score']
    except Exception:
        return None


# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', default='qwen3b', choices=['qwen3b'])
    parser.add_argument('--data', default='humanevalplus', choices=['humanevalplus'])
    parser.add_argument('--n_samples', '--samples', type=int, default=5)
    parser.add_argument('--seed', type=int, default=42,
                        help='base torch seed; each sample seeds at seed + 10000*i + sample_idx')
    parser.add_argument('--hash_key', type=int, default=15485863)
    parser.add_argument('--gamma', type=float, default=0.5)
    parser.add_argument('--delta', type=float, default=2.0)
    parser.add_argument('--skipping_rule', default='all_pl')
    parser.add_argument('--watermark_on_pl', default='False')
    parser.add_argument('--z_threshold', type=float, default=10.0)
    parser.add_argument('--prefix_length', type=int, default=1)
    parser.add_argument('--max_new_tokens', type=int, default=512)
    parser.add_argument('--out', default='run_outputs/stone/stone_attack_eval.json')
    parser.add_argument('--cache_dir', default=os.path.expanduser('~/.cache/huggingface/hub'))
    parser.add_argument('--resume', action='store_true', help='skip already done tasks')
    parser.add_argument('--limit', type=int, default=None, help='limit number of problems')
    parser.add_argument('--load_in_4bit', action='store_true', help='use 4-bit quantization (bitsandbytes)')
    parser.add_argument('--load_in_8bit', action='store_true', help='use 8-bit quantization (bitsandbytes)')
    args = parser.parse_args()

    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    print(f'device: {device}')

    # ── Load model ──
    print('Loading model...')
    model_id = 'Qwen/Qwen2.5-Coder-3B-Instruct'
    tokenizer = AutoTokenizer.from_pretrained(model_id, cache_dir=args.cache_dir)

    load_kwargs = {'cache_dir': args.cache_dir}
    if args.load_in_4bit:
        from transformers import BitsAndBytesConfig
        load_kwargs['quantization_config'] = BitsAndBytesConfig(load_in_4bit=True)
        load_kwargs['device_map'] = 'auto'
        print('Using 4-bit quantization')
    elif args.load_in_8bit:
        from transformers import BitsAndBytesConfig
        load_kwargs['quantization_config'] = BitsAndBytesConfig(load_in_8bit=True)
        load_kwargs['device_map'] = 'auto'
        print('Using 8-bit quantization')
    else:
        load_kwargs['torch_dtype'] = torch.float16 if device.type == 'cuda' else torch.float32

    gen_model = AutoModelForCausalLM.from_pretrained(model_id, **load_kwargs)
    if not (args.load_in_4bit or args.load_in_8bit):
        gen_model = gen_model.to(device)
    gen_model.eval()

    actual_vocab_size = len(tokenizer)
    print(f'Vocab size: {actual_vocab_size}')

    transformers_config = TransformersConfig(
        model=gen_model,
        tokenizer=tokenizer,
        vocab_size=actual_vocab_size,
        device=device,
        max_new_tokens=args.max_new_tokens,
        min_length=200,        # match STONE reference run.py
        do_sample=True,
        temperature=0.7,       # force stochastic decoding
        top_p=0.9,             # ditto
        no_repeat_ngram_size=4,
    )

    wm = STONEAutoWatermark.load(
        'STONE',
        transformers_config=transformers_config,
        skipping_rule=args.skipping_rule,
        watermark_on_pl=args.watermark_on_pl,
        gamma=args.gamma,
        delta=args.delta,
        hash_key=args.hash_key,
        z_threshold=args.z_threshold,
        prefix_length=args.prefix_length,
        language='python',
    )
    print('Model + STONE loaded.')

    # ── Load data ──
    data = get_human_eval_plus()
    task_ids = list(data.keys())
    if args.limit:
        task_ids = task_ids[:args.limit]
    print(f'Problems: {len(task_ids)}')

    # ── Resume from existing output ──
    results = {}
    if args.resume and os.path.exists(args.out):
        with open(args.out) as f:
            results = json.load(f)
        print(f'Resumed with {len(results)} already done tasks.')

    # ── Generation + detection loop ──
    for i, task_id in enumerate(task_ids):
        if task_id in results:
            continue

        problem = data[task_id]
        prompt = problem['prompt']
        canonical = problem['prompt'] + problem['canonical_solution']

        task_results = {
            'task_id': task_id,
            'wm_codes': [],
            'nowm_codes': [],
            'wm_z': [],          # watermarked z-scores
            'nowm_z': [],        # unwatermarked model code z-scores
            'human_z': [],       # canonical solution z-score
            'attack_z': {},      # {attack_name: [z-scores]}
        }

        for sample_idx in range(args.n_samples):
            # Reseed torch RNG so each sample draws from a fresh state — without
            # this, identical z-scores across samples are observed (the model is
            # effectively greedy for short HumanEval prompts). The seed is a
            # deterministic function of (task_idx, sample_idx) so runs remain
            # reproducible.
            torch.manual_seed(args.seed + 10_000 * i + sample_idx)
            if torch.cuda.is_available():
                torch.cuda.manual_seed_all(args.seed + 10_000 * i + sample_idx)

            # Generate watermarked
            try:
                wm_code = wm.generate_watermarked_text(prompt)
                task_results['wm_codes'].append(wm_code)
                z = safe_detect(wm, wm_code)
                task_results['wm_z'].append(z)
            except Exception as e:
                print(f'  WM gen error [{task_id}]: {e}')
                task_results['wm_codes'].append(None)
                task_results['wm_z'].append(None)

            # Reseed again with a different offset so the unwatermarked generation
            # is independent of the watermarked one.
            torch.manual_seed(args.seed + 10_000 * i + sample_idx + 500_000)
            if torch.cuda.is_available():
                torch.cuda.manual_seed_all(args.seed + 10_000 * i + sample_idx + 500_000)

            # Generate unwatermarked
            try:
                nowm_code = wm.generate_unwatermarked_text(prompt)
                task_results['nowm_codes'].append(nowm_code)
                z = safe_detect(wm, nowm_code)
                task_results['nowm_z'].append(z)
            except Exception as e:
                print(f'  NoWM gen error [{task_id}]: {e}')
                task_results['nowm_codes'].append(None)
                task_results['nowm_z'].append(None)

        # Canonical human code z-score
        z = safe_detect(wm, canonical)
        task_results['human_z'].append(z)

        # Apply attacks to watermarked codes.
        # Matches the 12-attack suite used for ACW and SrcMarker-Py in the paper:
        #   3 renames + 8 individual structural channels.
        attack_specs = {
            # Renames (Level 2)
            'rename_2':      lambda c: attack_rename(c, 2),
            'rename_4':      lambda c: attack_rename(c, 4),
            'rename_8':      lambda c: attack_rename(c, 8),
            # All 8 structural channels individually (Level 3)
            'aug_assign':    attack_aug_assign,
            'compare_dir':   attack_compare_dir,
            'equality_dir':  attack_equality_dir,
            'list_comp':     attack_list_comp,
            'ternary':       attack_ternary,
            'operand_order': attack_operand_order,
            'empty_coll':    attack_empty_coll,
            'none_check':    attack_none_check,
        }
        for atk_name, atk_fn in attack_specs.items():
            task_results['attack_z'][atk_name] = []
            for wm_code in task_results['wm_codes']:
                if wm_code is None:
                    task_results['attack_z'][atk_name].append(None)
                    continue
                try:
                    attacked = atk_fn(wm_code)
                    z = safe_detect(wm, attacked)
                    task_results['attack_z'][atk_name].append(z)
                except Exception as e:
                    task_results['attack_z'][atk_name].append(None)

        results[task_id] = task_results

        if (i + 1) % 10 == 0 or i == 0:
            print(f'[{i+1}/{len(task_ids)}] {task_id} | wm_z={task_results["wm_z"]} | nowm_z={task_results["nowm_z"]}')

        # Save incrementally
        os.makedirs(os.path.dirname(args.out), exist_ok=True)
        with open(args.out, 'w') as f:
            json.dump(results, f, indent=2)

    # ── Compute AUROC ──
    print('\n' + '='*60)
    print('RESULTS SUMMARY')
    print('='*60)

    def collect_z(key, sub=None):
        zs = []
        for r in results.values():
            if sub is None:
                zs.extend([z for z in r[key] if z is not None])
            else:
                zs.extend([z for z in r[key][sub] if z is not None])
        return zs

    nowm_z = collect_z('nowm_z')
    wm_z   = collect_z('wm_z')

    if len(wm_z) == 0 or len(nowm_z) == 0:
        print('No valid z-scores collected.')
        return

    auroc_base = compute_auroc(wm_z, nowm_z)
    print(f'{"Condition":<20} {"AUROC":>8}  {"n_wm":>6}  {"n_neg":>6}  {"mean_wm_z":>10}  {"mean_nowm_z":>12}')
    print('-'*70)
    print(f'{"no_attack":<20} {auroc_base:>8.4f}  {len(wm_z):>6}  {len(nowm_z):>6}  {np.mean(wm_z):>10.2f}  {np.mean(nowm_z):>12.2f}')

    attacks = ['rename_2', 'rename_4', 'rename_8',
               'aug_assign', 'compare_dir', 'equality_dir',
               'list_comp', 'ternary', 'operand_order',
               'empty_coll', 'none_check']
    for atk in attacks:
        atk_z = collect_z('attack_z', atk)
        if not atk_z:
            print(f'{"  " + atk:<20} {"N/A":>8}')
            continue
        auroc = compute_auroc(atk_z, nowm_z)
        print(f'{"  " + atk:<20} {auroc:>8.4f}  {len(atk_z):>6}  {len(nowm_z):>6}  {np.mean(atk_z):>10.2f}  {np.mean(nowm_z):>12.2f}')

    print('='*60)
    print(f'\nResults saved to {args.out}')


if __name__ == '__main__':
    main()
