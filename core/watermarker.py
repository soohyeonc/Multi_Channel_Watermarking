"""
Watermarker: ties ECC + RS + AST together.

Embedding pipeline:
  1. Parse AST → extract ordered variable list
  2. Encode model name → 16 GF(4) symbols
  3. RS encode → 24 symbols (t=4)
  4. ECC key → select 24 distinct variable indices from pool
  5. For each (variable, symbol): apply naming convention
  6. Rename in source → return watermarked source + manifest

Detection pipeline:
  1. Parse AST → extract variable list (same order)
  2. ECC key → re-derive same 24 variable indices
  3. For each selected variable: detect naming convention → symbol (or None=erasure)
  4. RS decode with erasures → recover 16 message symbols
  5. Decode → model name
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .ast_utils import (
    Convention, apply_convention, detect_convention,
    extract_variables, rename_variables, extend_single_word_variables,
)
from .ecc import ECCKey, default_key
from .message import (
    MESSAGE_SYMBOLS, decode_message, encode_message,
)
from .reed_solomon import rs_decode_erasures, rs_encode

# Minimum variables required (message + redundant symbols for t=4)
MIN_VARS_REQUIRED = MESSAGE_SYMBOLS + 8   # 16 + 8 = 24


@dataclass
class EmbedManifest:
    """Everything needed to understand / audit an embedding."""
    model_name:       str
    t:                int
    n_symbols:        int                   # 16 + 2t
    message_symbols:  List[int]
    codeword:         List[int]
    variables:        List[str]             # full ordered variable list
    assignments:      List[Tuple[int, str, int, str]]  # (var_idx, var_name, sym_val, conv_name)
    rename_map:       Dict[str, str]        # original → watermarked name

    def summary(self) -> str:
        lines = [
            f"model       : {self.model_name}",
            f"t           : {self.t}  (corrects up to {self.t} renames)",
            f"symbols     : {self.n_symbols}  ({MESSAGE_SYMBOLS} message + {self.n_symbols - MESSAGE_SYMBOLS} redundant)",
            f"message     : {self.message_symbols}",
            f"codeword    : {self.codeword}",
            "",
            f"{'sym':>4}  {'variable':<24}  {'val'}  {'conv':<12}  {'watermarked'}",
            "-" * 70,
        ]
        for sym_i, (var_idx, var_name, sym_val, conv_name) in enumerate(self.assignments):
            wm = self.rename_map[var_name]
            rs = " ←RS" if sym_i >= MESSAGE_SYMBOLS else ""
            lines.append(
                f"{sym_i:>4}  {var_name:<24}  {sym_val}    {conv_name:<12}  {wm}{rs}"
            )
        return "\n".join(lines)

    def to_dict(self) -> dict:
        return {
            "model_name":      self.model_name,
            "t":               self.t,
            "n_symbols":       self.n_symbols,
            "message_symbols": self.message_symbols,
            "codeword":        self.codeword,
            "variables":       self.variables,
            "assignments": [
                {"var_idx": vi, "var_name": vn, "sym_val": sv, "convention": cn}
                for vi, vn, sv, cn in self.assignments
            ],
            "rename_map":      self.rename_map,
        }


@dataclass
class DetectionResult:
    """Output of the detection pipeline."""
    success:          bool
    recovered_name:   Optional[str]
    n_errors:         int              # number of erasures (renamed vars)
    t:                int
    extracted_symbols: List[Optional[int]]   # raw, before RS
    corrected_symbols: Optional[List[int]]   # after RS, or None
    confidence:       float            # fraction of symbols read cleanly

    def summary(self) -> str:
        status = "✓ DETECTED" if self.success else "✗ NOT DETECTED"
        lines = [
            f"result      : {status}",
            f"model       : {self.recovered_name or '—'}",
            f"errors      : {self.n_errors} / {len(self.extracted_symbols)}",
            f"t           : {self.t}  (max correctable: {self.t})",
            f"confidence  : {self.confidence:.1%}",
            f"raw symbols : {self.extracted_symbols}",
            f"corrected   : {self.corrected_symbols}",
        ]
        return "\n".join(lines)


# ── Main watermarker class ─────────────────────────────────────────────────────

class Watermarker:
    """
    ECC + RS code watermarker for Python function-level code.

    Args:
        key:        ECCKey for variable selection.  Use default_key()
                    for the toy curve, or supply your own for security.
        t:          RS correction capability. Corrects up to t renames.
                    Common values: 0 (no RS), 2, 4 (default), 8.
    """

    def __init__(self, key: Optional[ECCKey] = None, t: int = 4) -> None:
        self.key = key or default_key()
        self.t   = t
        self.n_symbols = MESSAGE_SYMBOLS + 2 * t   # total codeword length

    # ── Embedding ─────────────────────────────────────────────────────────────

    def embed(self, source: str, model_name: str) -> Tuple[str, EmbedManifest]:
        """
        Watermark *source* with *model_name*.

        Returns:
            (watermarked_source, manifest)

        Raises:
            ValueError if source has fewer variables than required.
        """
        # Pre-process step 1: normalize ALL existing variable names to snake_case.
        # This ensures mixed-case originals like 'max_R', 'idx_M' become
        # 'max_r', 'idx_m' — consistent baseline for both embed and detect.
        # Skip underscore-prefixed names — they lose their '_' after convention
        # changes (e.g. _i_idx → iIdx → i_idx), causing list mismatches.
        all_vars = extract_variables(source)
        norm_map = {v: apply_convention(v, Convention.snake_case)
                    for v in all_vars
                    if not v.startswith('_')
                    and v != apply_convention(v, Convention.snake_case)}
        if norm_map:
            source = rename_variables(source, norm_map)

        # Pre-process step 2: extend single-word variables to two-word forms
        # so they can carry a 2-bit convention signal
        source, extension_map = extend_single_word_variables(source)

        variables = extract_variables(source)

        if len(variables) < self.n_symbols:
            raise ValueError(
                f"Source has only {len(variables)} variables; "
                f"need at least {self.n_symbols} (={MESSAGE_SYMBOLS} message "
                f"+ {2*self.t} redundant for t={self.t})."
            )

        # Encode message → RS codeword
        msg_symbols = encode_message(model_name)
        codeword    = rs_encode(msg_symbols, self.t)

        # Select variable indices via ECC
        selected_indices = self.key.select_indices(self.n_symbols, len(variables))

        # Build rename map
        assignments: List[Tuple[int, str, int, str]] = []
        rename_map:  Dict[str, str] = {}

        for sym_i, var_idx in enumerate(selected_indices):
            var_name = variables[var_idx]
            sym_val  = codeword[sym_i]
            conv     = Convention(sym_val)
            wm_name  = apply_convention(var_name, conv)
            assignments.append((var_idx, var_name, sym_val, conv.name))
            rename_map[var_name] = wm_name

        # Apply to source
        watermarked_source = rename_variables(source, rename_map)

        manifest = EmbedManifest(
            model_name       = model_name,
            t                = self.t,
            n_symbols        = self.n_symbols,
            message_symbols  = msg_symbols,
            codeword         = codeword,
            variables        = variables,
            assignments      = assignments,
            rename_map       = rename_map,
        )
        return watermarked_source, manifest

    # ── Detection ─────────────────────────────────────────────────────────────

    def detect(self, source: str) -> DetectionResult:
        """
        Attempt to extract a watermark from *source*.

        Returns a DetectionResult with success=True and recovered_name
        if decoding succeeded.
        """
        # Step 1: read actual watermarked variable names
        variables_actual = extract_variables(source)

        if not variables_actual:
            return DetectionResult(
                success=False, recovered_name=None,
                n_errors=0, t=self.t,
                extracted_symbols=[], corrected_symbols=None,
                confidence=0.0,
            )

        # Step 2: normalize ALL variables back to snake_case.
        # This undoes both the watermark conventions AND any mixed-case
        # originals (e.g. max_R → max_r), matching embed()'s baseline exactly.
        # Skip underscore-prefixed names — same as embed().
        norm_map = {v: apply_convention(v, Convention.snake_case)
                    for v in variables_actual
                    if not v.startswith('_')
                    and v != apply_convention(v, Convention.snake_case)}
        normalized_source = rename_variables(source, norm_map) if norm_map else source

        # Step 3: apply extension — mirrors embed()'s step 2
        extended_source, _ = extend_single_word_variables(normalized_source)
        variables_canonical = extract_variables(extended_source)

        if len(variables_canonical) < self.n_symbols:
            return DetectionResult(
                success=False, recovered_name=None,
                n_errors=0, t=self.t,
                extracted_symbols=[], corrected_symbols=None,
                confidence=0.0,
            )

        # Step 4: re-derive same variable selection using canonical names
        selected_indices = self.key.select_indices(self.n_symbols, len(variables_canonical))

        # Step 5: for each selected canonical variable, find the corresponding
        # ACTUAL watermarked name by position and read its convention.
        #
        # canonical_var[i] came from:
        #   - extended snake name  (if it was extended by ext_map)
        #   - snake name           (if it was already embeddable)
        # Either way, its position index maps back to variables_actual[i].
        # So we look up variables_actual[var_idx] directly by index.
        extracted: List[Optional[int]] = []
        for var_idx in selected_indices:
            if var_idx < len(variables_actual):
                wm_name = variables_actual[var_idx]
            else:
                # extended variable beyond original length — use canonical name
                wm_name = variables_canonical[var_idx]
            conv = detect_convention(wm_name)
            extracted.append(int(conv) if conv is not None else None)

        n_errors = sum(1 for s in extracted if s is None)
        confidence = (self.n_symbols - n_errors) / self.n_symbols

        # RS decode with erasures
        recovered_msg = rs_decode_erasures(extracted, self.t)

        if recovered_msg is None:
            return DetectionResult(
                success=False, recovered_name=None,
                n_errors=n_errors, t=self.t,
                extracted_symbols=extracted, corrected_symbols=None,
                confidence=confidence,
            )

        recovered_name = decode_message(recovered_msg)
        success = recovered_name is not None and len(recovered_name) > 0

        return DetectionResult(
            success=success,
            recovered_name=recovered_name,
            n_errors=n_errors,
            t=self.t,
            extracted_symbols=extracted,
            corrected_symbols=recovered_msg,
            confidence=confidence,
        )