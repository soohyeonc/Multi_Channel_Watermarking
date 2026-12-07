"""Share of each structural channel among structural sites, under the guards.

Counts the structural sites of the admitted D56 files at t=8 (the Table 2
column) after the same normalization the embedder applies. Section 4 reports
the operand_order share. Requires results/main/cohorts.json.

Output: results/main/channel_share.json.
"""
import json
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

import common as C
from core import guards as G, channels as CH, ast_utils as AU


def structural_sites(src):
    C.quiet()
    with G.enabled(True):
        s = CH.normalize_structural(src)
        vs = [v for v in AU.extract_variables(s, embeddable_only=False) if not v.startswith('_')]
        m = {v: AU.apply_convention(v, AU.Convention.snake_case) for v in vs}
        m = {k: v for k, v in m.items() if k != v}
        if m:
            s = AU.rename_variables(s, m)
        s, _ = AU.extend_single_word_variables(s)
        return Counter(x.channel.value for x in CH.extract_structural_sites(s)
                       if x.channel in C.MultiChannelWatermarker.SAFE_CHANNELS)


def main():
    cohorts = json.loads((C.RESULTS / 'main' / 'cohorts.json').read_text())
    admitted = {r['file'] for r in cohorts['D56'] if r['admitted']}
    _, items = C.load_set('D56')
    sources = [src for entry, src in items if entry['file'] in admitted]
    with ProcessPoolExecutor() as ex:
        total = sum(ex.map(structural_sites, sources), Counter())
    n = sum(total.values())
    out = {'set': 'D56', 't': 8, 'files': len(sources), 'structural_sites': n,
           'share_pct': {k: round(100 * v / n, 1) for k, v in total.most_common()}}
    C.write_json(C.RESULTS / 'main' / 'channel_share.json', out)
    print(json.dumps(out, indent=1))


if __name__ == '__main__':
    main()
