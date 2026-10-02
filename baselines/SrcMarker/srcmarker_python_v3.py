"""
SrcMarker-Py V3 — Faithful reimplementation of SrcMarker for Python.

Design (matches original SrcMarker architecture):
  - 8 structural transform types used for BOTH embedding and augmentation
  - Grouped into 2 structural bits (4 types each):
      Bit 0 group: aug_assign, equality_dir, none_check, ternary
      Bit 1 group: compare_dir, empty_coll, list_comp, operand_order
  - Naming channel (2 bits via vocab tokens, Python adaptation):
      WM_VAR_NAMES = [alpha, beta, gamma, delta]  (bits 2-3)
  - Total payload: 4 bits

Augmentation (matches SrcMarker partial augmentation):
  During training, with probability aug_prob, apply one random structural
  attack from ALL 8 structural types (including embedding types). This may
  corrupt one of the 4 type votes for a bit — the BiGRU learns majority
  voting across the 3 remaining types.

  Unlike our earlier 'disjoint' approach (only non-embedding types for aug),
  here ALL types participate in both embedding and augmentation. This is
  what makes it faithful to the original SrcMarker design.

Architecture:
  - MaxPoolEncoder: BiGRU (128-dim emb, 256-dim hid), max-pool aggregation
  - 3 classification heads:
      head_b0   : sigmoid   → structural bit 0
      head_b1   : sigmoid   → structural bit 1
      head_name : 4-way softmax → naming bits (2-3)

Python adaptation notes:
  - Java naming conventions (camelCase/snake_case/ALL_CAPS detection) fail on
    Python due to single-word identifiers. We substitute vocabulary tokens:
    reserved token IDs 2-5 in the vocab (alpha/beta/gamma/delta) are trivially
    detected by the BiGRU → naming accuracy ~99%.
  - max-pool captures sparse structural activations; mean-pool dilutes them.

Usage:
    python3 srcmarker_python_v3.py --mode train \\
        --data data/srcmarker_train.json \\
        --val_data data/srcmarker_val.json \\
        --train_limit 20000 --val_limit 2000 \\
        --out_dir ckpts/srcmarker_v3 \\
        --epochs 20

    python3 srcmarker_python_v3.py --mode eval \\
        --ckpt ckpts/srcmarker_v3/best.pt \\
        --data data_reranged/D32.json \\
        --out results/srcmarker_v3_D32.json
"""
import argparse, json, random, time, ast as _ast, gzip
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import torch
import torch.nn as nn
import torch.nn.functional as F

import sys
# Resolve repo root (../.. from baselines/SrcMarker/) so core/ and eval/ are importable
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(_REPO_ROOT))
sys.path.insert(0, str(_REPO_ROOT / 'eval'))

from core.channels import (
    ChannelType,
    normalize_structural,
    extract_structural_sites,
    apply_structural_transforms,
)
from core.ast_utils import (
    Convention,
    extract_variables,
    apply_convention,
    rename_variables,
    extend_single_word_variables,
    is_embeddable,
)

try:
    from evaluation_mc_codenet import (
        attack_rename,
        attack_aug_assign,
        attack_compare_dir,
        attack_equality_dir,
        attack_list_comp,
        attack_ternary,
        attack_none_check,
        attack_empty_coll,
        attack_operand_order,
    )
    _ATTACKS_AVAILABLE = True
except ImportError:
    _ATTACKS_AVAILABLE = False

import re
_TOKEN_RE = re.compile(r"\w+|[^\w\s]")

# ── Channel grouping ──────────────────────────────────────────────────────────
# 8 structural types divided into 2 bit groups (4 per bit).
# Each group's types redundantly vote on the same bit.
# The BiGRU learns to aggregate votes across all 4 types in each group.
BIT0_CHANNELS = [
    ChannelType.AUG_ASSIGN,
    ChannelType.EQUALITY_DIR,
    ChannelType.NONE_CHECK,
    ChannelType.TERNARY,
]
BIT1_CHANNELS = [
    ChannelType.COMPARE_DIR,
    ChannelType.EMPTY_COLL,
    ChannelType.LIST_COMP,
    ChannelType.OPERAND_ORDER,
]
ALL_EMBED_CHANNELS = BIT0_CHANNELS + BIT1_CHANNELS

