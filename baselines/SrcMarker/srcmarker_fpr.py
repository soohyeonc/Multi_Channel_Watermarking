"""
SrcMarker-Py V3 false-positive rate (FPR) evaluation.

Test: run the decoder on UNWATERMARKED code; measure what fraction of files
decode to any given target 4-bit message (reported as the average and max
rate across the 16 possible target messages, plus the full distribution).

Theoretical random-chance bound: 1/16 = 6.25%.
"""
import argparse, json, random, sys, time
from pathlib import Path
import torch
import ast as _ast

sys.path.insert(0, str(Path(__file__).parent))
from srcmarker_python_v3 import SrcMarkerV3, Vocab, tokenize


def encode_ids(src, vocab, max_len, device):
    toks = tokenize(src, max_len)
    ids = vocab.encode(toks) + [0] * (max_len - len(toks[:max_len]))
    return torch.tensor(ids[:max_len], dtype=torch.long).unsqueeze(0).to(device)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--ckpt', default='artifacts/srcmarker_v3/best.pt')
    p.add_argument('--data', default='data/D32.json')
    p.add_argument('--samples', type=int, default=1000)
    p.add_argument('--max_len', type=int, default=256)
    p.add_argument('--seed', type=int, default=42)
    args = p.parse_args()

    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    print(f'device: {device}', flush=True)
    ckpt = torch.load(args.ckpt, map_location=device, weights_only=True)
    ck_args = ckpt['args']
    vocab = Vocab()
    vocab.load(str(Path(args.ckpt).parent / 'vocab.json'))

    model = SrcMarkerV3(
        len(vocab),
        emb_dim=ck_args.get('emb_dim', 128),
        hid=ck_args.get('hid', 256),
    ).to(device)
    model.load_state_dict(ckpt['model'])
    model.eval()

    # Load unwatermarked sources
    data = json.loads(Path(args.data).read_text())
    srcs = []
    for v in data.values():
        if not v: continue
        try:
            _ast.parse(v)
        except Exception:
            continue
        srcs.append(v)
    random.seed(args.seed)
    random.shuffle(srcs)
    srcs = srcs[:args.samples]
    print(f'FPR test: {len(srcs)} unwatermarked files from {args.data}', flush=True)

    # Run decoder on each UNWATERMARKED file; count the 16 possible 4-bit outputs
    msg_counts = [0] * 16
    total = 0
    t0 = time.time()
    with torch.no_grad():
        for i, src in enumerate(srcs):
            try:
                ids = encode_ids(src, vocab, args.max_len, device)
                ext = model.forward_extract(ids)
                b0 = int((ext['b0_logit'] > 0).long()[0].cpu())
                b1 = int((ext['b1_logit'] > 0).long()[0].cpu())
                name_idx = int(ext['name_logits'].argmax(dim=-1)[0].cpu())  # 0..3 (bits 2-3)
                # 4-bit message: b0, b1, name_bit0, name_bit1
                decoded = b0 * 8 + b1 * 4 + name_idx  # 0..15
                msg_counts[decoded] += 1
                total += 1
            except Exception:
                continue
            if (i + 1) % 500 == 0:
                print(f'  [{i+1}/{len(srcs)}]  ({time.time() - t0:.0f}s)', flush=True)

    print(f'\nDecoded {total} unwatermarked files')
    print(f'Message distribution (16 possible 4-bit messages):')
    for m, c in enumerate(msg_counts):
        bits = f'{m:04b}'
        print(f'  msg={m:2d} ({bits}): {c:5d}  ({100*c/total:5.2f}%)')

    rates = [c / total for c in msg_counts]
    avg_fpr = sum(rates) / 16
    max_fpr = max(rates)
    min_fpr = min(rates)
    print(f'\nFPR summary:')
    print(f'  avg FPR (uniform target):         {100*avg_fpr:.3f}%')
    print(f'  max FPR (worst-case target):      {100*max_fpr:.3f}%')
    print(f'  min FPR (best-case target):       {100*min_fpr:.3f}%')
    print(f'  theoretical random bound:         6.250% (1/16)')


if __name__ == '__main__':
    main()
