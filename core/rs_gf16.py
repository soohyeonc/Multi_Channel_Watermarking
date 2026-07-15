"""
Reed-Solomon code over GF(2^4) with 4-bit symbols.

PROVABLY MDS: a (n, k) RS code over GF(q) corrects exactly up to
2t = n-k symbol erasures, as guaranteed by the Vandermonde structure of
the parity-check matrix. There is no probabilistic gap as in the random
binary fallback.

  GF(16) construction:
    * Field: GF(2^4) modulo irreducible poly x^4 + x + 1 (= 0x13)
    * Primitive element α = 2 (= x)
    * Max codeword length n ≤ q - 1 = 15 symbols → 60 bits
    * 24-bit message → k = 6 symbols (24 bits exactly)
    * Codeword length n = 6 + 2t symbols × 4 bits
        - t=2 → 10 syms = 40 bits
        - t=4 → 14 syms = 56 bits

  Layout: c[0..k-1] = message (systematic), c[k..n-1] = parity.
  Code constraint: H · c = 0, where H[j][i] = α^(i · (j+1)) for
  i ∈ [0, n) and j ∈ [0, 2t). H is Vandermonde and full-rank for any
  square subselection of columns.
"""

from __future__ import annotations
from typing import List, Optional, Tuple

# ── GF(16) arithmetic ────────────────────────────────────────────────────────

GF_POLY = 0x13   # x^4 + x + 1
GF_SIZE = 16
GF_ORDER = GF_SIZE - 1   # multiplicative order

GF_EXP: List[int] = [0] * (2 * GF_SIZE)
GF_LOG: List[int] = [0] * GF_SIZE
_x = 1
for _i in range(GF_ORDER):
    GF_EXP[_i] = _x
    GF_LOG[_x] = _i
    _x <<= 1
    if _x & GF_SIZE:
        _x ^= GF_POLY
for _i in range(GF_ORDER, 2 * GF_SIZE):
    GF_EXP[_i] = GF_EXP[_i - GF_ORDER]


def gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return GF_EXP[GF_LOG[a] + GF_LOG[b]]


def gf_inv(a: int) -> int:
    if a == 0:
        raise ZeroDivisionError("0 has no inverse in GF(16)")
    return GF_EXP[GF_ORDER - GF_LOG[a]]


def gf_pow(a: int, exp: int) -> int:
    """Compute α^(i·j) where a = α^i. Used: pass GF_EXP[(i*j) % GF_ORDER]."""
    if a == 0:
        return 0
    return GF_EXP[(GF_LOG[a] * exp) % GF_ORDER]


# ── Linear-system solver over GF(16) ─────────────────────────────────────────

def _gf16_solve(A: List[List[int]], b: List[int]) -> Optional[List[int]]:
    """Gaussian elimination over GF(16). Returns x s.t. A·x = b, or None."""
    m = len(A)
    n = len(A[0]) if A else 0
    mat = [row[:] + [bv] for row, bv in zip(A, b)]
    pivot_col_for_row: List[int] = []

    ri = 0
    for cj in range(n):
        p = next((r for r in range(ri, m) if mat[r][cj] != 0), None)
        if p is None:
            continue
        mat[ri], mat[p] = mat[p], mat[ri]
        inv = gf_inv(mat[ri][cj])
        mat[ri] = [gf_mul(v, inv) for v in mat[ri]]
        for r in range(m):
            if r != ri and mat[r][cj] != 0:
                factor = mat[r][cj]
                mat[r] = [mat[r][k] ^ gf_mul(factor, mat[ri][k])
                          for k in range(n + 1)]
        pivot_col_for_row.append(cj)
        ri += 1
        if ri == m:
            break

    if len(pivot_col_for_row) < n:
        return None  # under-determined

    # Consistency check
    for r in range(ri, m):
        if mat[r][n] != 0 and all(mat[r][j] == 0 for j in range(n)):
            return None

    x = [0] * n
    for r, c in enumerate(pivot_col_for_row):
        x[c] = mat[r][n]
    return x


# ── Encode / Decode ──────────────────────────────────────────────────────────

K_MSG = 6   # 6 GF(16) symbols = 24 message bits


def _vandermonde_row(positions: List[int], j: int) -> List[int]:
    """Row j of the Vandermonde matrix: V[i] = α^(positions[i] * (j+1))."""
    return [GF_EXP[(p * (j + 1)) % GF_ORDER] for p in positions]


def rs_encode(msg: List[int], t: int) -> List[int]:
    """
    Systematic Reed-Solomon encode over GF(16).

    Args:
      msg: list of K_MSG=6 message symbols, each in [0, 15].
      t  : RS parameter (corrects up to 2t symbol erasures).

    Returns:
      Codeword of length n = K_MSG + 2t.
      c[0..K_MSG-1] = msg, c[K_MSG..n-1] = parity, with H·c = 0.
    """
    if len(msg) != K_MSG:
        raise ValueError(f"message must be {K_MSG} symbols (got {len(msg)})")
    if any(s < 0 or s >= GF_SIZE for s in msg):
        raise ValueError("symbols must be in [0, 15]")
    nsym = 2 * t
    n = K_MSG + nsym
    if n > GF_ORDER:
        raise ValueError(f"GF(16) supports n ≤ {GF_ORDER}; t={t} gives n={n}")

    # Constraint: sum_i α^(i*(j+1)) c[i] = 0 for j = 0..nsym-1
    # Split: parity contribution = -msg contribution. Over GF(2), - = +.
    msg_positions = list(range(K_MSG))
    parity_positions = list(range(K_MSG, n))

    rhs: List[int] = []
    V_parity: List[List[int]] = []
    for j in range(nsym):
        msg_row = _vandermonde_row(msg_positions, j)
        rhs.append(sum(gf_mul(a, m) for a, m in zip(msg_row, msg)) ^ 0
                   if False else
                   _xor_sum(gf_mul(a, m) for a, m in zip(msg_row, msg)))
        V_parity.append(_vandermonde_row(parity_positions, j))

    parity = _gf16_solve(V_parity, rhs)
    if parity is None:
        raise RuntimeError("Vandermonde submatrix unexpectedly singular")
    return list(msg) + parity


