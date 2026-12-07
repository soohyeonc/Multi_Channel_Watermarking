"""Formatters and linters applied to watermarked code.

Writes the watermarked Table 2 evaluation files to a scratch tree, runs each
tool configuration over a copy of the tree, and checks every output file.
The paper used ruff 0.17.2, black 26.10.1, and autopep8 2.3.2
(requirements-tooling.txt); pass the directory holding their executables
with --tools.

Outputs go to results/tooling/.
"""
import argparse
import ast
import shutil
import subprocess
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import common as C

CONFIGS = {
    'black': [['{tools}/black', '-q', '{d}']],
    'ruff_format': [['{tools}/ruff', 'format', '--isolated', '-q', '{d}']],
    'ruff_fix_default': [['{tools}/ruff', 'check', '--isolated', '--fix', '--exit-zero', '-q', '{d}']],
    'autopep8_default': [['{tools}/autopep8', '-r', '--in-place', '{d}']],
}


def embed_job(args):
    name, t, i, entry, src = args
    C.quiet()
    try:
        marked, _ = C.watermarker(t).embed(src, C.LABEL)
    except ValueError:
        return name, t, i, None
    return name, t, i, marked


def check_job(args):
    name, t, path, original = args
    C.quiet()
    src = Path(path).read_text()
    try:
        ast.parse(src)
    except SyntaxError:
        return name, {'parses': False, 'changed': src != original, 'exact': 0}
    return name, {'parses': True, 'changed': src != original, 'exact': int(C.is_ok(C.watermarker(t), src))}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--tools', type=Path, required=True, help='directory with ruff, black, and autopep8')
    p.add_argument('--scratch', type=Path, required=True, help='empty working directory')
    p.add_argument('--workers', type=int, default=32)
    a = p.parse_args()
    base = a.scratch / 'tooling' / 'base'
    if base.parent.exists():
        shutil.rmtree(base.parent)
    jobs = []
    for name in C.TABLE2_SETS:
        t, items = C.load_set(name)
        jobs += [(name, t, i, entry, src) for i, (entry, src) in enumerate(items)]
    manifest = []
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        for name, t, i, marked in ex.map(embed_job, jobs, chunksize=2):
            if marked is None:
                continue
            f = base / name / f'f{i:03d}.py'
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(marked + '\n')
            manifest.append((name, t, f'{name}/f{i:03d}.py', marked + '\n'))
    summary = {}
    for cfg, cmds in CONFIGS.items():
        d = a.scratch / 'tooling' / cfg
        shutil.copytree(base, d)
        for cmd in cmds:
            subprocess.run([x.format(tools=a.tools, d=d) for x in cmd], check=False, capture_output=True,
                           cwd=a.scratch)
        per = {}
        with ProcessPoolExecutor(max_workers=a.workers) as ex:
            for name, out in ex.map(check_job, [(n, t, str(d / rel), o) for n, t, rel, o in manifest], chunksize=4):
                per.setdefault(name, []).append(out)
        summary[cfg] = {name: {'n': len(recs), 'changed': sum(r['changed'] for r in recs),
                               'parse_fail': sum(not r['parses'] for r in recs),
                               'exact': round(100 * sum(r['exact'] for r in recs) / len(recs), 1)}
                        for name, recs in per.items()}
        print(cfg, {n: v['exact'] for n, v in summary[cfg].items()}, flush=True)
    C.write_json(C.RESULTS / 'tooling' / 'tooling_summary.json', summary)


if __name__ == '__main__':
    main()