# Attack augmentation uses ALL 8 embedding types (faithful to original SrcMarker).
# Some augmentations may corrupt a bit's vote; the GRU learns majority voting.
_AUG_ATTACK_NAMES = [
    'aug_assign', 'equality_dir', 'none_check', 'ternary',
    'compare_dir', 'empty_coll',  'list_comp',  'operand_order',
]

# Eval attacks: full 12-attack suite
EVAL_ATTACKS = [
    'no_attack',
    'rename_2', 'rename_4', 'rename_8',
    'aug_assign', 'compare_dir', 'equality_dir',
    'list_comp', 'ternary', 'operand_order',
    'empty_coll', 'none_check',
]

# Vocabulary tokens for naming channel (reserved IDs 2-5)
WM_VAR_NAMES = ['alpha', 'beta', 'gamma', 'delta']   # naming_idx = b2*2 + b3


# ── Attack helpers ────────────────────────────────────────────────────────────

def _apply_aug_attack(src: str, atk: str) -> Optional[str]:
    if not _ATTACKS_AVAILABLE:
        return None
    try:
        if atk == 'aug_assign':    return attack_aug_assign(src)
        if atk == 'equality_dir':  return attack_equality_dir(src)
        if atk == 'none_check':    return attack_none_check(src)
        if atk == 'ternary':       return attack_ternary(src)
        if atk == 'compare_dir':   return attack_compare_dir(src)
        if atk == 'empty_coll':    return attack_empty_coll(src)
        if atk == 'list_comp':     return attack_list_comp(src)
        if atk == 'operand_order': return attack_operand_order(src)
    except Exception:
        pass
    return None


def _apply_eval_attack(src: str, atk: str) -> str:
    if atk == 'no_attack':      return src
    if atk == 'rename_2':       return attack_rename(src, 2)
    if atk == 'rename_4':       return attack_rename(src, 4)
    if atk == 'rename_8':       return attack_rename(src, 8)
    if atk == 'aug_assign':     return attack_aug_assign(src)
    if atk == 'compare_dir':    return attack_compare_dir(src)
    if atk == 'equality_dir':   return attack_equality_dir(src)
    if atk == 'list_comp':      return attack_list_comp(src)
    if atk == 'ternary':        return attack_ternary(src)
    if atk == 'operand_order':  return attack_operand_order(src)
    if atk == 'empty_coll':     return attack_empty_coll(src)
    if atk == 'none_check':     return attack_none_check(src)
    raise ValueError(f'unknown attack: {atk}')


# ── Watermark embedding ───────────────────────────────────────────────────────

