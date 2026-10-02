"""
Elliptic Curve Cryptography helpers for variable selection.

Curve: y^2 = x^3 + ax + b over GF(p)
Default: secp256k1 (SEC 2), y^2 = x^3 + 7 over GF(2^256 - 2^32 - 977),
order ~2^256. A toy curve (GF(127), order=101) is preserved as
toy_key() for legacy tests only.

The private key K produces a base point K*G. We then walk the sequence
1*KG, 2*KG, ..., n*KG and use the x-coordinates to drive a shrinking-pool
variable selector.

Why ECC for selection?
  - The sequence is deterministic (reproducible with same key)
  - It looks pseudorandom to anyone without K
  - Different keys produce completely different variable selections
  - Under ECDLP, the sequence is hard to predict without K
"""

from __future__ import annotations
from dataclasses import dataclass
from typing import List, Optional, Tuple


Point = Optional[Tuple[int, int]]   # None = point at infinity


# ── Field / curve arithmetic ──────────────────────────────────────────────────

def _mod_inv(a: int, p: int) -> int:
    return pow(a, p - 2, p)

def _point_add(P1: Point, P2: Point, p: int, a: int) -> Point:
    if P1 is None: return P2
    if P2 is None: return P1
    if P1[0] == P2[0] and (P1[1] != P2[1] or P1[1] == 0):
        return None   # P + (-P) or 2·(y=0 point)
    if P1 == P2:
        lam = (3 * P1[0] ** 2 + a) * _mod_inv(2 * P1[1], p) % p
    else:
        lam = (P2[1] - P1[1]) * _mod_inv(P2[0] - P1[0], p) % p
    x = (lam ** 2 - P1[0] - P2[0]) % p
    y = (lam * (P1[0] - x) - P1[1]) % p
    return (x, y)

def _scalar_mult(k: int, G: Point, p: int, a: int) -> Point:
    result: Point = None
    addend = G
    while k:
        if k & 1:
            result = _point_add(result, addend, p, a)
        addend = _point_add(addend, addend, p, a)
        k >>= 1
    return result

def _curve_order(G: Point, p: int, a: int) -> int:
    """Compute order of G by walking until point at infinity."""
    cur = G
    order = 1
    while cur is not None:
        cur = _point_add(cur, G, p, a)
        order += 1
        if order > 10 * p:   # safety
            raise ValueError("order exceeds bound — bad curve?")
    return order


# ── Public API ────────────────────────────────────────────────────────────────

@dataclass
class ECCKey:
    """Holds curve parameters and private key."""
    p: int       # field prime
    a: int       # curve coefficient a
    b: int       # curve coefficient b
    G: Tuple[int, int]   # generator point
    K: int       # private scalar
    order: int   # order of G

    @property
    def KG(self) -> Point:
        return _scalar_mult(self.K, self.G, self.p, self.a)

    def point_sequence(self, n: int) -> List[Tuple[int, int]]:
        """
        Generate the sequence  1·KG, 2·KG, ..., n·KG.

        If n > order the sequence wraps (same x-coordinates appear
        again, but pool shrinks each time so variable selection
        remains injective across the full run).
        """
        if n > self.order and self.order < n:
            # Warn but proceed — pool mechanism handles repeats
            import warnings
            warnings.warn(
                f"Requested {n} points but curve order is only {self.order}. "
                "Points will repeat; selection is still correct but security "
                "is reduced. Consider a larger prime p.",
                stacklevel=2,
            )
        base = self.KG
        points = []
        cur: Point = None
        for _ in range(n):
            cur = _point_add(cur, base, self.p, self.a)
            if cur is None:
                # Hit point at infinity — restart from base
                cur = base
            points.append(cur)
        return points

    def x_sequence(self, n: int) -> List[int]:
        """
        Return the x-coordinates of 1·KG, 2·KG, ..., n·KG.

        Used for pseudo-random spread-spectrum bit assignment.
        """
        pts = self.point_sequence(n)
        return [pt[0] for pt in pts]

    def pseudo_random_assignment(self, n_sites: int, n_positions: int) -> List[int]:
        """
        Assign n_sites to n_positions using ECC-driven shuffled permutations.

        Each full cycle covers all n_positions exactly once (even distribution).
        Within each cycle, the ordering is a pseudo-random permutation derived
        from the ECC x-coordinate sequence.

        Returns a list of length n_sites where result[i] is the assigned position
        for site i.
        """
        n_full_cycles = n_sites // n_positions
        n_remainder   = n_sites % n_positions

        # We need enough x-coordinates for a Fisher-Yates-style shuffle
        # Each cycle of n_positions needs n_positions x-values to shuffle
        total_x_needed = (n_full_cycles + (1 if n_remainder else 0)) * n_positions
        xs = self.x_sequence(total_x_needed)

        assignments = []
        x_idx = 0
        for cycle in range(n_full_cycles + (1 if n_remainder else 0)):
            # Build a permutation of [0, n_positions) using Fisher-Yates
            # with ECC x-coordinates as the random source
            perm = list(range(n_positions))
            for i in range(n_positions - 1, 0, -1):
                j = xs[x_idx] % (i + 1)
                x_idx += 1
                perm[i], perm[j] = perm[j], perm[i]

            if cycle < n_full_cycles:
                assignments.extend(perm)
            else:
                # Last partial cycle: take only n_remainder items
                assignments.extend(perm[:n_remainder])

        return assignments

    def select_indices(
        self,
        n_symbols: int,
        pool_size: int,
    ) -> List[int]:
        """
        Return a list of n_symbols distinct indices drawn from
        [0, pool_size) using the ECC point sequence.

        Algorithm (shrinking pool, no replacement):
          For each point i·KG with x-coordinate x_i:
            idx = x_i mod current_pool_size
            selected = pool[idx]
            remove pool[idx]
        """
        if n_symbols > pool_size:
            raise ValueError(
                f"Cannot select {n_symbols} distinct items from pool of {pool_size}"
            )
        points = self.point_sequence(n_symbols)
        pool = list(range(pool_size))
        selected = []
        for pt in points:
            x_i = pt[0]
            idx = x_i % len(pool)
            selected.append(pool[idx])
            pool.pop(idx)
        return selected


