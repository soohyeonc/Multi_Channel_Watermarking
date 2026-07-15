"""
Message encoding: model name string <-> list of GF(4) symbols.

Supports two encodings:
  - 8-bit ASCII: 4 chars = 32 bits = 16 symbols  (legacy)
  - 6-bit compact: 4 chars = 24 bits = 12 symbols (default)
                   3 chars = 18 bits =  9 symbols

6-bit alphabet (64 chars):
  a-z  = 0..25
  A-Z  = 26..51
  0-9  = 52..61
  _    = 62
  null = 63  (padding)
"""

from __future__ import annotations
from typing import List, Optional

# ── Defaults ──────────────────────────────────────────────────────────────────

DEFAULT_MSG_CHARS    = 4
DEFAULT_BITS_PER_CHAR = 6

# Derived defaults (for backward compat imports)
MESSAGE_CHARS   = DEFAULT_MSG_CHARS
MESSAGE_BITS    = DEFAULT_MSG_CHARS * DEFAULT_BITS_PER_CHAR
MESSAGE_SYMBOLS = MESSAGE_BITS // 2


# ── 6-bit character table ────────────────────────────────────────────────────

_ENCODE_6BIT = {}
_DECODE_6BIT = {}

def _init_table():
    idx = 0
    for c in 'abcdefghijklmnopqrstuvwxyz':
        _ENCODE_6BIT[c] = idx; _DECODE_6BIT[idx] = c; idx += 1
    for c in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ':
        _ENCODE_6BIT[c] = idx; _DECODE_6BIT[idx] = c; idx += 1
    for c in '0123456789':
        _ENCODE_6BIT[c] = idx; _DECODE_6BIT[idx] = c; idx += 1
    _ENCODE_6BIT['_'] = idx; _DECODE_6BIT[idx] = '_'; idx += 1
    # idx=63 is null/padding
    _DECODE_6BIT[63] = '\x00'

_init_table()


# ── Encode / decode ──────────────────────────────────────────────────────────

def encode_message(
    name: str,
    n_chars: int = DEFAULT_MSG_CHARS,
    bits_per_char: int = DEFAULT_BITS_PER_CHAR,
) -> List[int]:
    """
    Encode a model name into GF(4) symbols.

    6-bit mode: uses compact 64-char alphabet.
    8-bit mode: uses raw ASCII (legacy).
    """
    n_bits = n_chars * bits_per_char
    n_symbols = n_bits // 2

    if bits_per_char == 6:
        # Pad / truncate
        padded = name[:n_chars].ljust(n_chars, '\x00')
        bits = ''
        for ch in padded:
            val = _ENCODE_6BIT.get(ch, 63)   # unknown -> null
            bits += format(val, '06b')
    else:
        # 8-bit ASCII (legacy)
        name_bytes = name.encode('ascii', errors='replace').ljust(n_chars, b'\x00')[:n_chars]
        bits = ''.join(format(b, '08b') for b in name_bytes)

    return [int(bits[i:i+2], 2) for i in range(0, n_bits, 2)]


def decode_message(
    symbols: List[int],
    n_chars: int = DEFAULT_MSG_CHARS,
    bits_per_char: int = DEFAULT_BITS_PER_CHAR,
) -> Optional[str]:
    """
    Decode GF(4) symbols back to a model name string.

    Returns None if decoding fails.
    """
    n_bits = n_chars * bits_per_char
    n_symbols = n_bits // 2

    if len(symbols) != n_symbols:
        return None

    bits = ''.join(format(s, '02b') for s in symbols)

    try:
        chars = []
        for i in range(0, n_bits, bits_per_char):
            val = int(bits[i:i+bits_per_char], 2)
            if bits_per_char == 6:
                ch = _DECODE_6BIT.get(val, '\x00')
            else:
                ch = chr(val) if val > 0 else '\x00'
            if ch == '\x00':
                break
            chars.append(ch)
        return ''.join(chars) if chars else None
    except (ValueError, UnicodeDecodeError):
        return None


def compute_msg_symbols(n_chars: int, bits_per_char: int) -> int:
    """Return number of GF(4) symbols for given config."""
    return (n_chars * bits_per_char) // 2


# ── Self-test ─────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    print("=== 6-bit encoding (default) ===")
    for name in ["gpt4", "llm1", "clde", "opus", "gp4", "Cl3"]:
        for nc in [3, 4]:
            syms = encode_message(name, n_chars=nc, bits_per_char=6)
            back = decode_message(syms, n_chars=nc, bits_per_char=6)
            n_bits = nc * 6
            tag = f"{nc}c/{n_bits}b"
            ok = (back == name[:nc]) or (back == name and len(name) <= nc)
            print(f"  '{name}' ({tag}) -> {syms} -> '{back}'  {'ok' if ok else 'MISMATCH'}")

    print("\n=== 8-bit encoding (legacy) ===")
    for name in ["gpt4", "llm1", "clde", "opus"]:
        syms = encode_message(name, n_chars=4, bits_per_char=8)
        back = decode_message(syms, n_chars=4, bits_per_char=8)
        print(f"  '{name}' (4c/32b) -> {syms} -> '{back}'  {'ok' if back == name else 'MISMATCH'}")