def apply_watermark_v3(source: str, b0: int, b1: int,
                        naming_idx: int) -> Optional[str]:
    """Embed 4-bit message using all 8 structural transforms + vocab token naming.

    Parameters
    ----------
    b0          : bit 0 (encoded by AUG_ASSIGN, EQUALITY_DIR, NONE_CHECK, TERNARY)
    b1          : bit 1 (encoded by COMPARE_DIR, EMPTY_COLL, LIST_COMP, OPERAND_ORDER)
    naming_idx  : 0-3, indexes into WM_VAR_NAMES for bits 2-3

    Returns None if the file lacks structural sites for at least one group,
    or has no embeddable variable for the naming channel.

    Embedding strategy: ALL sites of each type are set to the corresponding
    bit value. Multiple sites per type create redundancy; the BiGRU aggregates
    them via max-pool for extraction.
    """
    try:
        # Step 1: normalize and extend single-word variables
        normed = normalize_structural(source)
        all_vars = extract_variables(normed, embeddable_only=False)
        snake_map = {v: apply_convention(v, Convention.snake_case)
                     for v in all_vars
                     if not v.startswith('_') and apply_convention(v, Convention.snake_case) != v}
        if snake_map:
            normed = rename_variables(normed, snake_map)
        normed, _ = extend_single_word_variables(normed)

        # Step 2: extract structural sites
        sites = extract_structural_sites(normed)
        has_b0 = any(s.channel in BIT0_CHANNELS for s in sites)
        has_b1 = any(s.channel in BIT1_CHANNELS for s in sites)
        if not has_b0 or not has_b1:
            return None

        # Step 3: embed structural bits (all sites in each group → same bit value)
        assignments = {}
        for s in sites:
            if s.channel in BIT0_CHANNELS:
                assignments[s.node_index] = (s.channel, b0)
            elif s.channel in BIT1_CHANNELS:
                assignments[s.node_index] = (s.channel, b1)
        wm = apply_structural_transforms(normed, assignments)

        # Step 4: rename first embeddable variable to vocab token (bits 2-3)
        candidates = extract_variables(wm, embeddable_only=True)
        if not candidates:
            return None
        wm_token = WM_VAR_NAMES[naming_idx]
        wm = rename_variables(wm, {candidates[0]: wm_token})

        return wm

    except Exception:
        return None


# ── Vocabulary ────────────────────────────────────────────────────────────────

class Vocab:
    PAD, UNK = 0, 1
    def __init__(self): self.s2i: Dict[str, int] = {'<pad>': 0, '<unk>': 1}

    def build(self, token_iter, min_freq: int = 5, max_size: int = 20000):
        # Reserve IDs 2-5 for WM naming tokens (must be stable across runs)
        for wm in WM_VAR_NAMES:
            self.s2i.setdefault(wm, len(self.s2i))
        freq: Dict[str, int] = {}
        for toks in token_iter:
            for t in toks: freq[t] = freq.get(t, 0) + 1
        for t, f in sorted(freq.items(), key=lambda x: -x[1]):
            if f < min_freq: break
            if len(self.s2i) >= max_size: break
            self.s2i.setdefault(t, len(self.s2i))

    def encode(self, toks): return [self.s2i.get(t, Vocab.UNK) for t in toks]
    def __len__(self): return len(self.s2i)
    def save(self, path): Path(path).write_text(json.dumps(self.s2i))
    def load(self, path): self.s2i = json.loads(Path(path).read_text())


def tokenize(source: str, max_len: int = 256) -> List[str]:
    return _TOKEN_RE.findall(source)[:max_len]


# ── Model ─────────────────────────────────────────────────────────────────────

class MaxPoolEncoder(nn.Module):
    """BiGRU with max-pool aggregation.

    Max-pool preserves the peak activation from structural change sites
    (typically 3-5 tokens) even in 256-token sequences where mean-pool
    would dilute the signal to ~1.5%.
    """
    def __init__(self, vocab_size: int, emb_dim: int = 128, hid: int = 256):
        super().__init__()
        self.emb = nn.Embedding(vocab_size, emb_dim, padding_idx=0)
        self.gru = nn.GRU(emb_dim, hid, batch_first=True, bidirectional=True)

    def forward(self, ids: torch.Tensor) -> torch.Tensor:
        """Return [B, 2*hid] via max-pool over non-padding positions."""
        e = self.emb(ids)
        o, _ = self.gru(e)
        mask = (ids == 0).unsqueeze(-1).float() * -1e9
        o = o + mask
        return o.max(dim=1).values   # [B, 2*hid]