# ── secp256k1 (production-grade curve, default) ──────────────────────────────

# secp256k1 domain parameters (SEC 2, Bitcoin / Ethereum)
SECP256K1_P = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFFC2F
SECP256K1_A = 0
SECP256K1_B = 7
SECP256K1_GX = 0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798
SECP256K1_GY = 0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8
SECP256K1_N  = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141


def secp256k1_key(K: int = 7) -> ECCKey:
    """
    Production-grade secp256k1 curve: y^2 = x^3 + 7 over GF(p_256).
    Order n is ~2^256. Scalar K defaults to 7; any 1 <= K < SECP256K1_N is valid.
    The curve order is passed explicitly to avoid an O(n) walk in _curve_order.
    """
    if not (1 <= K < SECP256K1_N):
        raise ValueError(f"scalar K must satisfy 1 <= K < n; got {K}")
    return ECCKey(
        p=SECP256K1_P, a=SECP256K1_A, b=SECP256K1_B,
        G=(SECP256K1_GX, SECP256K1_GY), K=K, order=SECP256K1_N,
    )


# ── Default key (secp256k1, used throughout the system) ───────────────────────

def default_key() -> ECCKey:
    """Default ECC key. Uses secp256k1 with scalar K=7."""
    return secp256k1_key(K=7)


def toy_key() -> ECCKey:
    """
    Small toy curve y^2 = x^3 + 2x + 7 over GF(127), order=101, G=(2,107), K=7.
    Historical experiment key. Use only for reproducing archived experiments,
    never as a security parameter for a deployment.
    """
    return ECCKey(p=127, a=2, b=7, G=(2, 107), K=7, order=101)


def experiment_key(curve: str = 'legacy', scalar: int = 7) -> ECCKey:
    """Select the documented experiment curve without changing library defaults."""
    if curve == 'secp256k1':
        return secp256k1_key(scalar)
    if curve == 'legacy':
        if scalar <= 0 or scalar % 101 == 0:
            raise ValueError('legacy scalar must be positive and nonzero modulo 101')
        return ECCKey(p=127, a=2, b=7, G=(2, 107), K=scalar, order=101)
    raise ValueError(f'unknown curve: {curve}')


def make_key(K: int, p: int = SECP256K1_P, a: int = SECP256K1_A, b: int = SECP256K1_B,
             G: Tuple[int, int] = (SECP256K1_GX, SECP256K1_GY),
             order: Optional[int] = SECP256K1_N) -> ECCKey:
    """
    Create a key with a custom private scalar K on secp256k1 by default.
    To use a different curve, pass (p, a, b, G) and optionally order.
    If order is None, it will be computed with _curve_order (O(order) walk,
    infeasible for large curves).
    """
    if order is None:
        order = _curve_order(G, p, a)
    return ECCKey(p=p, a=a, b=b, G=G, K=K, order=order)


# ── Self-test ─────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    key = default_key()
    print(f"Curve: y^2 = x^3 + {key.a}x + {key.b} over GF({key.p})")
    print(f"G = {key.G},  K = {key.K},  K·G = {key.KG},  order = {key.order}")
    pts = key.point_sequence(24)
    print(f"\nFirst 24 points (i·KG):")
    for i, pt in enumerate(pts, 1):
        print(f"  {i:>3}·KG = {str(pt):<14}  x={pt[0]}")
    indices = key.select_indices(24, 27)
    print(f"\nSelected variable indices (n=24, pool=27):")
    print(f"  {indices}")
    print(f"  all distinct: {len(set(indices)) == 24}")
