"""
Spread-Spectrum Multi-Channel Watermarker.

Instead of selecting a subset of k sites (original approach), ALL available
sites participate in the watermark:

  - Each site is assigned a codeword bit position via ECC pseudo-random sequence
  - Multiple sites can vote for the same bit position (redundancy)
  - Detection: majority vote per bit position → hard bits → RS decode

This scales naturally with code length:
  - Short code : each bit gets ~1 vote (same robustness as original)
  - Long code  : each bit gets many votes → robust against partial attacks

Security: the ECC point sequence (x-coordinates of i·KG) determines the
mapping from sites to bit positions. Without the private key K, an attacker
cannot predict which sites vote for which codeword bits.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from .ast_utils import (
    Convention, apply_convention, detect_convention,
    extract_variables, rename_variables, extend_single_word_variables,
)
from .channels import (
    ChannelType, Site,
    normalize_structural,
    extract_structural_sites,
    apply_structural_transforms,
    read_structural_bits_parallel,
)
from .ecc import ECCKey, default_key
from .message import (
    DEFAULT_MSG_CHARS, DEFAULT_BITS_PER_CHAR,
    MESSAGE_BITS, MESSAGE_SYMBOLS,
    encode_message, decode_message, compute_msg_symbols,
)
from .reed_solomon import rs_encode as rs_encode_compact, rs_decode_erasures as rs_decode_erasures_compact
from . import rs_gf16
from . import guards as _G


# ── Bit / symbol helpers ──────────────────────────────────────────────────────

def _symbols_to_bits(syms: List[int], n_bits: int) -> List[int]:
    bits = []
    for s in syms:
        bits.append((s >> 1) & 1)
        bits.append(s & 1)
    return bits[:n_bits]


# ── Unified site pool ────────────────────────────────────────────────────────

@dataclass
class UnifiedSite:
    channel:    ChannelType
    bit_width:  int           # 2 for variable, 1 for structural
    index:      int           # position in unified pool
    identifier: str
    var_name:   Optional[str] = None
    struct_idx: Optional[int] = None


def _truncate_pool(pool: List[UnifiedSite], n_bits: int) -> List[UnifiedSite]:
    """Keep the minimal prefix of the pool covering exactly n_bits capacity (1 vote/bit)."""
    kept, total = [], 0
    for site in pool:
        if total >= n_bits:
            break
        kept.append(site)
        total += site.bit_width
    return kept


def _build_unified_pool(
    variables: List[str],
    structural_sites: List[Site],
) -> List[UnifiedSite]:
    pool: List[UnifiedSite] = []
    idx = 0
    for var_name in variables:
        pool.append(UnifiedSite(
            channel=ChannelType.VARIABLE, bit_width=2,
            index=idx, identifier=var_name, var_name=var_name,
        ))
        idx += 1
    for site in structural_sites:
        pool.append(UnifiedSite(
            channel=site.channel, bit_width=1,
            index=idx, identifier=site.identifier,
            struct_idx=site.node_index,
        ))
        idx += 1
    return pool


# ── Spread-spectrum bit assignment ────────────────────────────────────────────

def _compute_bit_assignment(
    pool: List[UnifiedSite],
    ecc_key: 'ECCKey',
    n_codeword_bits: int,
    n_codeword_symbols: int,
) -> List[Tuple[UnifiedSite, Tuple[int, ...]]]:
    """
    Assign codeword bit position(s) to every site in the pool.

    Two-phase spread-spectrum:
      Phase 1 — Variables are placed into aligned symbol slots (2 codeword
                bits that belong to the same GF(4) symbol). Each variable
                thus corrupts at most ONE symbol on rename, giving rename_r
                ≤ t recoverability directly from the RS error bound.
      Phase 2 — Structural sites fill uncovered codeword bits first (so
                the whole codeword is covered whenever capacity ≥ B bits),
                then any remaining structural sites cycle through all B
                bits for extra majority-vote redundancy.
    """
    n_vars   = sum(1 for s in pool if s.channel == ChannelType.VARIABLE)
    n_struct = len(pool) - n_vars

    # Phase 1 — variables to symbol slots
    var_slots = ecc_key.pseudo_random_assignment(n_vars, n_codeword_symbols)

    covered = set()
    for slot in var_slots:
        covered.add(slot * 2)
        covered.add(slot * 2 + 1)
    uncovered = sorted(set(range(n_codeword_bits)) - covered)
    n_unc = len(uncovered)

    # Phase 2 — structural sites: fill uncovered bits first, then cycle
    if n_struct <= n_unc:
        unc_perm = ecc_key.pseudo_random_assignment(n_struct, n_unc) if n_unc > 0 else []
        struct_positions = [uncovered[i] for i in unc_perm]
    else:
        unc_perm = ecc_key.pseudo_random_assignment(n_unc, n_unc) if n_unc > 0 else []
        struct_positions = [uncovered[i] for i in unc_perm]
        extra = ecc_key.pseudo_random_assignment(n_struct - n_unc, n_codeword_bits)
        struct_positions.extend(extra)

    assignments: List[Tuple[UnifiedSite, Tuple[int, ...]]] = []
    var_count = struct_count = 0
    for site in pool:
        if site.channel == ChannelType.VARIABLE:
            sym_idx = var_slots[var_count]
            assignments.append((site, (sym_idx * 2, sym_idx * 2 + 1)))
            var_count += 1
        else:
            assignments.append((site, (struct_positions[struct_count],)))
            struct_count += 1

    return assignments


def _compute_uniform_bit_assignment(
    pool: List[UnifiedSite],
    ecc_key: ECCKey,
    n_codeword_bits: int,
    n_codeword_symbols: int,
) -> List[Tuple[UnifiedSite, Tuple[int, ...]]]:
    """Historical LLM profile: structural sites cycle over all codeword bits.

    Unlike the current coverage-first rule, this does not fill uncovered bits
    before assigning extra structural votes. This compatibility rule was
    reconstructed from archived watermark inputs; see docs/RELEASE_VALIDATION.md.
    """
    n_vars = sum(site.channel == ChannelType.VARIABLE for site in pool)
    var_slots = iter(ecc_key.pseudo_random_assignment(n_vars, n_codeword_symbols))
    struct_slots = iter(ecc_key.pseudo_random_assignment(len(pool) - n_vars, n_codeword_bits))
    assignments = []
    for site in pool:
        if site.channel == ChannelType.VARIABLE:
            slot = next(var_slots)
            assignments.append((site, (slot * 2, slot * 2 + 1)))
        else:
            assignments.append((site, (next(struct_slots),)))
    return assignments


# ── Result types ─────────────────────────────────────────────────────────────

@dataclass
class MCEmbedManifest:
    model_name:             str
    t:                      int
    n_msg_bits:             int
    n_codeword_bits:        int
    message_bits:           List[int]
    codeword_bits:          List[int]
    pool_size:              int
    n_variables:            int
    n_structural:           int
    rename_map:             Dict[str, str]
    structural_assignments: dict           # {struct_idx: (ChannelType, bit)}
    votes_per_bit:          List[int]      # votes[i] = # sites assigned to bit i

    def summary(self) -> str:
        avg = sum(self.votes_per_bit) / len(self.votes_per_bit) if self.votes_per_bit else 0
        return "\n".join([
            f"model       : {self.model_name}",
            f"t           : {self.t}  (RS redundancy: {self.n_codeword_bits - self.n_msg_bits} bits)",
            f"pool        : {self.pool_size} sites ({self.n_variables} vars × 2b + {self.n_structural} struct × 1b)",
            f"capacity    : {self.n_variables * 2 + self.n_structural} bits",
            f"codeword    : {self.n_codeword_bits} bits",
            f"avg votes   : {avg:.2f} per bit position",
            f"renames     : {len(self.rename_map)} variables",
            f"struct xfms : {len(self.structural_assignments)} sites",
        ])


@dataclass
class MCDetectionResult:
    success:          bool
    recovered_name:   Optional[str]
    n_erasures:       int
    t:                int
    n_total_bits:     int
    n_var_bits_ok:    int
    n_struct_bits_ok: int
    confidence:       float
    channel_survival: Dict[str, float]
    avg_votes:        float    # average votes cast per bit position

    def summary(self) -> str:
        status = "✓ DETECTED" if self.success else "✗ NOT DETECTED"
        lines = [
            f"result      : {status}",
            f"model       : {self.recovered_name or '—'}",
            f"erasures    : {self.n_erasures} / {self.n_total_bits} bits",
            f"confidence  : {self.confidence:.1%}",
            f"avg votes   : {self.avg_votes:.1f} per bit",
        ]
        if self.channel_survival:
            lines.append("survival by channel:")
            for ch, rate in self.channel_survival.items():
                lines.append(f"  {ch:<15}: {rate:.0%}")
        return "\n".join(lines)


# ── Watermarker ───────────────────────────────────────────────────────────────

class MultiChannelWatermarker:
    """
    Spread-spectrum multi-channel watermarker for Python code.

    Every available site participates — no subset selection.
    Robustness scales automatically with code length.
    """

    SAFE_CHANNELS = {ChannelType.AUG_ASSIGN, ChannelType.COMPARE_DIR,
                     ChannelType.EQUALITY_DIR, ChannelType.OPERAND_ORDER,
                     ChannelType.LIST_COMP, ChannelType.TERNARY,
                     ChannelType.NONE_CHECK, ChannelType.EMPTY_COLL}
    ALL_CHANNELS  = {ChannelType.AUG_ASSIGN, ChannelType.NESTED_COND,
                     ChannelType.ELSE_RETURN, ChannelType.COMPARE_DIR,
                     ChannelType.EQUALITY_DIR, ChannelType.OPERAND_ORDER,
                     ChannelType.LIST_COMP, ChannelType.TERNARY,
                     ChannelType.NONE_CHECK, ChannelType.EMPTY_COLL}

    def __init__(
        self,
        key: Optional[ECCKey] = None,
        t: int = 4,
        enabled_channels: Optional[set] = None,
        msg_chars: int = DEFAULT_MSG_CHARS,
        bits_per_char: int = DEFAULT_BITS_PER_CHAR,
        fixed_capacity: bool = False,
        code: str = 'compact',
        assignment: str = 'coverage',
        guards: bool = True,
    ) -> None:
        """
        Args (additions):
          code: 'compact' (default) — random binary linear code, 4t check bits.
                                       Codeword = 24 + 4t bits.
                                       Empirical: ≤ 2t-1 erasures w.h.p.
                'rs16'              — Reed-Solomon over GF(16), 4-bit symbols.
                                       Codeword = (6 + 2t) × 4 = 24 + 8t bits.
                                       Provable MDS: ≤ 2t symbol erasures.
                                       Supports t ∈ {2, 4} only (block length cap).
          guards: enforce the binding and type guards of core.guards, so that
                  every transformation preserves behavior; a file is accepted
                  only if its guarded embedding round-trips.
        """
        self.key  = key or default_key()
        if assignment not in ('coverage', 'uniform_legacy'):
            raise ValueError(f'unknown assignment profile: {assignment}')
        self.assignment = assignment
        self.guards = guards
        self._assign_bits = (_compute_bit_assignment if assignment == 'coverage'
                             else _compute_uniform_bit_assignment)
        self.t    = t
        self.enabled_channels = (
            enabled_channels if enabled_channels is not None else self.SAFE_CHANNELS
        )
        self.msg_chars      = msg_chars
        self.fixed_capacity = fixed_capacity  # if True, use exactly n_codeword_bits sites (1 vote/bit)
        self.bits_per_char  = bits_per_char
        self.n_msg_symbols      = compute_msg_symbols(msg_chars, bits_per_char)
        self.n_msg_bits         = msg_chars * bits_per_char
        if code not in ('compact', 'rs16'):
            raise ValueError(f"unknown code mode {code!r} (use 'compact' or 'rs16')")
        if code == 'rs16' and t not in (2, 4):
            raise ValueError(f"rs16 only supports t ∈ {{2, 4}} (got t={t}); GF(16) block length cap n ≤ 15")
        if code == 'rs16' and self.n_msg_bits != 24:
            raise ValueError("rs16 currently requires a 24-bit message (msg_chars=4, bits_per_char=6)")
        self.code = code
        if code == 'compact':
            self.n_codeword_symbols = self.n_msg_symbols + 2 * t
            self.n_codeword_bits    = self.n_codeword_symbols * 2
        else:  # rs16
            n_rs_syms = rs_gf16.K_MSG + 2 * t                  # 6 + 2t GF(16) symbols
            self.n_codeword_symbols = n_rs_syms                 # for spread-spectrum bookkeeping
            self.n_codeword_bits    = n_rs_syms * 4             # 4 bits per GF(16) symbol

    # ── Code dispatch (encode/decode bits ↔ symbols) ──────────────────────

    def _encode_to_bits(self, msg_symbols: List[int]) -> List[int]:
        """Encode the GF(4) message symbols into a flat bit list of length
        n_codeword_bits, dispatched on self.code."""
        if self.code == 'compact':
            cw_syms = rs_encode_compact(msg_symbols, self.t, self.n_msg_symbols)
            return _symbols_to_bits(cw_syms, self.n_codeword_bits)
        # rs16: repack 24 message bits → 6 GF(16) symbols, then RS-encode, then unpack
        msg_bits = _symbols_to_bits(msg_symbols, self.n_msg_bits)
        gf16_msg = rs_gf16.bits_to_symbols(msg_bits)
        cw_syms  = rs_gf16.rs_encode(gf16_msg, self.t)
        # Unpack GF(16) codeword symbols to bit list
        bits: List[int] = []
        for s in cw_syms:
            bits.append((s >> 3) & 1)
            bits.append((s >> 2) & 1)
            bits.append((s >> 1) & 1)
            bits.append(s & 1)
        return bits

    def _decode_from_bits(self, received_bits: List[Optional[int]]) -> Optional[List[int]]:
        """Decode the bit-level received word into a GF(4) message symbol list,
        dispatched on self.code. Returns the list of msg_symbols or None."""
        if self.code == 'compact':
            syms: List[Optional[int]] = []
            for i in range(0, self.n_codeword_bits, 2):
                b0 = received_bits[i]
                b1 = received_bits[i + 1] if i + 1 < self.n_codeword_bits else None
                syms.append(None if (b0 is None or b1 is None) else (b0 << 1) | b1)
            return rs_decode_erasures_compact(syms, self.t, self.n_msg_symbols)
        # rs16: pack received bits into 4-bit GF(16) symbols; ANY bit unknown → erase symbol
        gf16_recv: List[Optional[int]] = []
        for i in range(0, self.n_codeword_bits, 4):
            quad = received_bits[i:i+4]
            if any(b is None for b in quad):
                gf16_recv.append(None)
            else:
                gf16_recv.append((quad[0] << 3) | (quad[1] << 2) | (quad[2] << 1) | quad[3])
        gf16_msg = rs_gf16.rs_decode_erasures(gf16_recv, self.t)
        if gf16_msg is None:
            return None
        # Repack 6 GF(16) symbols (24 bits) → 12 GF(4) symbols
        bits: List[int] = []
        for s in gf16_msg:
            bits.append((s >> 3) & 1)
            bits.append((s >> 2) & 1)
            bits.append((s >> 1) & 1)
            bits.append(s & 1)
        return [(bits[i] << 1) | bits[i+1] for i in range(0, len(bits), 2)]

    # ── Embed ─────────────────────────────────────────────────────────────

    def embed(self, source: str, model_name: str) -> Tuple[str, MCEmbedManifest]:
        with _G.enabled(self.guards):
            marked, manifest = self._embed_impl(source, model_name)
        if self.guards:
            # frozen placeholders carry no bits, so admit only files that round-trip
            r = self.detect(marked)
            if not (r.success and r.recovered_name == model_name):
                raise ValueError('Insufficient effective capacity under guards: '
                                 'the guarded embedding does not round-trip.')
        return marked, manifest

    def _embed_impl(self, source: str, model_name: str) -> Tuple[str, MCEmbedManifest]:
        """
        Watermark *source* with *model_name*.

        Pipeline:
          1. Normalize structural channels + variable names to canonical form
          2. Extend single-word variables
          3. Build unified site pool (ALL sites)
          4. Encode message → RS codeword
          5. Assign every site a codeword bit position (ECC pseudo-random)
          6. Transform each site to encode its assigned codeword bit(s)
        """
        # 1. Structural normalization
        source = normalize_structural(source)

        # 1b. Variable normalization → snake_case
        all_vars = extract_variables(source, embeddable_only=False)
        norm_map = {
            v: apply_convention(v, Convention.snake_case)
            for v in all_vars
            if not v.startswith('_') and apply_convention(v, Convention.snake_case) != v
        }
        if norm_map:
            source = rename_variables(source, norm_map)

        # 2. Extend single-word variables
        source, _ = extend_single_word_variables(source)

        # 3. Build pool
        variables       = extract_variables(source, embeddable_only=True)
        struct_sites    = [
            s for s in extract_structural_sites(source)
            if s.channel in self.enabled_channels
        ]
        pool = _build_unified_pool(variables, struct_sites)
        if self.fixed_capacity:
            pool = _truncate_pool(pool, self.n_codeword_bits)

        total_capacity = sum(s.bit_width for s in pool)
        if total_capacity < self.n_codeword_bits:
            raise ValueError(
                f"Insufficient capacity: {total_capacity} bits available "
                f"({len(variables)} vars × 2 + {len(struct_sites)} struct × 1), "
                f"need {self.n_codeword_bits}."
            )

        # 4. RS encode
        msg_symbols   = encode_message(model_name, self.msg_chars, self.bits_per_char)
        codeword_bits = self._encode_to_bits(msg_symbols)

        # 5. Assign bit positions to all sites
        assignments = self._assign_bits(
            pool, self.key, self.n_codeword_bits, self.n_codeword_symbols,
        )

        # 6. Build rename_map and struct_assignments
        rename_map:       Dict[str, str] = {}
        struct_assignments: dict         = {}

        for site, bit_positions in assignments:
            if site.channel == ChannelType.VARIABLE:
                b0   = codeword_bits[bit_positions[0]]
                b1   = codeword_bits[bit_positions[1]]
                sym  = (b0 << 1) | b1
                conv = Convention(sym)
                rename_map[site.var_name] = apply_convention(site.var_name, conv)
            else:
                bit_val = codeword_bits[bit_positions[0]]
                struct_assignments[site.struct_idx] = (site.channel, bit_val)

        # Votes-per-bit for manifest / diagnostics
        votes_per_bit = [0] * self.n_codeword_bits
        for _, bit_positions in assignments:
            for bp in bit_positions:
                votes_per_bit[bp] += 1

        # Apply transforms (structural first, then renames)
        watermarked = apply_structural_transforms(source, struct_assignments)
        if rename_map:
            watermarked = rename_variables(watermarked, rename_map)

        manifest = MCEmbedManifest(
            model_name=model_name,
            t=self.t,
            n_msg_bits=self.n_msg_bits,
            n_codeword_bits=self.n_codeword_bits,
            message_bits=_symbols_to_bits(msg_symbols, self.n_msg_bits),
            codeword_bits=codeword_bits,
            pool_size=len(pool),
            n_variables=len(variables),
            n_structural=len(struct_sites),
            rename_map=rename_map,
            structural_assignments=struct_assignments,
            votes_per_bit=votes_per_bit,
        )
        return watermarked, manifest

    # ── Detect ────────────────────────────────────────────────────────────

    def detect(self, source: str) -> MCDetectionResult:
        with _G.enabled(self.guards):
            return self._detect_with_votes(source)[0]

    def _detect_with_votes(self, source: str):
        """
        Extract watermark from *source* using majority-vote spread-spectrum detection.

        Pipeline:
          1. Build canonical source (all normalizations) → for site identification
          2. Build var-only source (only vars normalized) → for reading structural bits
          3. Rebuild pool + bit assignments (deterministic, same as embed)
          4. Read each site; accumulate votes per bit position
          5. Majority vote → hard bits → RS decode → model name
        """
        det_ctx = _G.ctx_of(source) if _G.is_active() else None

        # 1. Canonical source
        source_canonical = normalize_structural(source)
        vars_c = extract_variables(source_canonical, embeddable_only=False)
        cnorm = {
            v: apply_convention(v, Convention.snake_case)
            for v in vars_c
            if not v.startswith('_') and apply_convention(v, Convention.snake_case) != v
        }
        if cnorm:
            source_canonical = rename_variables(source_canonical, cnorm)
        source_canonical, _ = extend_single_word_variables(source_canonical)

        # 2. Var-only source (preserves structural bit values)
        vars_raw = extract_variables(source, embeddable_only=False)
        vnorm = {
            v: apply_convention(v, Convention.snake_case)
            for v in vars_raw
            if not v.startswith('_') and apply_convention(v, Convention.snake_case) != v
        }
        source_var_only = rename_variables(source, vnorm) if vnorm else source
        source_var_only, _ = extend_single_word_variables(source_var_only)

        # 3. Rebuild pool
        variables_c  = extract_variables(source_canonical, embeddable_only=True)
        struct_sites = [
            s for s in extract_structural_sites(source_canonical)
            if s.channel in self.enabled_channels
        ]
        pool = _build_unified_pool(variables_c, struct_sites)
        if self.fixed_capacity:
            pool = _truncate_pool(pool, self.n_codeword_bits)

        if not pool:
            return MCDetectionResult(
                success=False, recovered_name=None, n_erasures=0,
                t=self.t, n_total_bits=0, n_var_bits_ok=0,
                n_struct_bits_ok=0, confidence=0.0,
                channel_survival={}, avg_votes=0.0,
            ), {}

        # Read structural bits (canonical tree for IDs, var-only for values)
        struct_bits = read_structural_bits_parallel(source_canonical, source_var_only)

        # Variable name mapping: canonical name → watermarked name
        all_vars_wm  = extract_variables(source, embeddable_only=False)
        all_vars_can = extract_variables(source_canonical, embeddable_only=False)
        var_actual_map = {
            can: all_vars_wm[i] if i < len(all_vars_wm) else can
            for i, can in enumerate(all_vars_can)
        }

        # Bit assignments (same key, same pool order → identical to embed)
        assignments = self._assign_bits(
            pool, self.key, self.n_codeword_bits, self.n_codeword_symbols,
        )

        # 4. Read all site values (before voting)
        site_reads: list = []  # [(site, bit_positions, conv_or_bit)]
        channel_counts: Dict[str, List[int]] = {}

        for site, bit_positions in assignments:
            ch = site.channel.value
            if ch not in channel_counts:
                channel_counts[ch] = [0, 0]

            if site.channel == ChannelType.VARIABLE:
                channel_counts[ch][0] += 2
                actual = var_actual_map.get(site.var_name, site.var_name)
                conv   = (None if det_ctx is not None and det_ctx.blocks(actual)
                          else detect_convention(actual))
                site_reads.append((site, bit_positions, conv))
                if conv is not None:
                    channel_counts[ch][1] += 2
            else:
                channel_counts[ch][0] += 1
                bv = None
                if site.struct_idx is not None and site.struct_idx < len(struct_bits):
                    bv = struct_bits[site.struct_idx]
                site_reads.append((site, bit_positions, bv))
                if bv is not None:
                    channel_counts[ch][1] += 1

        channel_survival = {
            ch: cast / tot if tot > 0 else 0.0
            for ch, (tot, cast) in channel_counts.items()
        }

        # 5. Majority vote + RS decode
        votes: Dict[int, List[int]] = defaultdict(list)
        n_var_ok = n_struct_ok = 0

        for site, bit_positions, val in site_reads:
            if site.channel == ChannelType.VARIABLE:
                conv = val
                if conv is None:
                    continue
                sym = int(conv)
                votes[bit_positions[0]].append((sym >> 1) & 1)
                votes[bit_positions[1]].append(sym & 1)
                n_var_ok += 2
            else:
                if val is not None:
                    votes[bit_positions[0]].append(val)
                    n_struct_ok += 1

        # Majority vote
        received_bits: List[Optional[int]] = []
        for bp in range(self.n_codeword_bits):
            v = votes.get(bp, [])
            if not v:
                received_bits.append(None)
            else:
                ones  = sum(v)
                zeros = len(v) - ones
                if ones > zeros:
                    received_bits.append(1)
                elif zeros > ones:
                    received_bits.append(0)
                else:
                    received_bits.append(None)

        # RS decode (dispatch on code mode)
        msg = self._decode_from_bits(received_bits)
        name = decode_message(msg, self.msg_chars, self.bits_per_char) if msg is not None else None
        n_erasures = sum(1 for b in received_bits if b is None)
        total_cast = sum(len(v) for v in votes.values())
        ok = name is not None and len(name) > 0

        n_total   = self.n_codeword_bits
        avg_votes = total_cast / n_total if n_total > 0 else 0.0
        conf      = (n_total - n_erasures) / n_total if n_total > 0 else 0.0

        return MCDetectionResult(
            success=ok,
            recovered_name=name,
            n_erasures=n_erasures,
            t=self.t,
            n_total_bits=n_total,
            n_var_bits_ok=n_var_ok,
            n_struct_bits_ok=n_struct_ok,
            confidence=conf,
            channel_survival=channel_survival,
            avg_votes=avg_votes,
        ), votes