class SrcMarkerV3(nn.Module):
    """Faithful SrcMarker-Py: 2 structural bits + 1 naming head (4-way).

    head_b0   (sigmoid)  : detects bit 0 from 4 structural type votes
    head_b1   (sigmoid)  : detects bit 1 from 4 structural type votes
    head_name (softmax)  : detects naming_idx (bits 2-3)

    The BiGRU implicitly learns majority voting across the 4 structural
    types per bit via the max-pool aggregation.
    """
    def __init__(self, vocab_size: int, emb_dim: int = 128, hid: int = 256):
        super().__init__()
        feat = 2 * hid
        self.encoder   = MaxPoolEncoder(vocab_size, emb_dim, hid)
        self.head_b0   = nn.Linear(feat, 1)   # binary: bit 0
        self.head_b1   = nn.Linear(feat, 1)   # binary: bit 1
        self.head_name = nn.Linear(feat, 4)   # 4-way: naming bits 2-3

    def forward_extract(self, ids: torch.Tensor) -> Dict[str, torch.Tensor]:
        f = self.encoder(ids)
        return {
            'b0_logit':     self.head_b0(f).squeeze(-1),    # [B]
            'b1_logit':     self.head_b1(f).squeeze(-1),    # [B]
            'name_logits':  self.head_name(f),               # [B, 4]
        }


# ── Data loading ──────────────────────────────────────────────────────────────

def load_code_v3(path: str, limit: Optional[int] = None) -> List[str]:
    """Load Python snippets that have ≥1 site from each structural bit group
    and ≥1 embeddable variable. This is more permissive than the hybrid
    (which required both aug_assign AND compare_dir specifically)."""
    with (gzip.open(path, 'rt') if str(path).endswith('.gz') else open(path)) as stream:
        data = json.load(stream)
    srcs = []
    for v in data.values():
        if not v: continue
        try:
            _ast.parse(v)
        except Exception:
            continue
        try:
            normed = normalize_structural(v)
            normed, _ = extend_single_word_variables(normed)
            sites = extract_structural_sites(normed)
            has_b0 = any(s.channel in BIT0_CHANNELS for s in sites)
            has_b1 = any(s.channel in BIT1_CHANNELS for s in sites)
            if not has_b0 or not has_b1:
                continue
            candidates = extract_variables(normed, embeddable_only=True)
            if not candidates:
                continue
        except Exception:
            continue
        srcs.append(v)
        if limit and len(srcs) >= limit:
            break
    return srcs


def batch(lst, n):
    for i in range(0, len(lst), n): yield lst[i:i+n]


# ── Training ──────────────────────────────────────────────────────────────────

