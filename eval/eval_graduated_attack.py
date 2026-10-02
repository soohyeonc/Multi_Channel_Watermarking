"""
Graduated Attack Evaluation (Per-Site Corruption).

For each file with N total sites, tests corruption of 1, 2, ..., N sites
(reported as 0%, 10%, 20%, ..., 100% of total sites).

Each corrupted site has its watermark bit flipped individually:
- Variable site: renamed to a wrong convention (flipping 2 bits)
- Structural site: bit flipped (canonical ↔ non-canonical)

The watermarked code is rebuilt from the canonical source with the
corrupted bit assignments, giving exact per-site control.

Usage:
    python eval_graduated_attack.py
    python eval_graduated_attack.py --samples 250 --t-values 2,4,8
"""

import sys, os, json, random, copy
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.ecc import experiment_key

from core.watermarker_mc import (
    MultiChannelWatermarker, _build_unified_pool,
    _compute_bit_assignment, _symbols_to_bits,
)
from core.ast_utils import (
    extract_variables, rename_variables, apply_convention, Convention,
    extend_single_word_variables,
)
from core.channels import (
    ChannelType, normalize_structural, extract_structural_sites,
    apply_structural_transforms,
)
from core.reed_solomon import rs_encode
from core.message import encode_message


def embed_with_corruption(wm, source, model_name, sites_to_corrupt):
    """Embed watermark but flip bits at specified site indices.

    This re-implements the embed pipeline but with controlled corruption:
    for sites in sites_to_corrupt, the assigned bit is flipped (0→1, 1→0).

    Args:
        wm: MultiChannelWatermarker instance
        source: original source code
        model_name: e.g., 'gpt4'
        sites_to_corrupt: set of site indices (0-based into the unified pool) to corrupt

    Returns:
        watermarked (and partially corrupted) source code, or None on failure
    """
    try:
        # 1-2. Normalize (same as wm.embed)
        canon = normalize_structural(source)
        # 1b. Variable normalization to snake_case
        all_vars = extract_variables(canon, embeddable_only=False)
        norm_map = {
            v: apply_convention(v, Convention.snake_case)
            for v in all_vars
            if not v.startswith('_') and apply_convention(v, Convention.snake_case) != v
        }
        if norm_map:
            canon = rename_variables(canon, norm_map)
        canon, _ = extend_single_word_variables(canon)

        variables = extract_variables(canon, embeddable_only=True)
        struct_sites = [
            s for s in extract_structural_sites(canon)
            if s.channel in wm.enabled_channels
        ]
        pool = _build_unified_pool(variables, struct_sites)

        total_capacity = sum(s.bit_width for s in pool)
        if total_capacity < wm.n_codeword_bits:
            return None

        # 3. RS encode (dispatch on code mode)
        msg_symbols = encode_message(model_name, wm.msg_chars, wm.bits_per_char)
        codeword_bits = wm._encode_to_bits(msg_symbols)

        # 4. Assign bit positions to all sites
        assignments = _compute_bit_assignment(
            pool, wm.key, wm.n_codeword_bits, wm.n_codeword_symbols,
        )

        # 5. Build rename_map and struct_assignments, with corruption
        rename_map = {}
        struct_assignments = {}
        corrupt_set = set(sites_to_corrupt)

        for site_idx, (site, bit_positions) in enumerate(assignments):
            if site.channel == ChannelType.VARIABLE:
                b0 = codeword_bits[bit_positions[0]]
                b1 = codeword_bits[bit_positions[1]]
                sym = (b0 << 1) | b1

                if site_idx in corrupt_set:
                    # Flip to a different convention
                    # Original convention = sym, pick a different one
                    wrong_sym = (sym + 2) % 4  # deterministic flip
                    conv = Convention(wrong_sym)
                else:
                    conv = Convention(sym)

                rename_map[site.var_name] = apply_convention(site.var_name, conv)
            else:
                bit_val = codeword_bits[bit_positions[0]]

                if site_idx in corrupt_set:
                    bit_val = 1 - bit_val  # flip

                struct_assignments[site.struct_idx] = (site.channel, bit_val)

        # 6. Apply transforms from CANONICAL source
        watermarked = apply_structural_transforms(canon, struct_assignments)
        if rename_map:
            watermarked = rename_variables(watermarked, rename_map)

        return watermarked

    except Exception:
        return None


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--samples', type=int, default=250)
    parser.add_argument('--t', type=int, default=2,
                        help='Single t to evaluate (replaces --t-values)')
    parser.add_argument('--data', type=str, required=True,
                        help='Dataset JSON path')
    parser.add_argument('--code', choices=['compact', 'rs16'], default='compact')
    parser.add_argument('--curve', choices=['legacy', 'secp256k1'], default='legacy')
    parser.add_argument('--prefix', type=str, default=None,
                        help='Output filename prefix (default: graduated_<code>_t<t>_<dataset>)')
    parser.add_argument('--seed', type=int, default=42)
    parser.add_argument('--out', type=str, default='run_outputs/graduated')
    args = parser.parse_args()

    percentages = [0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 100]
    t_values = [args.t]

    random.seed(args.seed)

    print("=" * 60)
    print("  Graduated Attack Evaluation (Per-Site)")
    print("=" * 60)
    print(f"  Dataset: {args.data}")
    print(f"  Code   : {args.code}")
    print(f"  t      : {args.t}")
    print(f"  Samples: {args.samples}")
    print(f"  Seed   : {args.seed}")
    print()

    all_results = {}

    for t in t_values:
        wm = MultiChannelWatermarker(t=t, msg_chars=4, bits_per_char=6, code=args.code,
                                     key=experiment_key(args.curve))

        with open(args.data) as f:
            data = json.load(f)
        keys = list(data.keys())[:args.samples]

        print(f"  t={t}: {len(keys)} files", flush=True)

        for pct in percentages:
            ok = 0
            tested = 0
            total_sites_sum = 0

            for key in keys:
                src = data[key]
                try:
                    # Build pool to get site count (same normalization as embed)
                    canon = normalize_structural(src)
                    all_vars = extract_variables(canon, embeddable_only=False)
                    norm_map = {
                        v: apply_convention(v, Convention.snake_case)
                        for v in all_vars
                        if not v.startswith('_') and apply_convention(v, Convention.snake_case) != v
                    }
                    if norm_map:
                        canon = rename_variables(canon, norm_map)
                    canon, _ = extend_single_word_variables(canon)
                    variables = extract_variables(canon, embeddable_only=True)
                    struct_sites = [
                        s for s in extract_structural_sites(canon)
                        if s.channel in wm.enabled_channels
                    ]
                    pool = _build_unified_pool(variables, struct_sites)
                    n_total = len(pool)

                    total_capacity = sum(s.bit_width for s in pool)
                    if total_capacity < wm.n_codeword_bits:
                        continue

                    total_sites_sum += n_total

                    # How many sites to corrupt
                    n_corrupt = int(n_total * pct / 100)

                    # Pick random sites
                    indices = list(range(n_total))
                    random.shuffle(indices)
                    chosen = set(indices[:n_corrupt])

                    # Embed with corruption
                    attacked = embed_with_corruption(wm, src, 'gpt4', chosen)
                    if attacked is None:
                        continue

                    # Detect
                    r = wm.detect(attacked)
                    if r.recovered_name == 'gpt4':
                        ok += 1
                    tested += 1

                except Exception:
                    pass

            acc = ok / tested * 100 if tested > 0 else 0
            avg_sites = total_sites_sum / tested if tested > 0 else 0
            all_results[(t, pct)] = (acc, tested, avg_sites)

        print(f"    done ({tested} files tested, avg {avg_sites:.0f} sites/file)", flush=True)

    # Print results
    print()
    print("=" * 60)
    print("  RESULTS (per-site graduated attack)")
    print("=" * 60)
    print()

    header = f"{'Corruption':>10s}"
    for t in t_values:
        header += f"    t={t:d}"
    print(header)
    print("-" * (12 + 8 * len(t_values)))

    for pct in percentages:
        row = f"    {pct:>3d}%    "
        for t in t_values:
            acc = all_results.get((t, pct), (0, 0, 0))[0]
            row += f"  {acc:5.1f}%"
        print(row)

    # Save JSON + CSV (per-cell, named by config)
    import os
    os.makedirs(args.out, exist_ok=True)
    ds_name = os.path.splitext(os.path.basename(args.data))[0]
    prefix = args.prefix or f'graduated_{args.code}_t{args.t}_{ds_name}'

    json_path = os.path.join(args.out, f'{prefix}.json')
    json_results = {
        'config': {'data': args.data, 'code': args.code, 't': args.t,
                   'samples': args.samples, 'seed': args.seed, 'curve': args.curve},
        'percentages': percentages,
        'rows': [
            {'pct': pct, 'accuracy': all_results.get((args.t, pct), (0, 0, 0))[0],
             'tested': all_results.get((args.t, pct), (0, 0, 0))[1],
             'avg_sites': all_results.get((args.t, pct), (0, 0, 0))[2]}
            for pct in percentages
        ],
    }
    with open(json_path, 'w') as f:
        json.dump(json_results, f, indent=2)
    print(f"JSON saved to {json_path}")

    csv_path = os.path.join(args.out, f'{prefix}.csv')
    with open(csv_path, 'w') as f:
        f.write('corruption_pct,accuracy,tested,avg_sites\n')
        for pct in percentages:
            acc, tested, sites = all_results.get((args.t, pct), (0, 0, 0))
            f.write(f'{pct},{acc:.1f},{tested},{sites:.1f}\n')
    print(f"CSV  saved to {csv_path}")


if __name__ == '__main__':
    main()