def _xor_sum(it) -> int:
    s = 0
    for v in it:
        s ^= v
    return s


def rs_decode_erasures(received: List[Optional[int]], t: int) -> Optional[List[int]]:
    """
    Decode codeword with `None` at erased positions.

    Args:
      received: list of n = K_MSG + 2t symbols, with None at erased positions.
      t       : RS parameter used to encode.

    Returns:
      Recovered message (K_MSG symbols), or None if too many erasures.
      Provable correctness when erased ≤ 2t (MDS property).
    """
    nsym = 2 * t
    n = K_MSG + nsym
    if len(received) != n:
        raise ValueError(f"received length must be {n} (got {len(received)})")

    erased = [i for i, s in enumerate(received) if s is None]
    if len(erased) > nsym:
        return None

    known = [(i, s) for i, s in enumerate(received) if s is not None]
    known_pos = [p for p, _ in known]
    known_val = [v for _, v in known]

    # Parity-check rows: H[j][i] = α^(i*(j+1))
    # Constraint: sum_i H[j][i] * c[i] = 0
    # Split into known + unknown contributions:
    #   sum_{i ∈ erased} H[j][i] * e[i] = sum_{i ∈ known} H[j][i] * known[i]
    if not erased:
        # Verify the codeword
        for j in range(nsym):
            if _xor_sum(gf_mul(GF_EXP[(p * (j + 1)) % GF_ORDER], v)
                        for p, v in known) != 0:
                return None
        return list(received[:K_MSG])

    rhs = []
    for j in range(nsym):
        known_row = _vandermonde_row(known_pos, j)
        rhs.append(_xor_sum(gf_mul(a, v) for a, v in zip(known_row, known_val)))
    A = [_vandermonde_row(erased, j) for j in range(nsym)]

    # System has nsym equations, len(erased) ≤ nsym unknowns.
    # Vandermonde guarantees a unique solution exists when len(erased) ≤ nsym.
    # Use the first len(erased) equations to solve, then verify the rest.
    e_count = len(erased)
    sol = _gf16_solve(A[:e_count], rhs[:e_count])
    if sol is None:
        return None
    # Verify remaining equations
    for j in range(e_count, nsym):
        if _xor_sum(gf_mul(A[j][i], sol[i]) for i in range(e_count)) != rhs[j]:
            return None

    full = list(received)
    for idx, pos in enumerate(erased):
        full[pos] = sol[idx]
    return full[:K_MSG]


# ── Bit ↔ symbol packing (4 bits per GF(16) symbol) ──────────────────────────

def bits_to_symbols(bits: List[int]) -> List[int]:
    if len(bits) % 4 != 0:
        raise ValueError("bit length must be a multiple of 4")
    return [
        (bits[i] << 3) | (bits[i+1] << 2) | (bits[i+2] << 1) | bits[i+3]
        for i in range(0, len(bits), 4)
    ]


def symbols_to_bits(syms: List[Optional[int]]) -> List[Optional[int]]:
    bits: List[Optional[int]] = []
    for s in syms:
        if s is None:
            bits.extend([None, None, None, None])
        else:
            bits.append((s >> 3) & 1)
            bits.append((s >> 2) & 1)
            bits.append((s >> 1) & 1)
            bits.append(s & 1)
    return bits


# ── Self-test ────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    msg = [0xA, 0x3, 0x7, 0xF, 0x1, 0x5]
    print(f"msg     : {msg}")

    for t in (2, 4):
        cw = rs_encode(msg, t)
        n = K_MSG + 2 * t
        print(f"\n--- t={t}  (n={n} syms, {n*4} bits) ---")
        print(f"codeword: {cw}")
        # Verify H*c = 0
        nsym = 2 * t
        ok = all(_xor_sum(gf_mul(GF_EXP[(i*(j+1)) % GF_ORDER], cw[i])
                          for i in range(n)) == 0 for j in range(nsym))
        print(f"  parity check       : {'✓' if ok else '✗'}")
        # No-attack decode
        rec = rs_decode_erasures(list(cw), t)
        print(f"  no attack          : {'✓' if rec == msg else '✗'}")
        # Erasure tests
        for n_erase in [t, 2*t - 1, 2*t, 2*t + 1]:
            rx: List[Optional[int]] = list(cw)
            for i in range(min(n_erase, n)):
                rx[i] = None
            rec = rs_decode_erasures(rx, t)
            ok = (rec == msg)
            tag = "✓" if ok else "✗"
            note = "" if n_erase <= 2*t else "  (beyond bound)"
            print(f"  erase {n_erase:>2} positions  : {tag}{note}")
        # Random erasure stress: 100 trials at exactly 2t erasures
        import random
        rng = random.Random(0)
        passed = 0
        trials = 100
        for _ in range(trials):
            rx = list(cw)
            for p in rng.sample(range(n), 2*t):
                rx[p] = None
            if rs_decode_erasures(rx, t) == msg:
                passed += 1
        print(f"  random {2*t}-erasure stress (n=100): {passed}/100")