def train(args):
    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    print(f'device: {device}', flush=True)
    out_dir = Path(args.out_dir); out_dir.mkdir(parents=True, exist_ok=True)

    print('loading code (filtering for both structural bit groups + naming)...', flush=True)
    train_srcs = load_code_v3(args.data, limit=args.train_limit)
    random.seed(args.seed); random.shuffle(train_srcs)

    if args.val_data:
        val_srcs = load_code_v3(args.val_data, limit=args.val_limit)
    else:
        split = int(len(train_srcs) * 0.9)
        train_srcs, val_srcs = train_srcs[:split], train_srcs[split:]
    print(f'  train={len(train_srcs)}  val={len(val_srcs)}', flush=True)

    print('tokenising...', flush=True)
    train_toks = [tokenize(s, args.max_len) for s in train_srcs]
    val_toks   = [tokenize(s, args.max_len) for s in val_srcs]
    vocab = Vocab()
    vocab.build(train_toks, min_freq=args.min_freq, max_size=args.max_vocab_size)
    vocab.save(str(out_dir / 'vocab.json'))
    print(f'  vocab size: {len(vocab)}', flush=True)

    def make_items(srcs, toks_):
        items = []
        for s, t in zip(srcs, toks_):
            enc = vocab.encode(t)
            enc = enc[:args.max_len] + [0] * (args.max_len - len(enc[:args.max_len]))
            items.append({'src': s, 'ids': enc})
        return items

    train_items = make_items(train_srcs, train_toks)
    val_items   = make_items(val_srcs,   val_toks)

    model = SrcMarkerV3(len(vocab), emb_dim=args.emb_dim, hid=args.hid).to(device)
    n_params = sum(p.numel() for p in model.parameters() if p.requires_grad)
    print(f'  model params: {n_params:,}', flush=True)

    opt = torch.optim.Adam(model.parameters(), lr=args.lr)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.epochs)

    aug_label = f'p={args.aug_prob}  types={_AUG_ATTACK_NAMES}' if _ATTACKS_AVAILABLE and args.aug_prob > 0 else 'disabled'
    print(f'  augmentation (faithful — ALL 8 types including embed channels): {aug_label}', flush=True)

    def apply_batch(chunk, msgs):
        """Watermark + optionally augment. Returns (ids_tensor, kept_indices).

        Augmentation is applied to ALL 8 structural types (including bit 0 and
        bit 1 encoding types). This may corrupt one type's vote for a bit,
        training the GRU to recover via majority voting from the remaining types.
        """
        ids_list = []; kept = []
        aug_atk = None
        if _ATTACKS_AVAILABLE and args.aug_prob > 0 and random.random() < args.aug_prob:
            aug_atk = random.choice(_AUG_ATTACK_NAMES)

        for i, it in enumerate(chunk):
            b0 = int(msgs[i, 0])
            b1 = int(msgs[i, 1])
            ni = int(msgs[i, 2] * 2 + msgs[i, 3])
            wm = apply_watermark_v3(it['src'], b0, b1, ni)
            if wm is None:
                continue
            if aug_atk is not None:
                # Apply attack to watermarked code — may corrupt some votes.
                # BiGRU must learn to recover from partial corruption (majority vote).
                aug = _apply_aug_attack(wm, aug_atk)
                if aug is not None:
                    wm = aug
            t = tokenize(wm, args.max_len)
            if not t: continue
            enc = vocab.encode(t)
            enc = enc[:args.max_len] + [0] * (args.max_len - len(enc[:args.max_len]))
            ids_list.append(torch.tensor(enc, dtype=torch.long))
            kept.append(i)

        if not ids_list:
            return None, []
        return torch.stack(ids_list), kept

    best_val = 0.0
    for epoch in range(1, args.epochs + 1):
        model.train()
        t0 = time.time()
        train_loss = 0.0; n_seen = 0; n_correct = 0

        for bi, chunk in enumerate(batch(train_items, args.batch_size)):
            B0 = len(chunk)
            msgs = torch.randint(0, 2, (B0, 4))
            ids, kept = apply_batch(chunk, msgs)
            if ids is None or len(kept) < 2:
                continue
            ids = ids.to(device)
            m   = msgs[kept].to(device)

            b0_tgt    = m[:, 0].float()
            b1_tgt    = m[:, 1].float()
            name_tgt  = (m[:, 2] * 2 + m[:, 3]).long()

            ext = model.forward_extract(ids)
            l_b0   = F.binary_cross_entropy_with_logits(ext['b0_logit'],   b0_tgt)
            l_b1   = F.binary_cross_entropy_with_logits(ext['b1_logit'],   b1_tgt)
            l_name = F.cross_entropy(ext['name_logits'], name_tgt)
            loss   = l_b0 + l_b1 + l_name

            opt.zero_grad(); loss.backward(); opt.step()

            B = len(kept)
            pred_b0   = (ext['b0_logit']   > 0).long()
            pred_b1   = (ext['b1_logit']   > 0).long()
            pred_name = ext['name_logits'].argmax(dim=-1)
            ok = (pred_b0 == m[:, 0]) & (pred_b1 == m[:, 1]) & (pred_name == name_tgt)
            n_correct += ok.sum().item()
            n_seen    += B
            train_loss += loss.item() * B

            if bi % 20 == 0:
                b0_acc  = (pred_b0   == m[:, 0]).float().mean().item() * 100
                b1_acc  = (pred_b1   == m[:, 1]).float().mean().item() * 100
                n_acc   = (pred_name == name_tgt).float().mean().item() * 100
                print(f'  epoch {epoch} batch {bi}  loss={loss.item():.3f}'
                      f'  acc={n_correct/n_seen*100:.1f}%'
                      f'  b0={b0_acc:.0f}%  b1={b1_acc:.0f}%  name={n_acc:.0f}%'
                      f'  kept={B}/{B0}', flush=True)

        model.eval()
        with torch.no_grad():
            v_ok = 0; v_total = 0
            v_b0_ok = 0; v_b1_ok = 0; v_name_ok = 0
            for chunk in batch(val_items, args.batch_size):
                msgs = torch.randint(0, 2, (len(chunk), 4))
                ids, kept = apply_batch(chunk, msgs)
                if ids is None: continue
                ids = ids.to(device); m = msgs[kept].to(device)
                b0_tgt   = m[:, 0].float()
                b1_tgt   = m[:, 1].float()
                name_tgt = (m[:, 2] * 2 + m[:, 3]).long()
                ext = model.forward_extract(ids)
                pred_b0   = (ext['b0_logit']   > 0).long()
                pred_b1   = (ext['b1_logit']   > 0).long()
                pred_name = ext['name_logits'].argmax(dim=-1)
                ok = (pred_b0 == m[:, 0]) & (pred_b1 == m[:, 1]) & (pred_name == name_tgt)
                v_ok      += ok.sum().item()
                v_b0_ok   += (pred_b0   == m[:, 0]).sum().item()
                v_b1_ok   += (pred_b1   == m[:, 1]).sum().item()
                v_name_ok += (pred_name == name_tgt).sum().item()
                v_total   += len(kept)

        val_acc = v_ok / v_total if v_total else 0
        dt = time.time() - t0
        lr = opt.param_groups[0]['lr']
        print(f'epoch {epoch}  train_loss={train_loss/n_seen:.3f}'
              f'  train_acc={n_correct/n_seen*100:.1f}%'
              f'  val_acc={val_acc*100:.2f}%'
              f'  b0={v_b0_ok/v_total*100:.1f}%'
              f'  b1={v_b1_ok/v_total*100:.1f}%'
              f'  name={v_name_ok/v_total*100:.1f}%'
              f'  lr={lr:.2e}  ({dt:.0f}s)', flush=True)

        scheduler.step()

        if val_acc > best_val:
            best_val = val_acc
            torch.save({
                'model': model.state_dict(),
                'args':  vars(args),
                'cfg':   {
                    'model_version': 3,
                    'bit0_channels': [c.name for c in BIT0_CHANNELS],
                    'bit1_channels': [c.name for c in BIT1_CHANNELS],
                    'wm_var_names':  WM_VAR_NAMES,
                },
            }, str(out_dir / 'best.pt'))
            print(f'  → saved best (val_acc={best_val*100:.2f}%)', flush=True)

    print(f'\nfinal best val_acc: {best_val*100:.2f}%')
    print('done', flush=True)


