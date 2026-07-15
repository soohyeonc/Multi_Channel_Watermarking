"""
Erasure-correcting code for 2-bit symbols (conventions {0,1,2,3}).

WHY NOT PURE GF(4) RS:
  RS over GF(q) has max block length q-1.  GF(4)→3, need 24+ → not possible.

IMPLEMENTATION:
  Binary systematic linear code (equivalent to a random linear code over GF(2)).
  Message: 16 symbols × 2 bits = 32 bits.
  Check:   2t symbols × 2 bits = 4t check bits.
  Decoding: Gaussian elimination over GF(2) for known-position erasures.

CORRECTION CAPACITY (erasures only):
  2t check symbols = 4t check bits → corrects up to 2t symbol erasures.

  t=2 →  4 check syms → corrects ≤ 4 renamed variables
  t=4 →  8 check syms → corrects ≤ 8 renamed variables
  t=8 → 16 check syms → corrects ≤ 16 renamed variables

NOTE ON ERRORS vs ERASURES:
  This decoder handles ERASURES (position known, value unknown).
  Variables renamed to ambiguous names (detect_convention returns None)
  are erasures. Variables renamed to recognisable conventions (wrong value
  but position known) are errors; those require a separate error-correction
  pass not implemented here.  The attack simulator should use names that
  produce detect_convention=None to match this model.
"""

from __future__ import annotations

import hashlib
from typing import List, Optional

DEFAULT_MSG_SYMBOLS = 16
BITS_PER_SYMBOL = 2


def _make_H(n_check: int, n_msg: int, seed: str = "wm_rs") -> List[List[int]]:
    return [
        [hashlib.sha256(f"{seed}:{i}:{j}".encode()).digest()[0] & 1
         for j in range(n_msg)]
        for i in range(n_check)
    ]


def _gf2_solve(A: List[List[int]], b: List[int]) -> Optional[List[int]]:
    m, n = len(A), (len(A[0]) if A else 0)
    mat = [row[:] + [bv] for row, bv in zip(A, b)]
    pivots, ri = [], 0
    for cj in range(n):
        p = next((r for r in range(ri, m) if mat[r][cj]), None)
        if p is None:
            continue
        mat[ri], mat[p] = mat[p], mat[ri]
        pivots.append((ri, cj))
        for r in range(m):
            if r != ri and mat[r][cj]:
                mat[r] = [mat[r][k] ^ mat[ri][k] for k in range(n + 1)]
        ri += 1
        if ri == m:
            break
    x = [0] * n
    for r, c in pivots:
        x[c] = mat[r][n]
    for r in range(m):
        if sum(mat[r][j] * x[j] for j in range(n)) % 2 != mat[r][n]:
            return None
    return x


def _to_bits(syms: List[int]) -> List[int]:
    bits = []
    for s in syms:
        bits.append((s >> 1) & 1)
        bits.append(s & 1)
    return bits


def _to_syms(bits: List[int]) -> List[int]:
    return [(bits[i] << 1) | bits[i + 1] for i in range(0, len(bits), 2)]


def rs_encode(message: List[int], t: int = 4, n_msg_symbols: int = None) -> List[int]:
    """Systematic encode: message (n_msg_symbols syms) + 2t check symbols."""
    if n_msg_symbols is None:
        n_msg_symbols = len(message)
    nmb = n_msg_symbols * BITS_PER_SYMBOL
    ncb = t * BITS_PER_SYMBOL * 2
    mb = _to_bits(message)
    H = _make_H(ncb, nmb)
    cb = [sum(H[i][j] * mb[j] for j in range(nmb)) % 2 for i in range(ncb)]
    return list(message) + _to_syms(cb)


def rs_syndromes(codeword: List[int], t: int, n_msg_symbols: int = None) -> List[int]:
    """4t syndrome bits; all zero iff valid."""
    if n_msg_symbols is None:
        n_msg_symbols = len(codeword) - 2 * t
    k = n_msg_symbols
    mb, cb = _to_bits(codeword[:k]), _to_bits(codeword[k:])
    H = _make_H(len(cb), len(mb))
    return [(sum(H[i][j] * mb[j] for j in range(len(mb))) ^ cb[i]) % 2
            for i in range(len(cb))]


def rs_decode_erasures(received: List[Optional[int]], t: int = 4, n_msg_symbols: int = None) -> Optional[List[int]]:
    """
    Decode received codeword with None at erased (renamed) positions.
    Returns recovered message symbols, or None if too many erasures.

    Capacity: corrects up to 2t erasures.
    """
    if n_msg_symbols is None:
        n_msg_symbols = len(received) - 2 * t
    k = n_msg_symbols
    ncs = len(received) - k
    ncb = ncs * BITS_PER_SYMBOL
    nmb = k * BITS_PER_SYMBOL
    H = _make_H(ncb, nmb)

    all_bits: List[Optional[int]] = []
    for sym in received:
        if sym is None:
            all_bits.extend([None, None])
        else:
            all_bits.append((sym >> 1) & 1)
            all_bits.append(sym & 1)

    mb, cb = all_bits[:nmb], all_bits[nmb:]
    erased_m = [i for i, b in enumerate(mb) if b is None]
    erased_c = [i for i, b in enumerate(cb) if b is None]
    n_unk = len(erased_m) + len(erased_c)

    if n_unk > ncb:
        return None

    all_er = [('m', p) for p in erased_m] + [('c', p) for p in erased_c]
    vi = {v: i for i, v in enumerate(all_er)}
    nv = len(all_er)

    rows, rhs = [], []
    for i in range(ncb):
        row, r = [0] * nv, 0
        for j in range(nmb):
            if not H[i][j]:
                continue
            if mb[j] is None:
                row[vi[('m', j)]] ^= 1
            else:
                r ^= mb[j]
        if cb[i] is None:
            row[vi[('c', i)]] ^= 1
        else:
            r ^= cb[i]
        rows.append(row)
        rhs.append(r % 2)

    sol = _gf2_solve(rows, rhs)
    if sol is None:
        return None

    full = list(mb)
    for idx, (kind, pos) in enumerate(all_er):
        if kind == 'm':
            full[pos] = sol[idx]

    return None if any(b is None for b in full) else _to_syms(full)


if __name__ == "__main__":
    import sys, os
    sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
    from core.message import encode_message, decode_message

    msg = encode_message("gpt4")
    cw  = rs_encode(msg, t=4)
    print(f"msg  : {msg}")
    print(f"cw   : {cw}")
    print(f"check: {cw[16:]}")
    syns = rs_syndromes(cw, t=4)
    print(f"syns : {syns}  ({'ok' if not any(syns) else 'FAIL'})")
    for n in [0, 2, 4, 6, 8, 9]:
        rx = [None if i < n else cw[i] for i in range(24)]
        rec = rs_decode_erasures(rx, t=4)
        ok = rec == msg if rec else False
        print(f"  erase={n}: {'✓' if ok else '✗'}  {decode_message(rec) if rec else '-'}")
