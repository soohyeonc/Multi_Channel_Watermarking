"""Per-site corruption for the graduated attack.

embed_with_corruption re-runs the embedding pipeline from the canonical source
and flips the bits of chosen sites in the unified pool: a variable site moves to
a different naming convention, and a structural site takes its other form.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.watermarker_mc import _build_unified_pool, _compute_bit_assignment  # noqa: E402
from core.ast_utils import (  # noqa: E402
    extract_variables, rename_variables, apply_convention, Convention,
    extend_single_word_variables,
)
from core.channels import (  # noqa: E402
    ChannelType, normalize_structural, extract_structural_sites,
    apply_structural_transforms,
)
from core.message import encode_message  # noqa: E402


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