# ── Evaluation ────────────────────────────────────────────────────────────────

def evaluate(args):
    import csv
    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    print(f'device: {device}', flush=True)

    ckpt  = torch.load(args.ckpt, map_location=device, weights_only=True)
    vocab = Vocab(); vocab.load(str(Path(args.ckpt).parent / 'vocab.json'))

    ck_args = ckpt['args']
    model = SrcMarkerV3(len(vocab),
                         emb_dim=ck_args.get('emb_dim', 128),
                         hid=ck_args.get('hid', 256)).to(device)
    model.load_state_dict(ckpt['model'])
    model.eval()
    cfg = ckpt.get('cfg', {})
    print(f'model loaded  payload=4b  version=v3  cfg={cfg}', flush=True)

    data = json.loads(Path(args.data).read_text())
    srcs_all = []
    for v in data.values():
        if not v: continue
        try: _ast.parse(v)
        except Exception: continue
        srcs_all.append(v)
    random.seed(args.seed); random.shuffle(srcs_all)
    srcs = srcs_all[:args.samples]

    tally  = {atk: [0, 0] for atk in EVAL_ATTACKS}
    rows   = []
    errors = 0
    random.seed(args.seed); torch.manual_seed(args.seed)
    t0 = time.time()

    max_len = ck_args.get('max_len', 256)

    for i, src in enumerate(srcs):
        b0 = random.randint(0, 1)
        b1 = random.randint(0, 1)
        ni = random.randint(0, 3)

        wm = apply_watermark_v3(src, b0, b1, ni)
        if wm is None:
            errors += 1
            continue

        row = {'file_idx': i}
        with torch.no_grad():
            for atk in EVAL_ATTACKS:
                try:
                    attacked = _apply_eval_attack(wm, atk)
                except Exception:
                    row[atk] = ''; continue
                try:
                    t = tokenize(attacked, max_len)
                    enc = vocab.encode(t)
                    enc = enc[:max_len] + [0] * (max_len - len(enc[:max_len]))
                    ids = torch.tensor(enc, dtype=torch.long).unsqueeze(0).to(device)
                    ext = model.forward_extract(ids)
                    pred_b0   = int(ext['b0_logit'][0]  > 0)
                    pred_b1   = int(ext['b1_logit'][0]  > 0)
                    pred_ni   = int(ext['name_logits'].argmax(dim=-1)[0])
                    ok = (pred_b0 == b0) and (pred_b1 == b1) and (pred_ni == ni)
                except Exception:
                    row[atk] = ''; continue
                row[atk] = int(ok)
                tally[atk][0] += int(ok)
                tally[atk][1] += 1
        rows.append(row)

        if (i + 1) % 50 == 0:
            pct = tally['no_attack'][0] / max(tally['no_attack'][1], 1) * 100
            print(f'  [{i+1}/{len(srcs)}]  no_attack={pct:.1f}%  ({time.time()-t0:.0f}s)', flush=True)

    results = {atk: {'ok': ok, 'n': n, 'acc': ok/n if n else 0.0}
               for atk, (ok, n) in tally.items()}

    print(f'\n=== SrcMarker-Py V3 Attack Results ===')
    print(f'dataset : {args.data}')
    print(f'files   : {len(rows)} embedded  {errors} skipped')
    print()
    for atk in EVAL_ATTACKS:
        r = results[atk]
        print(f'  {atk:<18} {r["acc"]*100:5.1f}%  ({r["ok"]}/{r["n"]})')

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps({
            'ckpt': args.ckpt, 'data': args.data,
            'n_embedded': len(rows), 'n_errors': errors,
            'results': results,
        }, indent=2))
        print(f'\nsaved: {out_path}')
        csv_path = out_path.with_suffix('.csv')
        with open(csv_path, 'w', newline='') as f:
            w = csv.DictWriter(f, fieldnames=['file_idx'] + EVAL_ATTACKS)
            w.writeheader(); w.writerows(rows)
        print(f'saved: {csv_path}')


# ── Entry point ───────────────────────────────────────────────────────────────

def main():
    p = argparse.ArgumentParser()
    p.add_argument('--mode',           default='train', choices=['train', 'eval'])
    p.add_argument('--data',           default='artifacts/srcmarker_v3/train.json.gz')
    p.add_argument('--val_data',       default=None)
    p.add_argument('--train_limit',    type=int, default=None)
    p.add_argument('--val_limit',      type=int, default=None)
    p.add_argument('--epochs',         type=int, default=20)
    p.add_argument('--batch_size',     type=int, default=64)
    p.add_argument('--lr',             type=float, default=1e-3)
    p.add_argument('--emb_dim',        type=int, default=128)
    p.add_argument('--hid',            type=int, default=256)
    p.add_argument('--max_len',        type=int, default=256)
    p.add_argument('--min_freq',       type=int, default=5)
    p.add_argument('--max_vocab_size', type=int, default=20000)
    p.add_argument('--aug_prob',       type=float, default=0.4)
    p.add_argument('--seed',           type=int, default=42)
    p.add_argument('--out_dir',        default='ckpts/srcmarker_v3')
    p.add_argument('--ckpt',           default='artifacts/srcmarker_v3/best.pt')
    p.add_argument('--samples',        type=int, default=250)
    p.add_argument('--out',            default=None)
    args = p.parse_args()

    if args.mode == 'train':
        train(args)
    else:
        evaluate(args)


if __name__ == '__main__':
    main()
